//! One immutable release, one transaction-local object store per dispatch.
//! There is no ambient network, filesystem, PHP callback or global mutable tenant state.
use super::*;
use std::collections::BTreeSet;

mod ports;
type Record = BTreeMap<String, V>;
#[derive(Deserialize)]
pub struct Application {
    schema: String,
    tenant: String,
    packages: BTreeMap<String, Package>,
    events: BTreeMap<String, Vec<Listener>>,
}
#[derive(Deserialize)]
struct Package {
    module: Module,
    scopes: BTreeMap<String, String>,
    initial: BTreeMap<String, Record>,
    defaults: BTreeMap<String, Record>,
    #[serde(default)]
    providers: BTreeMap<String, Provider>,
}
#[derive(Deserialize)]
struct Provider {
    owner: String,
    entry: String,
    inputs: Vec<String>,
}
#[derive(Deserialize)]
struct Listener {
    owner: String,
    entry: String,
    inputs: Vec<String>,
    filter: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Step {
    event: Option<String>,
    owner: Option<String>,
    entry: Option<String>,
    #[serde(default)]
    args: Record,
    #[serde(default)]
    payload: V,
    pipe: Option<String>,
}
type Objects = BTreeMap<String, BTreeMap<String, Record>>;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    tenant: String,
    steps: Vec<Step>,
    #[serde(default)]
    state: Objects,
    #[serde(default)]
    config: BTreeMap<String, Record>,
    #[serde(default)]
    answers: Vec<Answer>,
    #[serde(default)]
    active: Option<BTreeSet<String>>,
    today: Option<String>,
    now: Option<String>,
}
struct Transaction<'a> {
    app: &'a Application,
    state: Objects,
    config: BTreeMap<String, Record>,
    answers: std::vec::IntoIter<Answer>,
    active: Option<BTreeSet<String>>,
    today: Option<String>,
    now: Option<String>,
    owner: String,
    entry: String,
    stack: Vec<(String, String)>,
    trace: Vec<V>,
    effects: Vec<V>,
    need: Option<V>,
    calls: usize,
    frames: usize,
    bytes: usize,
}

