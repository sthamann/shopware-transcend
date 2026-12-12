use anyhow::{ensure, Result};
use base64::Engine as _;
use wasmtime::{
    component::{Component, Linker},
    Config, Engine, Store, StoreLimits, StoreLimitsBuilder,
};
wasmtime::component::bindgen!({path:"wit/commerce.wit", world:"pricing"});

pub struct Guest {
    engine: Engine,
    code: Component,
}
impl Guest {
    pub fn new(source: &str) -> Result<Self> {
        let bytes = if let Some(binary) = source.strip_prefix("base64:") {
            base64::engine::general_purpose::STANDARD.decode(binary)?
        } else {
            source.as_bytes().to_vec()
        };
        ensure!(bytes.len() <= 1024 * 1024, "component too large");
        let engine = Engine::new(Config::new().consume_fuel(true).wasm_component_model(true))?;
        let guest = Self {
            code: Component::new(&engine, &bytes)?,
            engine,
        };
        guest.fee(0, 0)?; // check linkage and the WIT export before serving
        Ok(guest)
    }
    pub fn fee(&self, gross: u64, net: u64) -> Result<u64> {
        let limits = StoreLimitsBuilder::new()
            .memory_size(8 << 20)
            .memories(2)
            .instances(8)
            .table_elements(1024)
            .build();
        let mut store = Store::new(&self.engine, limits);
        store.limiter(|s| s);
        store.set_fuel(100_000)?;
        let linker = Linker::<StoreLimits>::new(&self.engine);
        let bindings = Pricing::instantiate(&mut store, &self.code, &linker)?;
        Ok(bindings.call_fee(&mut store, gross, net)?)
    }
}
