//! Small, deterministic procedure interpreter. Imports suspend execution.
//! A host may replay a call with exact, ordered answers. No ambient I/O or reflection.
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde::Deserialize;
use serde_json::{json, Value as V};
use std::collections::BTreeMap;

#[derive(Deserialize)]
struct Procedure {
    #[serde(default)]
    language: Language,
    params: Vec<String>,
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
#[serde(deny_unknown_fields)]
struct Answer {
    call: V,
    result: V,
}

#[derive(Deserialize, Clone, Copy, PartialEq, Default)]
#[serde(rename_all = "lowercase")]
enum Language {
    #[default]
    Php,
    Javascript,
}
struct Frame {
    language: Language,
    vars: BTreeMap<String, V>,
    fuel: usize,
    bytes: usize,
    answers: std::vec::IntoIter<Answer>,
    need: Option<V>,
    calls: usize,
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
        "." => Ok(json!(format!("{}{}", text(&a)?, text(&b)?))),
        "&&" | "||" => Ok(json!(truth(&b, Language::Php))),
        _ => {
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

impl Frame {
    fn step(&mut self) -> Result<()> {
        self.fuel = self.fuel.checked_sub(1).context("operation limit")?;
        Ok(())
    }
    fn value(&mut self, v: &V) -> Result<V> {
        self.step()?;
        let lang = self.language;
        let out = match text(&v[0])? {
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
                let a = self.value(&v[2])?;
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
                        binary(".", a, self.value(&v[3])?)?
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
                    _ => {
                        ensure!(self.calls < 256, "import limit");
                        let call = json!({"seq":self.calls,"symbol":symbol,"args":args});
                        self.calls += 1;
                        if let Some(answer) = self.answers.next() {
                            ensure!(answer.call == call, "answer does not match import");
                            answer.result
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
                "each" => {
                    let seq = self.value(&s[2])?;
                    for item in list(&seq)? {
                        self.step()?;
                        self.vars.insert(text(&s[1])?.to_owned(), item.clone());
                        if let Some(r) = self.block(list(&s[3])?)? {
                            return Ok(Some(r));
                        }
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
            language: p.language,
            vars: input.args,
            fuel: 50000,
            bytes: 4 << 20,
            answers: input.answers.into_iter(),
            need: None,
            calls: 0,
        };
        match f.block(code) {
            Ok(value) => {
                ensure!(f.answers.len() == 0, "unused answers");
                Ok(json!({"status":"returned","value":value}))
            }
            Err(_) if f.need.is_some() => Ok(json!({"status":"import","call":f.need})),
            Err(e) => Err(anyhow!("procedure stopped: {e}")),
        }
    }
}
