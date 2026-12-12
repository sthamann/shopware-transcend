use serde_json::{json, Value};
use transcend::{Program, Request};

fn plan(effects: Vec<Value>) -> Value {
    let rules: Vec<_> = effects
        .into_iter()
        .enumerate()
        .map(|(i, e)| json!({"owner":"sample","id":format!("rule{i}"),"when":[],"emit":e}))
        .collect();
    json!({"schema":"transcend.plan/1","currency":"EUR","tenant":"test","policy":"review","rules":rules})
}
fn cart() -> Request {
    serde_json::from_value(json!({"tenant":"test","currency":"EUR","revision":"r1",
        "items":[{"id":"a","net":4202,"gross":5000,"qty":2,"topseller":true},
                 {"id":"b","net":4201,"gross":4999,"qty":1,"topseller":false}]}))
    .unwrap()
}
fn load(v: Value) -> Program {
    Program::load(&serde_json::to_vec(&v).unwrap()).unwrap()
}
fn fee() -> Value {
    json!({"op":"fee","net":495,"purpose":"low","tax":"goods","label":"Fee"})
}

#[test]
fn rejects_scope_and_duplicate_lines() {
    let p = load(plan(vec![fee()]));
    let mut c = cart();
    c.tenant = "other".into();
    assert!(p.run(&c).is_err());
    c = cart();
    c.currency = "GBP".into();
    assert!(p.run(&c).is_err());
    c = cart();
    c.items[1].id = "a".into();
    assert!(p.run(&c).is_err());
}
#[test]
fn plan_admission() {
    let mut bad = plan(vec![fee(), fee()]);
    bad["rules"][1]["id"] = json!("rule0");
    for v in [
        bad,
        plan(vec![json!({"op":"system"})]),
        plan(vec![
            json!({"op":"discount","bps":10001,"label":"discount","exclude_topsellers":true}),
        ]),
    ] {
        assert!(Program::load(&serde_json::to_vec(&v).unwrap()).is_err())
    }
}
#[test]
fn overlapping_fees_must_be_acknowledged() {
    let mut v = plan(vec![fee(), fee()]);
    let p = load(v.clone());
    let c = cart();
    let r = p.run(&c).unwrap();
    assert_eq!(r.errors, vec!["fee_overlap"]);
    assert_eq!(r.review["low"].len(), 2);
    v["policy"] = json!("stack");
    assert!(load(v).run(&c).unwrap().errors.is_empty());
}
#[test]
fn threshold_and_topseller_scope() {
    let mut v = plan(vec![
        json!({"op":"discount","bps":500,"exclude_topsellers":true,"label":"Save"}),
    ]);
    v["rules"][0]["when"] = json!([["gross", "ge", 10000]]);
    let p = load(v);
    let mut c = cart();
    assert!(p.run(&c).unwrap().proposals.is_empty());
    c.items[1].gross += 1;
    let r = serde_json::to_value(p.run(&c).unwrap()).unwrap();
    assert_eq!(r["proposals"][0]["items"], json!(["b"]));
    assert_eq!(r, serde_json::to_value(p.run(&c).unwrap()).unwrap());
}
#[test]
fn wasmtime_and_limit() {
    let mut e = json!({"op":"wasm_fee","wat":include_str!("../wit/fee.wat"),"cap":100,"label":"Fee","tax":"none","purpose":"service"});
    let p = load(plan(vec![e.clone()]));
    let c = cart();
    assert_eq!(
        serde_json::to_value(p.run(&c).unwrap()).unwrap()["proposals"][0]["net"],
        84
    );
    e["cap"] = json!(83);
    assert!(load(plan(vec![e.clone()])).run(&c).is_err());
    e["wat"] = json!(include_str!("../wit/fee.wat").replace(
        "local.get 1 i64.const 100 i64.div_u",
        "(loop br 0) unreachable"
    ));
    assert!(Program::load(&serde_json::to_vec(&plan(vec![e])).unwrap()).is_err());
}
#[test]
fn delivery_calendar() {
    let e = json!({"op":"date","key":"date","required":true,"lead":2,"weekdays_only":true});
    assert!(
        Program::load(&serde_json::to_vec(&plan(vec![e.clone(), e.clone()])).unwrap()).is_err()
    );
    let p = load(plan(vec![e]));
    for (date, ok) in [
        ("2026-12-14", true),
        ("2026-12-12", false),
        ("2026-12-11", false),
        ("2026-02-29", false),
        ("", false),
    ] {
        let mut c = cart();
        c.checkout = Some(
            serde_json::from_value(json!({"today":"2026-12-10","fields":{"date":date}})).unwrap(),
        );
        let r = p.run(&c).unwrap();
        assert_eq!(r.errors.is_empty(), ok);
        assert_eq!(r.order_fields.contains_key("date"), ok);
    }
}
