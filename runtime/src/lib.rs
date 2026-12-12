//! Typed, pure decisions. All monetary values in the v1 profile are EUR cents.
mod ffi;
mod flow;
mod guest;
pub mod module;
use anyhow::{ensure, Context, Result};
use chrono::NaiveDate;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Plan {
    schema: String,
    currency: String,
    tenant: String,
    policy: Policy,
    rules: Vec<Rule>,
}
#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Policy {
    Review,
    Stack,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Rule {
    id: String,
    owner: String,
    when: Vec<(Field, Op, u64)>,
    emit: Effect,
}
#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Field {
    Gross,
    Net,
    MaxQuantity,
    Count,
}
#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Op {
    Lt,
    Ge,
    Gt,
    Le,
    Eq,
}
#[derive(Clone, Copy, Serialize, Deserialize, Debug)]
#[serde(rename_all = "snake_case")]
pub enum Tax {
    Goods,
    None,
}
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Effect {
    Fee {
        net: u64,
        tax: Tax,
        purpose: String,
        label: String,
    },
    Discount {
        bps: u16,
        exclude_topsellers: bool,
        label: String,
    },
    Reject {
        message: String,
    },
    Date {
        key: String,
        lead: u16,
        required: bool,
        weekdays_only: bool,
    },
    WasmFee {
        wat: String,
        cap: u64,
        tax: Tax,
        purpose: String,
        label: String,
    },
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub tenant: String,
    pub currency: String,
    pub revision: String,
    pub items: Vec<Item>,
    #[serde(default)]
    pub checkout: Option<Checkout>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Checkout {
    pub today: NaiveDate,
    pub fields: BTreeMap<String, String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Item {
    pub id: String,
    pub gross: u64,
    pub net: u64,
    pub qty: u32,
    pub topseller: bool,
}
#[derive(Serialize, Debug)]
#[serde(tag = "op", rename_all = "snake_case")]
pub enum Proposal<'a> {
    Fee {
        id: &'a str,
        owner: &'a str,
        net: u64,
        tax: Tax,
        label: &'a str,
    },
    Discount {
        id: &'a str,
        owner: &'a str,
        bps: u16,
        items: Vec<&'a str>,
        label: &'a str,
    },
}
#[derive(Serialize, Debug)]
pub struct Response<'a> {
    plan: &'a str,
    tenant: &'a str,
    revision: &'a str,
    pub proposals: Vec<Proposal<'a>>,
    pub errors: Vec<String>,
    pub review: BTreeMap<&'a str, Vec<&'a str>>,
    pub order_fields: BTreeMap<&'a str, String>,
}
pub struct Program {
    plan: Plan,
    pub digest: String,
    guests: BTreeMap<String, guest::Guest>,
}
fn name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 128
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}
const MAX_FEE: u64 = 1_000_000;
impl Program {
    pub fn load(bytes: &[u8]) -> Result<Self> {
        ensure!(bytes.len() <= 2 << 20, "plan too large");
        let plan: Plan = serde_json::from_slice(bytes)?;
        ensure!(
            plan.schema == "transcend.plan/1" && plan.currency == "EUR" && name(&plan.tenant),
            "unsupported profile"
        );
        ensure!(
            !plan.rules.is_empty() && plan.rules.len() <= 512,
            "invalid rule count"
        );
        let mut ids = BTreeSet::new();
        let mut fields = BTreeSet::new();
        let mut guests = BTreeMap::new();
        for r in &plan.rules {
            ensure!(
                name(&r.id) && name(&r.owner) && ids.insert(&r.id) && r.when.len() <= 16,
                "invalid or duplicate rule"
            );
            match &r.emit {
                Effect::Fee {
                    net,
                    purpose,
                    label,
                    ..
                }
                | Effect::WasmFee {
                    cap: net,
                    purpose,
                    label,
                    ..
                } => {
                    ensure!(
                        (1..=MAX_FEE).contains(net)
                            && name(purpose)
                            && !label.is_empty()
                            && label.len() <= 180,
                        "invalid fee"
                    );
                    if let Effect::WasmFee { wat, .. } = &r.emit {
                        ensure!(guests.len() < 8, "too many guests");
                        guests.insert(r.id.clone(), guest::Guest::new(wat)?);
                    }
                }
                Effect::Discount { bps, label, .. } => ensure!(
                    (1..=10000).contains(bps) && !label.is_empty() && label.len() <= 180,
                    "invalid discount"
                ),
                Effect::Reject { message } => ensure!(
                    !message.is_empty() && message.len() <= 256,
                    "invalid rejection"
                ),
                Effect::Date { key, lead, .. } => ensure!(
                    name(key)
                        && key.len() <= 48
                        && !key.contains('.')
                        && *lead <= 365
                        && r.when.is_empty()
                        && fields.insert(key),
                    "invalid or duplicate checkout field"
                ),
            }
        }
        Ok(Self {
            plan,
            digest: format!("{:x}", Sha256::digest(bytes)),
            guests,
        })
    }

