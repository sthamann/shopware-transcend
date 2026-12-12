# One Rust application across extension packages

[Try the protected Lab](https://transcend-lab.vercel.app/?demo=all) or run this example
locally. One request calls a storefront handler from a Shopware app, a WooCommerce
fee hook, a Magento order observer and a Shopware order listener with an injected
export service. The service reads a repository and asks for an HTTP response.
Both responses come from the [recorded transaction](examples/ucir/transaction.json).
No real order, customer record or network request is created.

## Run locally

Install the [compiler dependencies](CONVERT.md) including the PHP and JS parsers.
Run from the repository root with a new output directory.

```sh
out=zx-out/checkout
python3 -m zx convert examples/SwagExamplePlugin.roundtrip.zip \
  examples/SwagCompleteApp.roundtrip.zip tests/fixtures/magento/Acme_GiftRule \
  examples/ucir/guarded-fee -o "$out"
python3 -m zx verify-release "$out"
pin=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["application"]["pin"])' "$out/release.json")
python3 -m zx dispatch "$out" examples/ucir/transaction.json --sha256 "$pin"
```

The example trusts the release it just built. For downloaded builds, verify
`release.json` against an independently trusted release SHA256 using
`verify-release PATH --sha256 DIGEST` before using its application pin.

A successful run has five trace entries, 19 host or service calls and three
proposals. The net handling fee is 250 cents, the order gains a requested delivery
date and the export service records a sync timestamp. The UI class flag is true.
Set the date in the quote before `today` and remove `answers` to test an earlier
abort. Replace the second answer's `result` with
`"error":{"type":"RuntimeException","message":"offline"}` to test a later abort.
Any supplied answers must match the executed path exactly.

## Execution contract

* `extension.ucir` retains the source and assets of each package. The compiler
  emits an immutable `application.json` for the whole release and a separate
  `catalog.json` listing public exports, scopes, routes, service sites and gaps.
  Identifiers such as `P14` are local to a package and build.
* Pass `--tenant NAME` at conversion. The request must specify the same tenant.
  It may select package IDs with `active`. The caller authenticates the tenant,
  protects snapshots and supplies only authorized data. Selection in the Lab
  simulates isolation and provides no authorization for a shop.
* Each step either names an `event` and a JSON `payload`, or names `owner`,
  `entry` and named `args`. A direct method can set `pipe` to the parameter that
  should receive the previous step's result. An event yields an envelope with
  `output` and per-listener `results`. Filters pass their output to the next
  listener. Other listeners keep the event payload unchanged.
* `config` maps owner IDs to setting values. `state` maps owner IDs to per-scope
  receivers. The VM projects supported field defaults, literal constructor
  assignments and service references. More complex initialization may require
  an explicit constructor step or input state. Dates and time come from the request.
* `committed` returns the new state, values, trace and proposed effects. The
  caller decides what to persist. No database or external transaction is implied.
  `import` requests a missing field or service result. Append the precise `call`
  and a `result` or `error` to `answers`, then resubmit the original request.
  `raised` reports a guest exception. `rejected` signals an invalid request or
  unsupported execution. Only a commitment releases state and proposed effects.
* The Rust worker accepts up to 64 steps, 128 nested or top-level invocations,
  six simultaneous invocation frames and 256 service or host calls.
  The application image is limited to 64 MiB, the transaction to 512 KiB.
  Web requests have additional limits.

## Bind a missing service to another extension

Provide a JSON list to `zx convert ... --routes routes.json`. Use the owner IDs
and fully qualified method names from the initial catalogue. The following
example is exercised in [the application tests](tests/test_ucir_application.py).
A PHP package calls `merchant_rate($subtotal)`. A separate JavaScript package
exports `rate(amount)`. Rust invokes that export in the same transaction.

```json
[
  {"owner":"RateCaller","event":"price","name":"quote","inputs":["/subtotal"]},
  {"owner":"RateCaller","import":"function:merchant_rate","provider":"RateMath","name":"rate","inputs":["/0"]}
]
```

Event pointers select values in the payload. The empty string selects the entire
payload. Optional `priority` sorts descending and `filter: true` transforms
the payload. Import pointers select values in the argument array. For methods,
`/0` is the receiver. Review every call site because a service route applies
to **all unresolved calls of this symbol in the source package**. Built-in
snapshot operations take priority. Duplicate providers and nonpublic targets
are rejected. An inactive provider cannot be invoked. Both routes become part
of the pinned release. Dynamic platform registration still requires review.

## UI and host context

The same catalogue contains `View::V…` exports for supported template fragments.
Read their paths, parameters and omissions in the package's `interface.json`.
Supply the model through `args.context`. Render the returned nodes as inert data.
The Lab mounts an allowlist of elements, sets text nodes and drops source attributes.
Compiled Vue receivers are scoped to a file and object. State can be reused across
requests by explicitly passing the committed state to the next dispatch.

Magento Checkout bindings use a snapshot of observable values. For example,
the following context supplies the subtotal row and skips its optional subviews.

```json
{"title":"Subtotal","ko:getValue()":"€42.00","ko:elems()":[]}
```

Look at the fragment's `sample` for the exact keys and nested scopes. A plain name
is a field. Other expressions and list sources use a `ko:` prefix. A `with` scope
is a list of zero or one record. `i18n:` keys supply translated strings. The VM
does not invoke observable functions. Provide fresh values after a change.
Nested template slots and HTML become text. Click handlers, network requests
and Knockout's reactive lifecycle are outside this projection.

Pass external constants and JavaScript globals in the owning package's config,
for example `{"config":{"MyExtension":{"@bindings":{"js:global:currency":"EUR"}}}}`.
PHP type checks can consult an explicit list of types on a snapshot object in
`@classes`. These declarations represent trusted host inputs. A missing dependency
continues to require a host reply. For a pure computation, the
[service learning workflow](OPENAI.md#specialize-an-import) can generate a separate
candidate application from recorded calls.

## Shopware

`ZxApplication.zip` contains a generated Shopware plugin. Test it in an isolated
installation with the native Rust library and PHP FFI enabled for the adapter.
Use only one target per handler. Combining it with the original extension, a
virtualized variant or ZxPortable can duplicate behavior. Nothing is installed
by conversion. The default event grant set is empty.

```sh
export ZX_UCIR_LIB="$PWD/runtime/target/release/libtranscend.so"
export ZX_UCIR_APPLICATION="$pin"
export ZX_UCIR_GRANTS='{"guarded-fee":{"events":["cart.fees"],"maxFeeCents":250},"Acme_GiftRule":{"events":["checkout.order.before"],"dateFields":["acme_delivery_date"]},"SwagExamplePlugin":{"events":["checkout.order.placed"]}}'
```

Use `libtranscend.dylib` on macOS. Set the environment on the actual PHP worker.
The generated processor handles the cart and order conversion events only.
It supports EUR gross profiles with two decimals, capped net fees and allowed
date fields. Other hooks require a trusted caller of
`Zx\Application\Dispatcher::event`. Grant the topic to each listener and any
provider it needs. Supply read-only resolvers or recorded answers. Replaying a
write to an external system would be unsafe. Real writes require a separate
trusted commit process with authorization, idempotency and recovery.

## Verification and performance

```sh
python3 -m unittest discover -s tests -p test_ucir_application.py
cargo test --manifest-path runtime/Cargo.toml --locked
php -d ffi.enable=1 tools/ucir_transaction_bench.php "$ZX_UCIR_LIB" \
  "$out/application.json" "$pin" examples/ucir/transaction.json
```

One local macOS arm64 run with PHP 8.5.6 measured 2,000 identical warm calls
after 100 warmups. Median was 57.21 µs, p95 was 62.33 µs and p99 was 78.25 µs.
This includes PHP JSON encoding, the FFI call, Rust execution and PHP decoding.
It excludes network, database, Shopware boot and rendering. The benchmark checks
every result against the first and fails on an incomplete transaction.

See [the five distribution audit](tests/ucir/PACKAGES.md) for what runs today.
The runtime does not recreate arbitrary browser frameworks, database schemas,
private backends or payment providers. Preserved files, detected declarations,
translated procedures and tested behavior are separate measurements.
