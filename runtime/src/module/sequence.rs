//! Ordered JSON transformations. The caller's lexical bindings are restored even
//! on suspension. The iteration, body and any imports share the same VM budgets.
use super::{json, list, text, truth, Frame, Language, V};
use anyhow::{bail, ensure, Context, Result};

impl Frame<'_> {
    pub(super) fn sequence(&mut self, n: &V) -> Result<V> {
        let op = text(&n[1])?;
        ensure!(
            matches!(
                op,
                "map" | "filter" | "some" | "every" | "reduce" | "forEach" | "findIndex"
            ),
            "unknown sequence operation"
        );
        let elements = self.value(&n[2])?;
        let data = list(&elements)?;
        let params = list(&n[3])?.iter().map(text).collect::<Result<Vec<_>>>()?;
        let reduce = op == "reduce";
        ensure!(params.len() <= if reduce { 3 } else { 2 }, "callback arity");
        for (i, key) in params.iter().enumerate() {
            ensure!(
                *key != "this" && !params[..i].contains(key),
                "invalid parameter"
            );
        }
        let mut acc = if reduce { self.value(&n[5])? } else { V::Null };
        let mut results = Vec::new();
        for (index, item) in data.iter().enumerate() {
            self.step()?;
            let position = json!(index);
            let inputs = [&acc, item, &position];
            let mut previous = Vec::new();
            for (&key, value) in params.iter().zip(&inputs[usize::from(!reduce)..]) {
                self.bytes = self
                    .bytes
                    .checked_sub(serde_json::to_vec(value)?.len())
                    .context("iteration budget")?;
                previous.push((key, self.vars.insert(key.to_owned(), (*value).clone())));
            }
            let observed = self.value(&n[4]);
            for (key, old) in previous {
                if let Some(value) = old {
                    self.vars.insert(key.to_owned(), value);
                } else {
                    self.vars.remove(key);
                }
            }
            let value = observed?;
            match op {
                "map" => results.push(value),
                "filter" if truth(&value, self.language) => results.push(item.clone()),
                "some" if truth(&value, self.language) => return Ok(json!(true)),
                "every" if !truth(&value, self.language) => return Ok(json!(false)),
                "findIndex" if truth(&value, self.language) => return Ok(json!(index)),
                "reduce" => acc = value,
                _ => {}
            }
        }
        Ok(match op {
            "forEach" => V::Null,
            "findIndex" => json!(-1),
            "reduce" => acc,
            "some" => json!(false),
            "every" => json!(true),
            _ => V::Array(results),
        })
    }

    pub(super) fn template(&mut self, n: &V) -> Result<V> {
        ensure!(self.language == Language::Javascript, "template language");
        let mut result = String::new();
        for part in list(&n[1])? {
            match self.value(part)? {
                V::String(s) => result.push_str(&s),
                V::Null => result.push_str("null"),
                V::Bool(b) => result.push_str(if b { "true" } else { "false" }),
                V::Number(k) if k.as_i64().is_some_and(|x| x.unsigned_abs() < (1 << 53)) => {
                    result.push_str(&k.to_string())
                }
                _ => bail!("requires host string coercion"),
            }
        }
        Ok(V::String(result))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::module::Module;
    #[test]
    fn lexical_map_replay_and_short_circuit() {
        let module = Module::load(&serde_json::to_vec(&json!({
            "schema":"transcend.module/1",
            "procedures":{"items":{"language":"javascript","public":true,"params":["x"],"body":[
                ["set","result",["sequence","some",["literal",[1,2]],["x"],["import","check",[["local","x"]]]]],
                ["return",["template",[["local","x"],["literal",":"],["local","result"]]]]
            ]}}
        })).unwrap()).unwrap();
        let mut frame = json!({"entry":"items","args":{"x":"kept"}});
        let run = |x: &V| module.invoke(&serde_json::to_vec(x).unwrap());
        let reply = run(&frame).unwrap();
        assert_eq!(reply["call"]["args"], json!([1]));
        frame["answers"] = json!([{"call":reply["call"],"result":true}]);
        assert_eq!(run(&frame).unwrap()["value"], "kept:true");
    }
}