    pub fn run<'a>(&'a self, req: &'a Request) -> Result<Response<'a>> {
        use chrono::{Datelike, Days};
        ensure!(
            req.tenant == self.plan.tenant
                && req.currency == self.plan.currency
                && name(&req.revision),
            "scope mismatch"
        );
        ensure!(req.items.len() <= 1024, "too many lines");
        let mut seen = BTreeSet::new();
        let (mut gross, mut net, mut max) = (0u64, 0u64, 0u64);
        for i in &req.items {
            ensure!(
                name(&i.id)
                    && seen.insert(&i.id)
                    && i.net <= i.gross
                    && i.gross <= 1_000_000_000_000
                    && i.qty > 0,
                "invalid item"
            );
            gross += i.gross;
            net += i.net;
            max = max.max(i.qty.into());
        }
        let mut out = Response {
            tenant: &req.tenant,
            revision: &req.revision,
            plan: &self.digest,
            proposals: vec![],
            errors: vec![],
            review: BTreeMap::new(),
            order_fields: BTreeMap::new(),
        };
        let mut known = BTreeSet::new();
        for r in &self.plan.rules {
            if !r.when.iter().all(|(f, op, n)| {
                let v = match f {
                    Field::Gross => gross,
                    Field::Net => net,
                    Field::MaxQuantity => max,
                    Field::Count => req.items.len() as u64,
                };
                match op {
                    Op::Lt => v < *n,
                    Op::Le => v <= *n,
                    Op::Gt => v > *n,
                    Op::Ge => v >= *n,
                    Op::Eq => v == *n,
                }
            }) {
                continue;
            }
            let (id, owner) = (r.id.as_str(), r.owner.as_str());
            match &r.emit {
                Effect::Date {
                    key,
                    lead,
                    required,
                    weekdays_only,
                } => {
                    known.insert(key);
                    if let Some(c) = &req.checkout {
                        let s = c.fields.get(key).map(String::as_str).unwrap_or("");
                        if s.is_empty() && !*required {
                            continue;
                        }
                        let earliest = c
                            .today
                            .checked_add_days(Days::new((*lead).into()))
                            .context("calendar overflow")?;
                        match s.parse::<NaiveDate>() {
                            Ok(d)
                                if s.len() == 10
                                    && s == d.to_string()
                                    && d >= earliest
                                    && (!weekdays_only
                                        || d.weekday().number_from_monday() <= 5) =>
                            {
                                out.order_fields.insert(key, s.to_owned());
                            }
                            _ => out.errors.push(format!("invalid_date:{key}")),
                        }
                    }
                }
                Effect::Reject { message } => out.errors.push(message.clone()),
                _ if req.items.is_empty() => continue,
                Effect::Discount {
                    bps,
                    exclude_topsellers,
                    label,
                } => {
                    let items: Vec<_> = req
                        .items
                        .iter()
                        .filter(|i| !(*exclude_topsellers && i.topseller))
                        .map(|i| i.id.as_str())
                        .collect();
                    if !items.is_empty() {
                        out.proposals.push(Proposal::Discount {
                            id,
                            owner,
                            bps: *bps,
                            items,
                            label,
                        })
                    }
                }
                Effect::Fee {
                    net: amount,
                    tax,
                    purpose,
                    label,
                }
                | Effect::WasmFee {
                    cap: amount,
                    tax,
                    purpose,
                    label,
                    ..
                } => {
                    let value = if let Some(g) = self.guests.get(id) {
                        g.fee(gross, net)?
                    } else {
                        *amount
                    };
                    ensure!(value <= *amount, "guest exceeded fee capability");
                    if value > 0 {
                        out.review.entry(purpose).or_default().push(id);
                        out.proposals.push(Proposal::Fee {
                            id,
                            owner,
                            net: value,
                            tax: *tax,
                            label,
                        });
                    }
                }
            }
        }
        if let Some(c) = &req.checkout {
            ensure!(
                c.fields.keys().all(|k| known.contains(k)),
                "undeclared checkout field"
            );
        }
        out.review.retain(|_, ids| ids.len() > 1);
        if matches!(self.plan.policy, Policy::Review) && !out.review.is_empty() {
            out.errors.push("fee_overlap".into())
        }
        if !out.errors.is_empty() {
            out.order_fields.clear();
        }
        Ok(out)
    }
}
