# Transcend · portable extensions

This experimental path runs selected commerce decisions from several extensions in one Rust plan.
The original PHP host remains available. A source capsule retains each regular file under the
chosen package root, including admin code, templates, translations, assets and migrations.
**File retention and runtime coverage are independent.** Every imported platform package
is marked partial. No PHP source runs during analysis. No command here installs anything by default.

**[Optional OpenAI compiler](OPENAI.md)** · Inspect masked methods, test proposals in Rust,
and compare static and assisted conversion on WooCommerce, Magento 2 and Shopware fixtures.

## Try it

Run from the repository root on macOS or Linux with Python 3.9+, PHP 8.2+, Composer and a recent
Rust toolchain supporting Wasmtime 49. The first release build compiles Wasmtime. Use a fresh output directory.

```sh
composer install --working-dir=zx/analyzer --no-dev
cargo build --manifest-path runtime/Cargo.toml --release --locked
mkdir -p zx-out/demo
for d in tests/fixtures/woocommerce/wc-smart-fees tests/fixtures/magento/Acme_MinimumOrder \
         tests/fixtures/magento/Acme_GiftRule tests/fixtures/ZxCartRule
do
    python3 -m zx ucir pack "$d" -o "zx-out/demo/${d##*/}.ucir"
done
python3 -m zx ucir inspect zx-out/demo/ZxCartRule.ucir
python3 -m zx ucir link zx-out/demo/*.ucir --tenant demo -o zx-out/review
runtime/target/release/transcend run zx-out/review/plan.json < examples/ucir/cart.json
```

Open `zx-out/review/studio.html` locally. At €55 the net subtotal is €46.22 and only the
Magento fee fires. At €30 both fees apply. The default `review` policy reports the conflicting
rule IDs and blocks the decision. Set `--policy stack` explicitly to allow both proposals.
The purpose shared by the two imported fees is a conservative classification, not a business
judgment. The WooCommerce order hook reads all fees, including the other extension's.
It stays in the source package. Change an amount or date constraint and export edits.
The browser projection covers simple conditions on a single product at 19% tax.
The Rust result and the final Shopware calculation are authoritative.

```sh
python3 -m zx ucir link zx-out/demo/*.ucir --tenant demo --edits edits.json -o zx-out/revised
python3 -m zx ucir restore zx-out/demo/ZxCartRule.ucir -o zx-out/source.zip
python3 -m zx ucir host zx-out/demo/wc-smart-fees.ucir --url https://host.example -o zx-out/legacy
```

Use `pack --settings options.json` for static source settings such as
`{"wcsf_threshold":60,"wcsf_fee":3.95}`. Use `link --edits` for per-decision edits, e.g.
`{"Acme_GiftRule.date.1":{"required":true,"lead":2,"weekdays_only":true}}`.
Rebuild and review after any code, profile or setting change. Do not mix the PHP host and the
portable version of the same handler. The host command projects the original extension, with its
original settings, independently of any portable overrides. Its existing platform limitations apply.

## Package and runtime contract

* `transcend.package/1` is a deterministic ZIP with canonical UTF-8 manifest, content addressed
  blobs, source descriptor, surface list, rule evidence and diagnostics. The Shopware graph,
  LeanUI, Lean document and Veyndo projection are separate artifacts for imported packages.
  Original file contents and paths round trip. Directory metadata, permissions, outer ZIP
  wrapper and .git are excluded. Use a clean distribution directory free of credentials. Never
  serve a capsule, report or Studio file publicly. The packer refuses symlinks, duplicate ZIP
  members and traversal paths. Limit per package is 128 MiB uncompressed.
* Set `ZX_UCIR_KEY` to at least 32 bytes of private random material for HMAC SHA256 on the
  manifest and its artifact hashes. Keep it outside the package. With a key, unsigned or altered
  input fails verification. Signed input requires its key. Unsigned local experiments provide
  no publisher authentication. HMAC is shared trust, not a public distributor signature.
* `transcend.source/1` is the authoring format. See [Delivery](examples/ucir/Delivery/ucir.json)
  and [Service](examples/ucir/Service/ucir.json). Pack these folders directly. For a compiled
  component replace the inline wat with a component field containing a package relative
  .wasm path. Implement the [pricing world](runtime/wit/commerce.wit) in a language with a
  Component Model toolchain. Each invocation gets fresh state, no host imports, 100000 fuel,
  8 MiB per memory, up to two memories and an explicit fee cap. Compilation is a trusted,
  offline admission step. The worker also compiles accepted components on load. Do not pass
  arbitrary uploaded components to the production process.
