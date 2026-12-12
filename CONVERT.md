# Whole extension conversion

Start with the complete package. Transcend discovers extension roots, builds an independent
module for each one and emits alternative Shopware targets. The previous portable pricing
compiler runs as a separate projection when it finds eligible decisions. An extension with no
pricing logic is a normal input.

## Build a release

Use Python 3.9+, PHP 8.2+ with zlib, Composer, xmllint and Rust with the locked dependencies.
Build in a private directory on macOS or Linux. Use clean distribution sources.

```sh
composer install --working-dir=zx/analyzer --no-dev
cargo build --manifest-path runtime/Cargo.toml --release --locked
python3 -m zx convert tests/fixtures/SwagCompleteApp tests/fixtures/ZxExtensions \
  tests/fixtures/magento tests/fixtures/woocommerce --preview -o zx-out/whole
python3 -m zx verify-release zx-out/whole
```

Open `zx-out/whole/index.html`. The output is private and can include full source code, database
definitions, endpoint names, customer-specific business logic and credentials from the input.
Never serve the build directory publicly. No original PHP is executed during analysis.

Pass one or more directories, ZIP archives, single PHP plugins or UCIR capsules. Collections of
extension folders and separate ZIPs are discovered recursively. Supply one extension per ZIP.
Discovery stops at the first package root. The adapter registry recognizes Shopware plugins,
Shopware apps, Magento 2 modules and WooCommerce extensions. Other frameworks get a source
capsule, a structural index and applicable procedures, with an explicit unresolved status.
Registration patterns, dynamic loading, vendor layouts and dependencies may need additional adapters.
Use separate releases for different versions of the same extension. The output path must be new.

`release.json` contains SHA256 digests of the files. Use `verify-release PATH --sha256 DIGEST`
with a trusted digest to check for changes to both the index and its contents. Set `ZX_UCIR_KEY`
before both commands to authenticate the underlying capsules. Verification checks the file set,
source hashes, module load in Rust, the linked plan, native round trips, ZIP safety and PHP syntax.
It also reports the Shopware schema results recorded at build time. It does not install extensions,
run migrations, call external APIs or establish semantic equivalence.

Conversion returns 2 on failed units, unresolved frameworks, PHP parse errors, schema errors or
failed hosted projections. Inspect the report even after a nonzero exit. Other units are retained.
`--strict` additionally returns 1 for review gaps or unvisited model inputs. A clean report
alone cannot certify compatibility. Use the same compiler, platform schemas and flags to rebuild
from `extensions/*/extension.ucir`. The batch linker sorts owners for stable release order.
Use the separate UCIR linker for explicitly ordered decisions.

## Choose a target per extension

| Artifact | Execution path |
| --- | --- |
| `extension.ucir` | Portable, authenticated when signed. Includes original bytes and structural projections. |
| `module.json` and `syntax/` | File graph, XML trees, UI references, PHP declarations and procedure code. Local analysis inputs only. |
| `shopware.zip` | Original Shopware app or plugin, or a Shopware plugin with WooCommerce or Magento compatibility services. |
| `virtualized.zip` | Optional variant with automatically generated PHP entry points to the Rust interpreter. |
| `hosted/app.zip` and `hosted/host.zip` | Optional Shopware app and separate PHP worker generated with `--host-base`. |
| `logic.json`, `report.json` | Handler dependencies, side effects, target diagnostics, unknown behavior and coverage. |
| `rust/` | Separate [decision plan and adapter](UCIR.md) for eligible hooks across the release. |

Choose a single execution path for a handler. Installing alternatives together can execute a
handler twice. The compatibility services implement subsets of their original platforms.
Shopware apps retain their remote service URLs. Transcend cannot recover a missing remote backend.
Source assets, templates, migrations, administration and storefront code stay available in the
capsule. The target still depends on the corresponding UI tools, services and data model.
A Vue component or a WordPress admin page does not automatically become portable UI.

To generate hosted alternatives, add `--host-base https://extensions.example.org`. The compiler
appends the extension ID to this base. Route each resulting URL to the corresponding worker,
review app permissions and any entries in `hosted/placement.json`, and see the generated worker
README. The release includes the ZxBus plugin for synchronous hooks. Use a disposable staging
shop. Third party code in a plugin or worker has the rights of its PHP process.

## General procedure interface

The compiler reads declarations without requiring a registered commerce hook or a known
extension name. The module maps opaque file and procedure IDs to their original symbols and spans.
The PHP syntax trees retain host-specific syntax. A separate JSON instruction set models values,
locals, lists, records, expressions, branches, loops, returns and imports. Nodes that cannot be
lowered retain a reason and the original source. External SDK calls never run in the interpreter.

| Mode | Meaning |
| --- | --- |
| `local` | The translated body contains no imports. Actual values and operation bounds still matter. |
| `linked` | The body contains imports. Rust can request a binding from an external host. |
| `host` | The original implementation is required. There is no runnable procedure body. |

Run `runtime/target/release/transcend invoke PATH/module.json` and provide one JSON object per
line with an `entry` ID and an `args` map using the declared parameter names. Supply explicit
default arguments and a `this` record for methods that read instance state. The endpoint only
accepts public procedures. A return has status `returned`. An unsupported method reports
`requires_host`. An unresolved import has status `import` and a `call` containing sequence,
symbol and arguments. Replay with an ordered `answers` array of objects containing the exact
`call` and its `result`. The host must authorize its own services. Never map import names
to arbitrary callables. Replay is deterministic for the supplied answers. Additional or mismatched
answers are rejected. The interpreter limits operations, serialized value bytes and imports.

The PHP variant uses the `transcend_invoke` FFI entry point. Set `ZX_UCIR_LIB` to the absolute
path of the trusted release library and `ZX_UCIR_MODULES` to the comma-separated reviewed
`virtualized.pin` values from release reports. Leave it empty to keep PHP behavior. Only
selected public procedures without external calls receive wrappers. They can still delegate to
PHP for incompatible values or unsupported runtime operations. The FFI bridge handles a JSON
value subset. Object identity, numeric coercion, exception behavior, property access and array
semantics can differ. The generated bridge is experimental. Run differential tests before
enabling any module. Calls crossing FFI can cost more than native PHP for small functions.

## Optional model pass

Use `--preview` offline to review the metadata catalogue, then use a new directory with
`--openai --ask-key` to infer cross-file features. The model sees filtered file names, categories,
symbol names, XML element names, arguments and imports. Such metadata can itself be confidential.
The compiler validates evidence IDs and stores the result in `features.json` as advisory material.
Add `--translate` to run the [separate decision translation pass](OPENAI.md) on newly imported
eligible PHP methods. That option also sends masked method bodies. Review them independently with
`ucir ai-preview`. A shared budget of 12 HTTP attempts applies to the whole conversion by default.
Use `--ai-calls` to set the budget. The model cannot install code or grant permissions.
All deployment targets work without OpenAI.

## Verification

```sh
python3 -m unittest discover -s tests -p 'test_ucir*.py'
cargo test --manifest-path runtime/Cargo.toml --locked
python3 tools/ucir_parity.py
```

The test corpus includes both valid and intentionally unsupported inputs. In particular,
SwagExampleApp contains an unknown future manifest section. Its schema check must fail.
