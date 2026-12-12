//! Small, deterministic procedure interpreter. Imports suspend execution.
//! A host may replay a call with exact, ordered answers. No ambient I/O or reflection.
pub mod application;
mod effects;
mod sequence;
use anyhow::{anyhow, bail, ensure, Context, Result};
use effects::Jump;
use serde::Deserialize;
use serde_json::{json, Value as V};
use std::collections::BTreeMap;

#[derive(Deserialize)]
struct Procedure {
    #[serde(default)]
    language: Language,
    params: Vec<String>,
    #[serde(default)]
    signature: Vec<String>,
    body: Option<Vec<V>>,
    #[serde(default)]
    public: bool,
}
#[derive(Deserialize)]
pub struct Module {
    schema: String,
    procedures: BTreeMap<String, Procedure>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Invocation {
    entry: String,
    args: BTreeMap<String, V>,
    #[serde(default)]
    answers: Vec<Answer>,
}
#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Answer {
    Value { call: V, result: V },
    Raised { call: V, error: V },
}

#[derive(Deserialize, Clone, Copy, PartialEq, Default)]
#[serde(rename_all = "lowercase")]
enum Language {
    #[default]
    Php,
    Javascript,
}
trait Host {
    fn resolve(&mut self, symbol: &str, args: &[V]) -> Result<V>;
}
struct Frame<'m> {
    host: Option<&'m mut dyn Host>,
    module: &'m Module,
    depth: usize,
    nesting: usize,
    language: Language,
    vars: BTreeMap<String, V>,
    fuel: usize,
    bytes: usize,
    answers: std::vec::IntoIter<Answer>,
    need: Option<V>,
    calls: usize,
    dirty: bool,
}
fn list(v: &V) -> Result<&Vec<V>> {
    v.as_array().context("expected list")
}
fn text(v: &V) -> Result<&str> {
    v.as_str().context("expected text")
}
fn truth(v: &V, lang: Language) -> bool {
    match v {
        V::Null => false,
        V::Bool(b) => *b,
        V::Number(n) => n.as_f64() != Some(0.0),
        V::String(s) => !s.is_empty() && (lang == Language::Javascript || s != "0"),
        V::Array(a) => lang == Language::Javascript || !a.is_empty(),
        V::Object(_) => true,
    }
}
fn number(v: &V) -> Result<i64> {
    v.as_i64().context("requires integer")
}
fn binary(op: &str, a: V, b: V) -> Result<V> {
    match op {
        "===" | "!==" => {
            ensure!(
                !a.is_object() && !b.is_object() && !a.is_array() && !b.is_array(),
                "compound equality requires host"
            );
            Ok(json!((a == b) == (op == "===")))
        }
        "." => Ok(json!(format!(
            "{}{}",
            effects::scalar(&a)?,
            effects::scalar(&b)?
        ))),
        "&&" | "||" => Ok(json!(truth(&b, Language::Php))),
        _ => {
            if a.is_f64() || b.is_f64() {
                return effects::decimal(op, &a, &b);
            }
            let (x, y) = (number(&a)?, number(&b)?);
            Ok(match op {
                ">" => json!(x > y),
                "<" => json!(x < y),
                ">=" => json!(x >= y),
                "<=" => json!(x <= y),
                _ => json!(match op {
                    "+" => x.checked_add(y),
                    "-" => x.checked_sub(y),
                    "*" => x.checked_mul(y),
                    "/" if x.checked_rem(y) == Some(0) => x.checked_div(y),
                    "%" => x.checked_rem(y),
                    _ => None,
                }
                .context("unsupported arithmetic or overflow")?),
            })
        }
    }
}

fn accepts(kind: &str, value: &V) -> bool {
    match kind {
        "mixed" => true,
        "int" => value.is_i64(),
        "bool" => value.is_boolean(),
        "string" => value.is_string(),
        "array" => value.is_array() || value.is_object(),
        _ => false,
    }
}