impl Application {
    pub fn load(data: &[u8]) -> Result<Self> {
        ensure!(data.len() <= 64 << 20, "application limit");
        let app: Self = serde_json::from_slice(data)?;
        ensure!(
            app.schema == "transcend.application/1"
                && !app.tenant.is_empty()
                && app.packages.len() <= 512,
            "invalid application"
        );
        for package in app.packages.values() {
            ensure!(
                package.module.schema == "transcend.module/1",
                "wrong module type"
            );
        }
        Ok(app)
    }
    pub fn dispatch(&self, data: &[u8]) -> Result<V> {
        ensure!(data.len() <= 512 << 10, "frame limit");
        let r: Request = serde_json::from_slice(data)?;
        ensure!(r.tenant == self.tenant, "tenant mismatch");
        ensure!(
            (1..=64).contains(&r.steps.len()) && r.answers.len() <= 256,
            "transaction limit"
        );
        if let Some(selected) = &r.active {
            ensure!(
                selected
                    .iter()
                    .all(|owner| self.packages.contains_key(owner)),
                "unknown active package"
            );
        }
        let mut tx = Transaction {
            app: self,
            state: r.state,
            config: r.config,
            answers: r.answers.into_iter(),
            active: r.active,
            today: r.today,
            now: r.now,
            owner: String::new(),
            entry: String::new(),
            stack: vec![],
            trace: vec![],
            effects: vec![],
            need: None,
            calls: 0,
            frames: 0,
            bytes: 8 << 20,
        };
        let mut values = Vec::new();
        for step in r.steps {
            match tx.run(step, values.last()) {
                Ok(v) => {
                    tx.charge(&v)?;
                    values.push(v);
                }
                Err(_) if tx.need.is_some() => {
                    return Ok(json!({"status":"import","call":tx.need,"trace":tx.trace}))
                }
                Err(e) => {
                    ensure!(tx.answers.len() == 0, "unused answers");
                    if let Some(Jump::Raised(error)) = e.downcast_ref::<Jump>() {
                        return Ok(json!({"status":"raised","error":error,"trace":tx.trace}));
                    }
                    return Err(e);
                }
            }
        }
        ensure!(tx.answers.len() == 0, "unused answers");
        let out = json!({"status":"committed","values":values,"state":tx.state,"effects":tx.effects,"trace":tx.trace,"calls":tx.calls});
        ensure!(
            serde_json::to_vec(&out)?.len() <= 512 << 10,
            "response limit"
        );
        Ok(out)
    }
}
impl Transaction<'_> {
    fn charge(&mut self, v: &V) -> Result<()> {
        self.bytes = self
            .bytes
            .checked_sub(serde_json::to_vec(v)?.len())
            .context("transaction byte limit")?;
        Ok(())
    }
    fn enabled(&self, owner: &str) -> bool {
        self.active.as_ref().is_none_or(|s| s.contains(owner))
    }
    fn run(&mut self, step: Step, previous: Option<&V>) -> Result<V> {
        let mut args = step.args;
        if let Some(name) = step.pipe {
            let prev = previous.context("missing previous step")?;
            ensure!(!args.contains_key(&name), "duplicate piped argument");
            args.insert(name, prev.clone());
        }
        if let Some(topic) = step.event {
            ensure!(
                step.owner.is_none() && step.entry.is_none() && args.is_empty(),
                "ambiguous event"
            );
            let listeners = self.app.events.get(&topic).context("unknown event")?;
            let mut payload = step.payload;
            let mut count = 0;
            let mut values = Vec::new();
            for listener in listeners {
                if !self.enabled(&listener.owner) {
                    continue;
                }
                let p = self
                    .app
                    .packages
                    .get(&listener.owner)
                    .context("owner")?
                    .module
                    .procedures
                    .get(&listener.entry)
                    .context("native handler required")?;
                ensure!(listener.inputs.len() <= p.params.len(), "binding arity");
                let mut named = Record::new();
                for (key, path) in p.params.iter().zip(&listener.inputs) {
                    if path == "@observer" {
                        named.insert(key.clone(), json!({"event":payload}));
                        continue;
                    }
                    let value = if path.is_empty() {
                        &payload
                    } else {
                        payload.pointer(path).context("missing event field")?
                    };
                    named.insert(key.clone(), value.clone());
                }
                let result = self.invoke(&listener.owner, &listener.entry, named)?;
                if listener.filter {
                    payload = result.clone();
                }
                self.charge(&result)?;
                values.push(result);
                count += 1;
            }
            ensure!(count > 0, "no active listener");
            return Ok(json!({"event":topic,"output":payload,"results":values}));
        }
        self.invoke(
            &step.owner.context("missing owner")?,
            &step.entry.context("missing entry")?,
            args,
        )
    }
    fn invoke(&mut self, owner: &str, entry: &str, mut args: Record) -> Result<V> {
        ensure!(self.enabled(owner), "inactive package");
        ensure!(self.frames < 128 && self.stack.len() < 6, "service budget");
        self.frames += 1;
        let package = self.app.packages.get(owner).context("absent package")?;
        let p = package
            .module
            .procedures
            .get(entry)
            .context("absent entry")?;
        ensure!(p.public && p.body.is_some(), "native or private entry");
        ensure!(!args.contains_key("this"), "use scoped state");
        if let Some(defaults) = package.defaults.get(entry) {
            for (name, v) in defaults {
                args.entry(name.clone()).or_insert_with(|| v.clone());
            }
        }
        ensure!(
            args.len() == p.params.len() && p.params.iter().all(|k| args.contains_key(k)),
            "argument mismatch"
        );
        let scope = package.scopes.get(entry);
        if let Some(key) = scope {
            ensure!(
                !self.stack.iter().any(|(o, k)| o == owner && k == key),
                "recursive service"
            );
            let mut receiver = package.initial.get(key).cloned().unwrap_or_default();
            if let Some(existing) = self.state.get(owner).and_then(|s| s.get(key)) {
                receiver.extend(existing.clone());
            }
            args.insert("this".into(), json!(receiver));
        }
        self.charge(&json!(args))?;
        self.stack
            .push((owner.into(), scope.cloned().unwrap_or_default()));
        self.trace
            .push(json!({"owner":owner,"entry":entry,"depth":self.stack.len()-1}));
        let outer = std::mem::replace(&mut self.owner, owner.to_string());
        let outer_entry = std::mem::replace(&mut self.entry, entry.to_string());
        let response = package.module.execute(
            Invocation {
                entry: entry.into(),
                args,
                answers: vec![],
            },
            Some(self),
        );
        self.owner = outer;
        self.entry = outer_entry;
        self.stack.pop();
        let mut reply = response?;
        self.charge(&reply)?;
        if reply["status"] == "raised" {
            return Err(Jump::Raised(reply["error"].take()).into());
        }
        ensure!(reply["status"] == "returned", "incomplete execution");
        if let Some(key) = scope {
            if let Some(state) = reply.get_mut("state") {
                self.state
                    .entry(owner.into())
                    .or_default()
                    .insert(key.clone(), serde_json::from_value(state.take())?);
            }
        }
        Ok(reply["value"].take())
    }
    fn propose(&mut self, kind: &str, data: V) -> Result<V> {
        let proposal = json!({"owner":self.owner,"entry":self.entry,"kind":kind,"data":data});
        self.charge(&proposal)?;
        self.effects.push(proposal);
        Ok(V::Null)
    }
}
impl Host for Transaction<'_> {
    fn resolve(&mut self, symbol: &str, args: &[V]) -> Result<V> {
        ensure!(self.calls < 256, "host call limit");
        self.calls += 1;
        if let Some(entry) = symbol.strip_prefix("service:") {
            let owner = self.owner.clone();
            let p = self.app.packages[&owner]
                .module
                .procedures
                .get(entry)
                .context("service unavailable")?;
            ensure!(args.len() <= p.params.len(), "service argument mismatch");
            let named = p.params.iter().cloned().zip(args.iter().cloned()).collect();
            return self.invoke(&owner, entry, named);
        }
        if let Some(value) = self.port(symbol, args)? {
            return Ok(value);
        }
        // Bind only explicit unresolved imports. Never replace a VM instruction or a snapshot port.
        if let Some(binding) = self.app.packages[&self.owner].providers.get(symbol) {
            let provider = self
                .app
                .packages
                .get(&binding.owner)
                .context("missing provider")?;
            let method = provider
                .module
                .procedures
                .get(&binding.entry)
                .context("missing provider method")?;
            ensure!(
                method.params.len() == binding.inputs.len(),
                "provider arity"
            );
            let input = V::Array(args.to_vec());
            self.charge(&input)?;
            let mut named = Record::new();
            for (name, pointer) in method.params.iter().zip(&binding.inputs) {
                let arg = input
                    .pointer(pointer)
                    .context("missing provider argument")?;
                self.charge(arg)?;
                named.insert(name.clone(), arg.clone());
            }
            return self.invoke(&binding.owner, &binding.entry, named);
        }
        let call = json!({"seq":self.calls-1,"owner":self.owner,"entry":self.entry,"symbol":symbol,"args":args});
        self.charge(&call)?;
        match self.answers.next() {
            Some(Answer::Value {
                call: expected,
                result,
            }) => {
                ensure!(call == expected, "import mismatch");
                Ok(result)
            }
            Some(Answer::Raised {
                call: expected,
                error,
            }) => {
                ensure!(call == expected, "import mismatch");
                effects::valid_error(&error)?;
                Err(Jump::Raised(error).into())
            }
            None => {
                self.need = Some(call);
                bail!("unresolved import")
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn app() -> Application {
        let pkg = json!({"initial":{"Counter":{"n":1}},"scopes":{"change":"Counter"},"defaults":{},
        "module":{"schema":"transcend.module/1","procedures":{
            "change":{"params":["by"],"public":true,"body":[["return",["write","this",[["literal","n"]],["binary","+",["index",["local","this"],["literal","n"]],["local","by"]]]]]},
            "send":{"params":["n"],"public":true,"body":[["return",["import","method:send",[["local","n"]]]]]},
            "local":{"params":[],"public":false,"body":[["return",["literal",5]]]}
        }}});
        Application::load(&serde_json::to_vec(&json!({"schema":"transcend.application/1","tenant":"lab","packages":{"A":pkg,"B":pkg},"events":{
          "add":[{"owner":"A","entry":"change","inputs":[""],"filter":true},{"owner":"B","entry":"change","inputs":[""],"filter":true}]
        }})).unwrap()).unwrap()
    }
    #[test]
    fn explicit_import_provider_obeys_activation_and_preserves_receiver_ownership() {
        let mut application = app();
        application.packages.get_mut("A").unwrap().providers.insert(
            "method:send".into(),
            Provider {
                owner: "B".into(),
                entry: "change".into(),
                inputs: vec!["/0/value".into()],
            },
        );
        let mut request =
            json!({"tenant":"lab","steps":[{"owner":"A","entry":"send","args":{"n":{"value":3}}}]});
        let run = |r: &V| application.dispatch(&serde_json::to_vec(r).unwrap());
        let reply = run(&request).unwrap();
        assert_eq!(reply["values"], json!([4]));
        assert_eq!(reply["state"]["B"]["Counter"]["n"], 4);
        assert_eq!(reply["trace"][1]["owner"], "B");
        request["active"] = json!(["A"]);
        assert!(run(&request).is_err());
        request["active"] = json!(["A", "B"]);
        request["steps"][0]["args"]["n"] = json!({});
        assert!(run(&request).is_err());
    }
    #[test]
    fn filter_pipeline_uses_isolated_state() {
        let a = app();
        let data = json!({"tenant":"lab","steps":[{"event":"add","payload":5},{"event":"add","payload":1}]});
        let run = |d: &V| a.dispatch(&serde_json::to_vec(d).unwrap());
        let reply = run(&data).unwrap();
        assert_eq!(reply["values"][0]["results"], json!([6, 7]));
        assert_eq!(reply["values"][1]["results"], json!([7, 14]));
        assert_eq!(run(&data).unwrap(), reply);
        let mut r = data.clone();
        r["active"] = json!(["A"]);
        r["state"] = reply["state"].clone();
        assert_eq!(run(&r).unwrap()["values"][0]["output"], 12);
        r["tenant"] = json!("another");
        assert!(run(&r).is_err());
    }
    #[test]
    fn suspended_transaction_does_not_publish_partial_effects() {
        let a = app();
        let run = |d: &V| a.dispatch(&serde_json::to_vec(d).unwrap());
        let mut r = json!({"tenant":"lab","steps":[{"owner":"A","entry":"change","args":{"by":4}},{"owner":"B","entry":"send","pipe":"n"}]});
        let first = run(&r).unwrap();
        assert_eq!(first["call"]["args"], json!([5]));
        assert!(first.get("state").is_none());
        r["answers"] = json!([{"call":first["call"],"error":{"type":"Offline"}}]);
        assert_eq!(run(&r).unwrap()["status"], "raised");
        assert!(run(&r).unwrap().get("state").is_none());
        r["answers"] = json!([{"call":first["call"],"result":true}]);
        assert_eq!(run(&r).unwrap()["state"]["A"]["Counter"]["n"], 5);
        r["steps"][0]["args"]["by"] = json!(3);
        assert!(run(&r).is_err());
        assert!(run(&json!({"tenant":"lab","steps":[{"owner":"A","entry":"local"}]})).is_err());
    }
}
