//! State is invocation-local JSON. Imports and raised application errors are data.
//! Limits and invalid programs never become catchable application exceptions.
use super::*;

#[derive(Debug)]
pub(super) enum Jump {
    Break,
    Continue,
    Raised(V),
}
impl std::fmt::Display for Jump {
    fn fmt(&self, out: &mut std::fmt::Formatter) -> std::fmt::Result {
        out.write_str("control transfer")
    }
}
impl std::error::Error for Jump {}

pub(super) fn scalar(v: &V) -> Result<String> {
    Ok(match v {
        V::Null | V::Bool(false) => String::new(),
        V::Bool(true) => "1".into(),
        V::String(s) => s.clone(),
        V::Number(n) if n.is_i64() => n.to_string(),
        _ => bail!("requires scalar string representation"),
    })
}
pub(super) fn cast(kind: &str, v: V) -> Result<V> {
    Ok(match kind {
        "bool" => json!(truth(&v, Language::Php)),
        "string" => V::String(scalar(&v)?),
        "array" if v.is_array() || v.is_object() => v,
        "array" if v.is_null() => json!([]),
        "array" => json!([v]),
        "int" | "float" => {
            if kind == "int" && v.is_i64() {
                return Ok(v);
            }
            let n = match v {
                V::Null | V::Bool(false) => 0.0,
                V::Bool(true) => 1.0,
                V::Number(n) => n.as_f64().context("numeric range")?,
                V::String(s) => s.trim().parse::<f64>().context("numeric string")?,
                _ => bail!("requires number"),
            };
            ensure!(n.is_finite(), "non-finite cast");
            if kind == "int" {
                ensure!(n.abs() <= 9_007_199_254_740_991.0, "cast range");
                json!(n as i64)
            } else {
                json!(n)
            }
        }
        _ => bail!("unknown cast"),
    })
}

pub(super) fn decimal(op: &str, a: &V, b: &V) -> Result<V> {
    let x = a.as_f64().context("left number")?;
    let y = b.as_f64().context("right number")?;
    let n = match op {
        "+" => x + y,
        "-" => x - y,
        "*" => x * y,
        "/" if y != 0.0 => x / y,
        ">" => return Ok(json!(x > y)),
        ">=" => return Ok(json!(x >= y)),
        "<" => return Ok(json!(x < y)),
        "<=" => return Ok(json!(x <= y)),
        _ => bail!("unsupported decimal operation"),
    };
    ensure!(n.is_finite(), "decimal range");
    Ok(json!(n))
}

fn put(slot: &mut V, keys: &[V], value: V) -> Result<()> {
    let Some((key, tail)) = keys.split_first() else {
        *slot = value;
        return Ok(());
    };
    if slot.is_null() {
        *slot = if key.is_string() {
            json!({})
        } else {
            json!([])
        }
    }
    if slot.is_array() && key.is_string() {
        ensure!(list(slot)?.is_empty(), "mixed sequence and record");
        *slot = json!({});
    }
    let child = match slot {
        V::Object(obj) => {
            let k = text(key)?;
            ensure!(k.parse::<i64>().is_err(), "numeric record key");
            obj.entry(k).or_insert(V::Null)
        }
        V::Array(items) => {
            let i = if key.is_null() {
                items.len()
            } else {
                key.as_u64().context("index")? as usize
            };
            ensure!(i <= items.len(), "sparse array");
            if i == items.len() {
                items.push(V::Null);
            }
            &mut items[i]
        }
        _ => bail!("expected writable container"),
    };
    put(child, tail, value)
}
fn limit_depth(v: &V, left: usize) -> Result<()> {
    ensure!(left > 0, "state nesting");
    match v {
        V::Array(items) => {
            for x in items {
                limit_depth(x, left - 1)?
            }
        }
        V::Object(obj) => {
            for x in obj.values() {
                limit_depth(x, left - 1)?
            }
        }
        _ => {}
    }
    Ok(())
}
pub(super) fn valid_error(v: &V) -> Result<()> {
    let class = text(&v["type"])?;
    ensure!(
        !class.is_empty() && class.len() <= 512,
        "invalid exception type"
    );
    if let Some(types) = v.get("parents") {
        for t in list(types)? {
            text(t)?;
        }
    }
    Ok(())
}

