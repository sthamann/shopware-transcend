(component
  (core module $m
    (func (export "fee") (param i64 i64) (result i64)
      local.get 1 i64.const 100 i64.div_u))
  (core instance $i (instantiate $m))
  (func (export "fee") (param "gross" u64) (param "net" u64) (result u64)
    (canon lift (core func $i "fee"))))
