//! Pure snapshot operations only. Unrecognised behaviour asks the calling host.
use super::*;
use chrono::NaiveDate;

fn property(name: &str) -> Option<String> {
    let s = name
        .strip_prefix("get_")
        .or_else(|| name.strip_prefix("get"))?;
    let mut chars = s.chars();
    Some(chars.next()?.to_lowercase().chain(chars).collect())
}
fn calendar(value: &str) -> Option<i64> {
    Some(
        NaiveDate::parse_from_str(value, "%Y-%m-%d")
            .ok()?
            .and_hms_opt(0, 0, 0)?
            .and_utc()
            .timestamp(),
    )
}

impl Transaction<'_> {
    pub(super) fn port(&mut self, symbol: &str, args: &[V]) -> Result<Option<V>> {
        let setting = |key: &str| self.config.get(&self.owner)?.get(key).cloned();
        let data = match (symbol, args) {
            (name, []) if name.starts_with("js:global:") || name.starts_with("constant:") => {
                return Ok(setting("@bindings").and_then(|values| values.get(name).cloned()));
            }
            ("function:is_string", [v]) => json!(v.is_string()),
            ("function:is_null", [v]) => json!(v.is_null()),
            ("function:is_bool", [v]) => json!(v.is_boolean()),
            ("function:is_int", [v]) => json!(v.is_i64()),
            ("function:is_array", [v]) if !v.is_object() => json!(v.is_array()),
            ("function:array_values", [V::Array(values)]) => json!(values),
            ("function:array_keys", [V::Array(values)]) => {
                json!((0..values.len()).collect::<Vec<_>>())
            }
            ("function:in_array", [needle, V::Array(values), V::Bool(true)])
                if !needle.is_object() && !needle.is_array() =>
            {
                json!(values.contains(needle))
            }
            ("function:array_key_exists", [V::String(key), V::Object(values)]) => {
                json!(values.contains_key(key))
            }
            ("function:str_starts_with", [V::String(s), V::String(part)]) => {
                json!(s.starts_with(part))
            }
            ("function:str_ends_with", [V::String(s), V::String(part)]) => json!(s.ends_with(part)),
            ("function:str_contains", [V::String(s), V::String(part)]) => json!(s.contains(part)),
            ("js:method:includes", [V::String(s), V::String(part)]) => json!(s.contains(part)),
            ("js:method:includes", [V::Array(values), needle])
                if !needle.is_array() && !needle.is_object() =>
            {
                json!(values.contains(needle))
            }
            ("js:method:toUpperCase", [V::String(s)]) if s.is_ascii() => {
                json!(s.to_ascii_uppercase())
            }
            ("js:method:toLowerCase", [V::String(s)]) if s.is_ascii() => {
                json!(s.to_ascii_lowercase())
            }
            ("method:_get", [V::Object(values), V::String(key)]) if values.contains_key(key) => {
                values[key].clone()
            }
            (name, [obj]) if name.starts_with("instanceof:") => {
                if obj.is_null() || !obj.is_object() {
                    json!(false)
                } else if let Some(classes) = obj.get("@classes").and_then(V::as_array) {
                    json!(classes.iter().any(|c| c
                        .as_str()
                        .is_some_and(|s| s.eq_ignore_ascii_case(&name[11..]))))
                } else {
                    return Ok(None);
                }
            }
            ("function:is_admin", []) => setting("@admin").unwrap_or(json!(false)),
            ("function:defined", [V::String(name)]) if name == "DOING_AJAX" => {
                setting("@ajax").unwrap_or(json!(false))
            }
            ("method:add_fee", [_, V::String(label), amount]) => {
                return self.port(
                    symbol,
                    &[V::Null, json!(label), amount.clone(), V::Bool(false)],
                )
            }
            ("function:get_option", [V::String(key), default]) => {
                setting(key).unwrap_or_else(|| default.clone())
            }
            ("function:get_option", [V::String(key)]) => setting(key).unwrap_or(json!(false)),
            ("function:absint", [v]) => json!(effects::cast("int", v.clone())?
                .as_i64()
                .context("integer")?
                .unsigned_abs()),
            ("function:strtotime", [V::String(date)]) => {
                let value = if date == "today" {
                    self.today.as_deref()
                } else {
                    Some(date.as_str())
                };
                if let Some(timestamp) = value.and_then(calendar) {
                    json!(timestamp)
                } else {
                    return Ok(None);
                }
            }
            ("function:date", [V::String(fmt)]) if fmt == "c" && self.now.is_some() => {
                json!(self.now)
            }
            ("function:__", [V::String(template), rest @ ..]) => {
                let mut value = template.clone();
                // Magento positional placeholders. WordPress domains have no %1 marker.
                for (i, item) in rest.iter().enumerate() {
                    let token = format!("%{}", i + 1);
                    if value.contains(&token) {
                        let replacement = match item {
                            V::String(s) => s.clone(),
                            V::Number(n) => n.to_string(),
                            _ => return Ok(None),
                        };
                        let count = value.matches(&token).count();
                        ensure!(
                            value.len() + replacement.len() * count <= 65536,
                            "translation limit"
                        );
                        value = value.replace(&token, &replacement);
                    }
                }
                V::String(value)
            }
            ("new:Shopware\\Core\\Framework\\DataAbstractionLayer\\Search\\Criteria", []) => {
                json!({"criteria":[]})
            }
            ("method:getData", [V::Object(object), V::String(key)]) => {
                object.get(key).cloned().unwrap_or(V::Null)
            }
            ("method:getOptionByCode", [V::Object(object), V::String(key)])
                if object.contains_key("options") =>
            {
                object["options"].get(key).cloned().unwrap_or(V::Null)
            }
            (
                "method:getString" | "method:getBool" | "method:getInt" | "method:getFloat"
                | "method:get",
                [service, V::String(key), ..],
            ) if service.get("port").and_then(V::as_str) == Some("config") => {
                let value = setting(key).unwrap_or(V::Null);
                match symbol {
                    "method:getString" => effects::cast("string", value)?,
                    "method:getInt" => effects::cast("int", value)?,
                    "method:getFloat" => effects::cast("float", value)?,
                    "method:getBool" => effects::cast("bool", value)?,
                    _ => value,
                }
            }
            ("method:set", [service, V::String(key), v])
                if service.get("port").and_then(V::as_str) == Some("config") =>
            {
                self.config
                    .entry(self.owner.clone())
                    .or_default()
                    .insert(key.clone(), v.clone());
                self.propose("config.set", json!({"key":key,"value":v}))?
            }
            ("method:add_fee", [_, V::String(label), amount, taxable, ..]) if args.len() == 4 => {
                let value = amount.as_f64().context("fee amount")?;
                let cents = (value * 100.).round();
                ensure!(
                    value >= 0.0
                        && cents < 1e10
                        && (cents - value * 100.).abs() < 1e-6
                        && taxable.is_boolean(),
                    "fee profile"
                );
                self.propose(
                    "cart.fee",
                    json!({"label":label,"cents":cents as i64,"taxable":taxable}),
                )?
            }
            ("function:wc_add_notice", [message, level]) => {
                self.propose("notice", json!({"message":message,"level":level}))?
            }
            ("method:setData", [object, V::String(key), value]) if object.is_object() => {
                self.propose(
                    "record.set",
                    json!({"key":key,"value":value,"id":object.get("id")}),
                )?;
                let mut result = object.clone();
                result[key] = value.clone();
                result
            }
            ("method:addCommentToStatusHistory", [object, message]) => self.propose(
                "order.note",
                json!({"message":message,"id":object.get("id")}),
            )?,
            (_, [object]) if object.is_object() => {
                let name = symbol
                    .strip_prefix("method:")
                    .or_else(|| symbol.strip_prefix("js:method:"));
                if let Some(predicate) =
                    name.filter(|n| n.starts_with("is") || n.starts_with("has"))
                {
                    return Ok(object.get(predicate).filter(|v| v.is_boolean()).cloned());
                }
                return Ok(name.and_then(property).and_then(|k| object.get(k).cloned()));
            }
            _ => return Ok(None),
        };
        Ok(Some(data))
    }
}