* `transcend.plan/1` fixes tenant, currency, collision policy, rule IDs and rule order.
  Rust validates a maximum of 512 rules and 1024 unique cart rows. One pass sums gross, net,
  count and max_quantity. Each predicate compares one aggregate with an unsigned integer using
  lt, le, gt, ge or eq. All predicates must hold. Effects are fee, discount in basis points,
  reject, date or wasm_fee. Each reads the same snapshot. No rule may read another proposal.
  Order dependent hooks must stay in the host. A proposal returns its owner and stable ID.
  Amounts are EUR cents of a whole row. The profile assumes gross pricing, two decimal places,
  a shared base currency, populated markAsTopseller and product amounts before adjustments.
  No exchange rates, split deliveries or general tax emulation.
* The PHP parser extracts literal registrations, calls and normalized method bodies. The
  lowerer matches a limited set of statement shapes and configuration reads. Review all
  candidates and unserved hooks in report.json. Unrecognized methods, dynamic dispatch,
  custom validators, arbitrary UI, payment workflows, SQL and migrations are not converted
  to executable Rust. No automated proof of arbitrary program equivalence is claimed.
* `Plan.lean` checks uniqueness of decision IDs, single checkout field writers and bounds
  on discount rates for the specific emitted constants. It excludes PHP behavior and runtime
  equivalence. Generated source projection documents can still have open obligations.

## Shopware 6.7 lab

The linker produces ZxPortable.zip, one optional plugin outside the core and independent
of ZxBus. It owns one cart processor at priority 4500. Check that the placement is correct
for every selected source hook. It gathers the current goods once, issues one local request per
pass, validates the response, and asks Shopware to calculate tax and prices. Missing runtime,
scope mismatch, rejected actions and ambiguous fees block checkout. Order conversion rechecks
the final decision and compares line IDs, quantities, prices and tax. This profile currently
applies shop wide. Use a dedicated test shop, one plan per shop.

1. Review the report and compile on the target OS and architecture. Pin the exact SHA256
   printed by link as ZX_UCIR_PLAN in the PHP process environment. Set the environment also
   for CLI workers. Configure **one** transport.
2. For a separate local process run the following under the PHP service user in a private
   directory. Configure ZX_UCIR_SOCKET as the absolute socket path in PHP. Four workers share
   one immutable plan. Use a fresh path for each version, and retire stopped sockets yourself.
   The service will not unlink an existing endpoint.
3. Alternatively, when PHP FFI is available set ZX_UCIR_LIB to the absolute path of the trusted
   release libtranscend.so or libtranscend.dylib. This runs the interpreter in process. Keep
   untrusted PHP out of this environment. Native transport takes precedence when both are set.
4. Install the generated plugin through the Shopware administration in the lab. Refresh the
   theme and cache. Check the date input at checkout and the stored order custom field in
   administration. The date uses UTC calendar days. Weekends are checked server side when
   configured. The order-mail.twig fragment requires placement in the chosen mail template.
   The Store API accepts a top level ucir object with the declared date keys on the order request.
   The generated agent validates a snapshot only, and never creates an order.
5. Roll back by restoring the previous plugin archive, digest and matching runtime together.
   Existing order fields remain stored. Do not keep overlapping legacy installations active.

```sh
mkdir -m 700 /tmp/ucir-demo
runtime/target/release/transcend serve zx-out/review/plan.json /tmp/ucir-demo/plan.sock
# In another terminal, with SW_ACCESS_KEY for a disposable test channel
python3 tools/ucir_shop.py https://lab.example PRODUCT_UUID --expect Acme_MinimumOrder.fee.1
```

The example expects a €55 product at 19%. The probe creates a temporary cart, checks the
expected portable lines and repeated totals, and reports whole request latency. No order is placed.
For an AI client, use `python3 -m zx.ucir.agent zx-out/review examples/ucir/cart.json` as
a local MCP stdio server. It serves validate_checkout with fields taken from checkout.tool.json.

## Verification

```sh
cargo test --manifest-path runtime/Cargo.toml --locked
python3 -m unittest discover -s tests -p test_ucir.py -v
python3 tools/ucir_parity.py
python3 tools/ucir_bench.py
lean zx-out/review/Plan.lean
unzip -q zx-out/review/ZxPortable.zip -d zx-out/review
export ZX_UCIR_PLAN=$(runtime/target/release/transcend check zx-out/review/plan.json)
export ZX_UCIR_LIB="$PWD/runtime/target/release/libtranscend.dylib"  # .so on Linux
php -d ffi.enable=true tests/ucir/shopware_core.php /path/to/shopware/vendor/autoload.php zx-out/review/ZxPortable
```

The parity harness compares 136 single product cases against both existing PHP ports and the
original Shopware processor with test doubles. It checks fee owners, amounts, tax modes,
discount rates and product selection. The separate Shopware Core check uses real cart, pricing,
tax and order event classes with a minimal sales channel context. It does not boot the storefront,
write database rows or submit real payments. The benchmark includes the warm PHP client, FFI,
serialization, Rust evaluation and proposal checks for one product with one matching rule.
It excludes shop boot, cart construction, SQL, HTTP, PHP FFI initialization and price execution.