impl Frame<'_> {
    pub(super) fn write(&mut self, n: &V) -> Result<V> {
        let name = text(&n[1])?;
        ensure!(list(&n[2])?.len() <= 24, "path limit");
        let keys = list(&n[2])?
            .iter()
            .map(|x| self.value(x))
            .collect::<Result<Vec<_>>>()?;
        ensure!(name != "this" || !keys.is_empty(), "replace receiver");
        let val = self.value(&n[3])?;
        let root = self.vars.entry(name.to_string()).or_insert(V::Null);
        put(root, &keys, val.clone())?;
        limit_depth(root, 64)?;
        if name == "this" {
            self.dirty = true
        }
        Ok(val)
    }

    pub(super) fn optional(&mut self, expr: &V) -> Result<V> {
        self.step()?;
        match text(&expr[0])? {
            "local" => Ok(self.vars.get(text(&expr[1])?).cloned().unwrap_or(V::Null)),
            "index" => {
                let parent = self.optional(&expr[1])?;
                let key = self.value(&expr[2])?;
                if parent.is_null() {
                    return Ok(V::Null);
                }
                Ok(match (&parent, &key) {
                    (V::Object(obj), V::String(s)) => obj.get(s).cloned().unwrap_or(V::Null),
                    (V::Array(arr), V::Number(n)) => n
                        .as_u64()
                        .and_then(|i| arr.get(i as usize))
                        .cloned()
                        .unwrap_or(V::Null),
                    (V::Array(arr), V::String(_)) if arr.is_empty() => V::Null,
                    _ => bail!("unsupported optional access"),
                })
            }
            _ => self.value(expr),
        }
    }

    pub(super) fn guarded(&mut self, s: &V) -> Result<Option<V>> {
        let mut outcome = self.block(list(&s[1])?);
        if let Some(Jump::Raised(err)) = outcome
            .as_ref()
            .err()
            .and_then(|e| e.downcast_ref::<Jump>())
        {
            for handler in list(&s[2])? {
                let accepts = list(&handler[0])?.iter().any(|kind| {
                    kind == "Throwable"
                        || kind == &err["type"]
                        || err["parents"]
                            .as_array()
                            .is_some_and(|parents| parents.contains(kind))
                });
                if accepts {
                    if let Some(name) = handler[1].as_str() {
                        self.vars.insert(name.to_owned(), err.clone());
                    }
                    outcome = self.block(list(&handler[2])?);
                    break;
                }
            }
        }
        // Never run cleanup on a suspended frame. A later exact replay will reach it.
        if outcome.as_ref().err().is_some_and(|e| !e.is::<Jump>()) {
            return outcome;
        }
        if let Some(v) = self.block(list(&s[3])?)? {
            return Ok(Some(v));
        }
        outcome
    }

    pub(super) fn iterate(&mut self, s: &V) -> Result<Option<V>> {
        let condition = s[0] == "while";
        let mut entries = if condition {
            Vec::new()
        } else {
            match self.value(&s[2])? {
                V::Array(seq) => seq
                    .into_iter()
                    .enumerate()
                    .map(|(i, x)| (json!(i), x))
                    .collect(),
                V::Object(map) => map.into_iter().map(|(k, x)| (V::String(k), x)).collect(),
                _ => bail!("expected iterable"),
            }
        }
        .into_iter();
        loop {
            self.step()?;
            if condition {
                if !truth(&self.value(&s[1])?, self.language) {
                    break;
                }
            } else if let Some((key, value)) = entries.next() {
                if let Some(name) = s[4].as_str() {
                    self.vars.insert(name.into(), key);
                }
                self.vars.insert(text(&s[1])?.into(), value);
            } else {
                break;
            }
            let body = if condition { &s[2] } else { &s[3] };
            match self.block(list(body)?) {
                Ok(None) => {}
                Err(ref e) if matches!(e.downcast_ref::<Jump>(), Some(Jump::Break)) => break,
                Err(ref e) if matches!(e.downcast_ref::<Jump>(), Some(Jump::Continue)) => continue,
                outcome => return outcome,
            }
        }
        Ok(None)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn run(body: V, args: V, answers: V) -> Result<V> {
        let module = Module::load(&serde_json::to_vec(
            &json!({"schema":"transcend.module/1","procedures":{
                "main":{"body":body,"params":[],"public":true}
            }}),
        )?)?;
        module.invoke(&serde_json::to_vec(
            &json!({"entry":"main","args":args,"answers":answers}),
        )?)
    }
    #[test]
    fn host_failure_is_catchable_but_suspension_and_rejection_are_not() {
        let code = json!([[
            "try",
            [["return", ["import", "load", []]]],
            [[
                ["Offline"],
                "err",
                [[
                    "return",
                    ["index", ["local", "err"], ["literal", "message"]]
                ]]
            ]],
            [[
                "eval",
                ["write", "this", [["literal", "closed"]], ["literal", true]]
            ]]
        ]]);
        let call = json!({"seq":0,"symbol":"load","args":[]});
        let first = run(code.clone(), json!({}), json!([])).unwrap();
        assert_eq!(first, json!({"status":"import","call":call}));
        let err = json!({"type":"Offline","message":"gone"});
        assert_eq!(
            run(code.clone(), json!({}), json!([{"call":call,"error":err}])).unwrap(),
            json!({"status":"returned","value":"gone","state":{"closed":true}})
        );
        assert!(run(code.clone(), json!({}), json!([{"call":{},"error":err}])).is_err());
        assert!(run(
            code.clone(),
            json!({}),
            json!([{"call":call,"error":err,"result":5}])
        )
        .is_err());
        assert_eq!(
            run(
                code,
                json!({}),
                json!([{"call":call,"error":{"type":"Unknown"}}])
            )
            .unwrap(),
            json!({"status":"raised","error":{"type":"Unknown"},"state":{"closed":true}})
        );
    }
    #[test]
    fn loop_and_state_limits() {
        let code = json!([["each","v",["literal",{"a":"7","b":"","c":"3"}],[
            ["if",["empty",["local","v"]],[["continue"]],[]],
            ["eval",["write","this",[["literal","output"],["local","key"]],["cast","int",["local","v"]]]]
        ],"key"]]);
        assert_eq!(
            run(code, json!({"this":{"keep":true}}), json!([])).unwrap()["state"],
            json!({"keep":true,"output":{"a":7,"c":3}})
        );
        assert!(run(
            json!([["while", ["literal", true], []]]),
            json!({}),
            json!([])
        )
        .is_err());
        assert!(run(
            json!([[
                "eval",
                ["write", "this", [["literal", 999999999]], ["literal", 1]]
            ]]),
            json!({}),
            json!([])
        )
        .is_err());
    }
}