impl Frame<'_> {
    // All activations share one fuel, allocation and ordered import budget.
    // Only the lexical environment changes. No method is resolved by user input.
    fn call(&mut self, node: &V) -> Result<V> {
        ensure!(self.depth < 16, "call depth");
        let p = self
            .module
            .procedures
            .get(text(&node[1])?)
            .context("unknown callee")?;
        ensure!(p.language == self.language, "language mismatch");
        let code = p.body.as_ref().context("missing callee body")?;
        let expressions = list(&node[3])?;
        ensure!(p.params.len() == expressions.len(), "call arity");
        ensure!(
            p.signature.is_empty() || p.signature.len() == p.params.len() + 1,
            "bad signature"
        );
        let mut locals = BTreeMap::new();
        if node[2].as_bool().context("receiver flag")? {
            if let Some(receiver) = self.vars.get("this") {
                self.bytes = self
                    .bytes
                    .checked_sub(serde_json::to_vec(receiver)?.len())
                    .context("receiver budget")?;
                locals.insert("this".to_owned(), receiver.clone());
            }
        }
        for (i, (name, expr)) in p.params.iter().zip(expressions).enumerate() {
            let value = self.value(expr)?;
            ensure!(
                p.signature.is_empty() || accepts(&p.signature[i], &value),
                "argument type"
            );
            locals.insert(name.clone(), value);
        }
        let caller = std::mem::replace(&mut self.vars, locals);
        self.depth += 1;
        let outer_dirty = std::mem::take(&mut self.dirty);
        let reply = self.block(code);
        let changed = std::mem::replace(&mut self.dirty, outer_dirty);
        self.depth -= 1;
        let mut completed = std::mem::replace(&mut self.vars, caller);
        if changed {
            ensure!(node[2] == true, "detached state");
            self.vars.insert(
                "this".into(),
                completed.remove("this").context("missing state")?,
            );
            self.dirty = true;
        }
        let result = reply?.unwrap_or(V::Null);
        ensure!(
            p.signature.is_empty() || accepts(&p.signature[p.params.len()], &result),
            "return type"
        );
        Ok(result)
    }

    fn step(&mut self) -> Result<()> {
        self.fuel = self.fuel.checked_sub(1).context("operation limit")?;
        Ok(())
    }
    fn value(&mut self, v: &V) -> Result<V> {
        ensure!(self.nesting < 80, "nesting limit");
        self.nesting += 1;
        let result = self.value_inner(v);
        self.nesting -= 1;
        result
    }
    fn value_inner(&mut self, v: &V) -> Result<V> {
        self.step()?;
        let lang = self.language;
        let out = match text(&v[0])? {
            "sequence" => self.sequence(v)?,
            "if-present" => {
                let target = self.value(&v[1])?;
                if target.is_null() {
                    V::Null
                } else {
                    let old = self.vars.insert("@receiver".into(), target);
                    let value = self.value(&v[2]);
                    if let Some(previous) = old {
                        self.vars.insert("@receiver".into(), previous);
                    } else {
                        self.vars.remove("@receiver");
                    }
                    value?
                }
            }
            "callback" => {
                let mut saved = Vec::new();
                for name in list(&v[1])? {
                    let key = text(name)?;
                    ensure!(key != "this", "callback scope");
                    saved.push((key, self.vars.remove(key)));
                }
                let result = self.block(list(&v[2])?);
                for (key, old) in saved {
                    if let Some(value) = old {
                        self.vars.insert(key.into(), value);
                    } else {
                        self.vars.remove(key);
                    }
                }
                result?.unwrap_or(V::Null)
            }
            "template" => self.template(v)?,
            "write" => self.write(v)?,
            "cast" => effects::cast(text(&v[1])?, self.value(&v[2])?)?,
            "default" => {
                let a = self.value(&v[1])?;
                if truth(&a, lang) {
                    a
                } else {
                    self.value(&v[2])?
                }
            }
            "isset" => json!(!self.optional(&v[1])?.is_null()),
            "empty" => json!(!truth(&self.optional(&v[1])?, lang)),
            "raise" => {
                let thrown = self.value(&v[1])?;
                effects::valid_error(&thrown)?;
                return Err(Jump::Raised(thrown).into());
            }
            "literal" => v[1].clone(),
            "local" => self
                .vars
                .get(text(&v[1])?)
                .context("missing local")?
                .clone(),
            "index" => {
                let a = self.value(&v[1])?;
                let k = self.value(&v[2])?;
                match &k {
                    V::String(s)
                        if self.host.is_some()
                            && v[1][0] == "local"
                            && v[1][1] == "this"
                            && a.is_object()
                            && a.get(s).is_none() =>
                    {
                        self.host
                            .as_mut()
                            .unwrap()
                            .resolve("receiver.field", std::slice::from_ref(&k))?
                    }
                    V::String(s)
                        if lang == Language::Javascript && s == "length" && a.is_array() =>
                    {
                        json!(list(&a)?.len())
                    }
                    V::String(s)
                        if lang == Language::Javascript && s == "length" && a.is_string() =>
                    {
                        json!(text(&a)?.encode_utf16().count())
                    }
                    V::String(s) if lang == Language::Javascript && a.is_object() => {
                        a.get(s).context("undefined property")?.clone()
                    }
                    V::String(s) if a.is_object() => a.get(s).cloned().unwrap_or(V::Null),
                    V::Number(n) if lang == Language::Javascript && a.is_array() => a
                        .get(n.as_u64().context("invalid index")? as usize)
                        .context("undefined item")?
                        .clone(),
                    V::Number(n) if a.is_array() => a
                        .get(n.as_u64().context("invalid index")? as usize)
                        .cloned()
                        .unwrap_or(V::Null),
                    _ => bail!("unsupported access"),
                }
            }
            "not" => json!(!truth(&self.value(&v[1])?, lang)),
            "binary" => {
                let op = text(&v[1])?;
                let a = if op == "??" && lang == Language::Php {
                    self.optional(&v[2])?
                } else {
                    self.value(&v[2])?
                };
                match op {
                    "&&" if lang == Language::Javascript => {
                        if truth(&a, lang) {
                            self.value(&v[3])?
                        } else {
                            a
                        }
                    }
                    "||" if lang == Language::Javascript => {
                        if truth(&a, lang) {
                            a
                        } else {
                            self.value(&v[3])?
                        }
                    }
                    "+" if lang == Language::Javascript && a.is_string() => {
                        let b = self.value(&v[3])?;
                        ensure!(b.is_string(), "JS string operand");
                        binary(".", a, b)?
                    }
                    "&&" if !truth(&a, lang) => json!(false),
                    "||" if truth(&a, lang) => json!(true),
                    "??" if !a.is_null() => a,
                    "??" => self.value(&v[3])?,
                    _ => binary(op, a, self.value(&v[3])?)?,
                }
            }
            "select" => {
                if truth(&self.value(&v[1])?, lang) {
                    self.value(&v[2])?
                } else {
                    self.value(&v[3])?
                }
            }
            "list" => V::Array(
                list(&v[1])?
                    .iter()
                    .map(|x| self.value(x))
                    .collect::<Result<_>>()?,
            ),
            "object" => {
                let mut m = serde_json::Map::new();
                for pair in list(&v[1])? {
                    m.insert(text(&pair[0])?.to_owned(), self.value(&pair[1])?);
                }
                V::Object(m)
            }
            "call" => self.call(v)?,
            "import" => {
                let symbol = text(&v[1])?;
                let args: Vec<V> = list(&v[2])?
                    .iter()
                    .map(|x| self.value(x))
                    .collect::<Result<_>>()?;
                match (symbol, args.as_slice()) {
                    ("function:count", [V::Array(a)]) => json!(a.len()),
                    ("function:strlen", [V::String(s)]) => json!(s.len()),
                    ("function:strtolower", [V::String(s)]) => json!(s.to_ascii_lowercase()),
                    ("function:strtoupper", [V::String(s)]) => json!(s.to_ascii_uppercase()),
                    ("function:trim", [V::String(s)]) => {
                        json!(s.trim_matches([' ', '\t', '\n', '\r', '\0', '\x0b']))
                    }
                    _ if self.host.is_some() => {
                        self.host.as_mut().unwrap().resolve(symbol, &args)?
                    }
                    _ => {
                        ensure!(self.calls < 256, "import limit");
                        let call = json!({"seq":self.calls,"symbol":symbol,"args":args});
                        self.calls += 1;
                        if let Some(answer) = self.answers.next() {
                            match answer {
                                Answer::Value {
                                    call: expected,
                                    result,
                                } => {
                                    ensure!(expected == call, "answer does not match import");
                                    result
                                }
                                Answer::Raised {
                                    call: expected,
                                    error,
                                } => {
                                    ensure!(expected == call, "answer does not match import");
                                    effects::valid_error(&error)?;
                                    return Err(Jump::Raised(error).into());
                                }
                            }
                        } else {
                            self.need = Some(call);
                            bail!("suspended")
                        }
                    }
                }
            }
            _ => bail!("unsupported instruction"),
        };
        if lang == Language::Javascript && out.is_number() {
            ensure!(
                number(&out)?.unsigned_abs() <= 9_007_199_254_740_991,
                "unsafe JS integer"
            );
        }
        self.bytes = self
            .bytes
            .checked_sub(serde_json::to_vec(&out)?.len())
            .context("value budget")?;
        Ok(out)
    }
    fn block(&mut self, code: &[V]) -> Result<Option<V>> {
        ensure!(self.nesting < 80, "nesting limit");
        self.nesting += 1;
        let result = self.block_inner(code);
        self.nesting -= 1;
        result
    }
    fn block_inner(&mut self, code: &[V]) -> Result<Option<V>> {
        for s in code {
            self.step()?;
            match text(&s[0])? {
                "return" => return Ok(Some(self.value(&s[1])?)),
                "eval" => {
                    self.value(&s[1])?;
                }
                "set" => {
                    let v = self.value(&s[2])?;
                    self.vars.insert(text(&s[1])?.to_owned(), v);
                }
                "append" => {
                    let v = self.value(&s[2])?;
                    self.vars
                        .entry(text(&s[1])?.to_owned())
                        .or_insert_with(|| json!([]))
                        .as_array_mut()
                        .context("expected array")?
                        .push(v);
                }
                "if" => {
                    let i = if truth(&self.value(&s[1])?, self.language) {
                        2
                    } else {
                        3
                    };
                    if let Some(r) = self.block(list(&s[i])?)? {
                        return Ok(Some(r));
                    }
                }
                "try" => {
                    if let Some(v) = self.guarded(s)? {
                        return Ok(Some(v));
                    }
                }
                "break" => return Err(Jump::Break.into()),
                "continue" => return Err(Jump::Continue.into()),
                "each" | "while" => {
                    if let Some(v) = self.iterate(s)? {
                        return Ok(Some(v));
                    }
                }
                _ => bail!("invalid statement"),
            }
        }
        Ok(None)
    }
}
impl Module {
    pub fn load(data: &[u8]) -> Result<Self> {
        ensure!(data.len() <= 64 << 20, "module size");
        let m: Self = serde_json::from_slice(data)?;
        ensure!(m.schema == "transcend.module/1", "module schema");
        Ok(m)
    }
    pub fn invoke(&self, data: &[u8]) -> Result<V> {
        ensure!(data.len() <= 512 << 10, "frame size");
        let input: Invocation = serde_json::from_slice(data)?;
        self.execute(input, None)
    }
    fn execute<'a>(&'a self, input: Invocation, host: Option<&'a mut dyn Host>) -> Result<V> {
        let p = self
            .procedures
            .get(&input.entry)
            .context("unknown procedure")?;
        ensure!(p.public, "private procedure");
        let Some(code) = &p.body else {
            return Ok(json!({"status":"requires_host"}));
        };
        ensure!(
            input
                .args
                .keys()
                .all(|k| k == "this" || p.params.contains(k))
                && p.params.iter().all(|k| input.args.contains_key(k)),
            "argument mismatch"
        );
        let mut f = Frame {
            host,
            module: self,
            depth: 0,
            nesting: 0,
            language: p.language,
            vars: input.args,
            fuel: 50000,
            bytes: 4 << 20,
            answers: input.answers.into_iter(),
            need: None,
            calls: 0,
            dirty: false,
        };
        let mut reply = match f.block(code) {
            Ok(value) => {
                ensure!(f.answers.len() == 0, "unused answers");
                json!({"status":"returned","value":value})
            }
            Err(_) if f.need.is_some() => return Ok(json!({"status":"import","call":f.need})),
            Err(e) => match e.downcast_ref::<Jump>() {
                Some(Jump::Raised(error)) => {
                    ensure!(f.answers.len() == 0, "unused answers");
                    json!({"status":"raised","error":error})
                }
                _ => return Err(anyhow!("procedure stopped: {e}")),
            },
        };
        if f.dirty {
            reply["state"] = f.vars.remove("this").context("missing receiver state")?;
        }
        Ok(reply)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn internal_calls_restore_caller_and_share_imports() {
        let module = Module::load(&serde_json::to_vec(&json!({
            "schema":"transcend.module/1",
            "procedures":{
                "outer":{"params":["x"],"public":true,"body":[["return",["binary","+",
                    ["call","inner",true,[["literal",5]]],["local","x"]]]]},
                "inner":{"params":["x"],"signature":["int","int"],"body":[["return",["import","read",[["local","x"],["local","this"]]]]]},
                "loop":{"params":[],"public":true,"body":[["return",["call","loop",false,[]]]]}
            }
        })).unwrap()).unwrap();
        let mut frame = json!({"entry":"outer","args":{"x":7,"this":"context"}});
        let run = |v: &V| module.invoke(&serde_json::to_vec(v).unwrap());
        let reply = run(&frame).unwrap();
        assert_eq!(reply["call"]["args"], json!([5, "context"]));
        frame["answers"] = json!([{"call":reply["call"],"result":4}]);
        assert_eq!(run(&frame).unwrap()["value"], 11);
        frame["answers"][0]["result"] = json!("four");
        assert!(run(&frame).is_err());
        assert!(run(&json!({"entry":"inner","args":{"x":7}})).is_err());
        assert!(run(&json!({"entry":"loop","args":{}})).is_err());
    }
}
