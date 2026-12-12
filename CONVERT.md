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
npm ci --prefix zx/analyzer --ignore-scripts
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

Conversion returns 2 on failed units, unresolved frameworks, source parse errors, schema errors or
failed hosted projections. Inspect the report even after a nonzero exit. Other units are retained.
`--strict` additionally returns 1 for review gaps or unvisited model inputs. A clean report
alone cannot certify compatibility. Use the same compiler, platform schemas and flags to rebuild
from `extensions/*/extension.ucir`. The batch linker sorts owners for stable release order.
Use the separate UCIR linker for explicitly ordered decisions.

## Choose a target per extension

| Artifact | Execution path |
| --- | --- |
| `application.json`, `catalog.json`, `ZxApplication.zip` | [Joint Rust application](APPLICATION.md), event and service registry, and an opt-in Shopware adapter. |
| `extension.ucir` | Portable, authenticated when signed. Includes original bytes and structural projections. |
| `module.json` and `syntax/` | File graph, XML trees, UI references, PHP and UI declarations and procedure code. Local analysis inputs only. |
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

## Linking and replay

Each conversion also emits `linked.module.json` and `contract.json` in the extension
directory. The original `module.json` stays reproducible for existing UCIR packages.
The compiler regenerates links on import. The verifier derives them again before
checking the PHP bindings. The linked form can be passed directly to `transcend invoke`.

The contract distinguishes observed syntax sites, possible internal targets, actual
direct calls, resolved constants and remaining imports. The service type on a site is
a declaration hint. It may differ at runtime. Methods without a lowered body still
need their native implementation, even if they have no listed imports. Host symbols
are counted by spelling, so two different services can share the same method label.
The linked mode treats supported Rust intrinsics as local for compatible inputs.

The linker resolves fixed PHP calls, eligible class constants and unshadowed top
level JavaScript or TypeScript functions in the same script. A call contains the
target procedure ID, a receiver flag and positional argument expressions. The VM
uses private lexical frames, a maximum of 16 nested calls and shared evaluation,
allocation and import counters. The generated bridge embeds reachable eligible
helpers. Dynamic dispatch, unsupported signatures and side effects stay on the host.

To check scenarios exported from [the lab](lab/README.md), rebuild the original
source or capsule and check each recorded result against the current interpreter.

```sh
python3 -m zx replay path/to/extension.ucir scenario1.json scenario2.json
```

The `transcend.scenario/1` envelope contains `source`, `owner`, `entry`, `args`,
`answers` and `expected`. Changed sources, out of order or unused answers and
different results fail the check. Scenario files can contain business data.

For stateful replay use `transcend.session/1` with `source`, `owner` and 1 to 64
ordered `steps`. A step has `entry`, `args`, `answers` and the complete expected
`reply`. Replay checks exact results and the continuity of the `this` value
within each source file and class. One interpreter process handles the batch.
The input includes only the selected methods and their reachable linked helpers.
No native service is invoked. Signatures protect the original package. The
session itself is an editable local observation.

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

The linked projection can also express record writes, promoted constructor
properties, indexed iteration, bounded loops, throwing, catching and cleanup.
`contract.json` lists receiver reads in `receiverFields` including those of
directly linked helpers. Dynamic reads still need a test fixture. A response
includes `state` when the receiver was changed. A recorded service failure uses
`error` in place of `result`, for example
`{"type":"DomainException","message":"offline","parents":["Exception"]}`.
The calling code may handle the error or produce a `raised` reply.
An unresolved import suspends execution before cleanup. Replay resumes with
the recorded answers. Missing runtime state, unsupported values and exhausted
budgets can produce a rejected frame even for a translated procedure.

### PHP bindings and the control graph

Set `ZX_UCIR_LIB` to the absolute path of the trusted release library. Set
`ZX_UCIR_MODULES` to the comma separated reviewed `virtualized.pin` values
from the release reports. Leave it empty for original PHP behavior. Enable FFI
only in a trusted process. The generated bridge is experimental.

The report lists PHP binding options. A procedure can have both a flow and a service binding.

| Field in `virtualized` | Execution |
| --- | --- |
| `entries` | Public value program. The Rust interpreter can return a result for compatible JSON arguments and object fields. Otherwise the original method handles the call. |
| `calls` | Additional opt in via `ZX_UCIR_CALLS=1`. Rust selects among fixed operations generated inside the original method. |
| `hybrid` | Additional opt in via `ZX_UCIR_FLOWS=1`. Rust schedules a graph of two or more blocks. PHP executes bindings in the original method scope. |
| `native` | Procedures without a generated PHP entry point, including UI functions. They remain with their host. |

The `calls` bridge keeps actual values, services, callbacks and object identity in
a local PHP array. Rust receives slot numbers and branch outcomes. Every frame
has its own slots and an ordered transcript. The dispatcher can only execute
the compiled operations, up to 24 per call. Enabling both options tries the
service binding first. A failure before the first operation allows fallback.
After dispatch has begun, failures propagate to the caller. There is no automatic
rollback or repetition of side effects.

The separate `expressions` list names scalar programs inside hybrid methods.
Those are parts of the method and do not increase method counts. A generated
entry is a candidate for execution. Check actual use through the counters in
the generated class named by the report. The pin covers source identity, plans,
procedure bindings and the PHP helper template. Independently check the release
digest to validate the generated files.

Each `flow` has an entry and one based blocks. Address zero ends the call.
`run` advances to `next` after a host action. `branch` selects `next` or
`otherwise` after a condition. `exit` returns or throws from PHP. Byte spans in
the original file identify the fixed bindings. The Rust cursor API accepts
only an integer reply for each step. Objects, callbacks and service instances
stay in PHP. Every invocation, including recursive callbacks, has its own cursor.
The wrapper closes it in a finally block. Failure to start can select the original
body. Once a block runs there is no restart or replay of effects. An exception
can still leave partial writes. Transaction boundaries remain the host's responsibility.

Rust caches the immutable value programs by content digest and the control plans
by bytes on the calling thread. The limits are 4096 blocks per graph, 256 live
frames per thread and one million steps per invocation. A native block such as
a foreach, switch or try statement can itself run arbitrary PHP. These limits
do not sandbox it. Object identity, numeric coercion, exception behavior,
property access and array semantics can differ. Calls crossing FFI can cost
more than native PHP for small functions.

### One shared plugin and hosted workers

With at least two foreign extensions, `bundle/shopware.zip` contains one
compatibility runtime for each source platform. Each extension has a switch
and a configuration prefix in `bundle/bundle.json`. The ID order determines
these prefixes. Reconcile settings when changing membership. Use
`bundle/virtualized.zip` as the alternative build with Rust bindings when
available. Choose either this bundle or the individual bridges for those owners.
For separate hosted deployments, choose `hosted/virtualized-host.zip` instead
of `hosted/host.zip` with the same generated app. Each worker needs its own
runtime configuration. Do not install multiple projections of the same handler.

### Rebuilding hosted apps

Shopware app updates need increasing versions. The converter reads the build clock once
per hosted batch and stores the numeric suffix as `hostStamp` in `release.json`. To
reproduce that batch after the clock changes, reuse the same compiler, platform, input
capsules, URL and options. Supply the recorded suffix with `--host-stamp NUMBER`.
Omit this flag to generate a new version for a fresh deployment. Model responses may
differ across calls. Keep the reviewed inputs and use static mode for comparisons.

### UI programs

The TypeScript parser reads JS, JSX, TS, TSX, module files and inline Vue
scripts without loading project configuration, resolving imports or executing
the project. The syntax index stores UTF8 byte spans. Registration calls,
event names and functions are recorded in the same graph as PHP. Use the same
Rust `invoke` protocol for public JS procedures. The interpreter supports a
JSON subset with safe integer arithmetic, string concatenation, lists, records,
branching and local variables. External SDK calls and globals are imports.
JavaScript truthiness and short circuit operators use the JavaScript profile.
This is experimental extraction. Closures, async execution, arbitrary coercion,
reactivity and DOM operations still need a native frontend. The browser keeps
its original assets. If the optional parser is absent, sources remain in the
capsule and the report lists skipped files.

A second pass on source spans can project object and list bindings, direct
receiver writes, scalar template strings and ordered `map`, `filter`, `some`,
`every`, `forEach`, `findIndex` and `reduce` over JSON arrays. Supported callbacks
are synchronous arrow expressions or bounded blocks. Reduction requires a seed.
Component methods in the same source object can share a receiver. Vue data literals
initialize supported fields and computed reads call the corresponding procedure.
JSX elements become inert data records and custom components require imports. Unsupported
closures, missing fields, prototype methods and object coercion require a host.
Destructured parameters use `@arg0`, `@arg1` and so on by position.

`interface.json` lists settings, screens, templates, events and resources with
references to the files in the source module. `interface.module.json` contains
runnable changes to presentation state for eligible static event handlers.
It also stores declarative view programs. Each template with status `fragment`
has a corresponding entry that takes a single `context` object. The result is a
tree of text, element and list records. The projection supports static markup,
paths, conditional branches, lists, simple translations, Vue loops and conditions,
simple PHP short echoes and [Knockout snapshots](APPLICATION.md#ui-and-host-context). Base layouts, parent slots, event actions, styling
and external resources need separate adapters. See the recorded omissions per view.
A template with status `requires_host` has no generated rendering procedure.
The preview recognizes direct class additions, removals and toggles. A complete
framework component, remote payment dialog or asynchronous application still
requires its original rendering environment.

The capsule retains all syntax diagnostics. The release report distinguishes
`declarationDiagnostics` for TypeScript declarations and named PHPStan and
Psalm stub directories from other `parseErrors`. The path is only a convention.
Strict mode still requires review. Verify that an extension never loads those
files at runtime.

### Compare with a trusted original

`tools/ucir_compare.py` runs each selected plugin build in a separate PHP CLI
process per variant. It requires the release hash, checks the selected archives,
compares JSON observations and rejects inactive or unclosed bindings. Use only
trusted probes and trusted extensions in a disposable environment. The probe
runs twice. Replace external writes with test doubles. A PHP probe receives
a directory containing selected plugin roots as its first argument. It must
write a nonempty JSON array to stdout in a deterministic order.

For example, the optional integration probe uses the SwagUcp and AcpShopwarePlugin
sources and a Shopware autoloader with Symfony HttpFoundation. It calls capability
negotiation, version checks and response formatting. The repository object is
constructed without a database connection. Set `ZX_PROBE_BENCH=1` for an extra
2000 timed negotiations after warmup.

```sh
SHOPWARE_AUTOLOAD=/absolute/path/vendor/autoload.php \
  python3 tools/ucir_compare.py zx-out/release SwagUcp AcpShopwarePlugin \
    --probe tests/ucir/services_probe.php --trusted-sha256 "$RELEASE_SHA"
```

Use the same command with `tests/ucir/state_probe.php` to compare session writes,
object identity, callbacks and service failures. For a reproducible static and
Rust invocation audit of third party distributions see [the public package checks](tests/ucir/PACKAGES.md).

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

### Learning from observed behavior in any language

An extension may use a language without a static analyzer. Supply input and
output examples from a trusted harness to learn pure functions. For each
extension put a file named `<extension-id>.json` in a separate directory
outside the source. Copy `sourceDigest` from the generated `module.json`.
Each function needs distinct inputs and at least two distinct outputs in
each partition. Use synthetic, nonpersonal examples.

```json
{
  "schema": "transcend.observations/1",
  "source": "<sourceDigest>",
  "entries": {
    "available": [
      {"args":{"stock":8,"reserved":2},"expected":6,"holdout":false},
      {"args":{"stock":5,"reserved":3},"expected":2,"holdout":false},
      {"args":{"stock":3,"reserved":3},"expected":0,"holdout":true},
      {"args":{"stock":7,"reserved":2},"expected":5,"holdout":true}
    ]
  }
}
```

```sh
python3 -m zx convert ./extension --observations ./cases --preview -o zx-out/inspect
python3 -m zx convert ./extension --observations ./cases --openai --ask-key -o zx-out/assisted
```

Review `inference.json` in the preview. The observation prompt uses opaque
argument and string IDs. Numbers, booleans, structure and equality patterns
of public examples are visible. Normal metadata discovery still applies.
No withheld example is used to construct the prompt or repair suggestions.
The model can propose a bounded expression over arguments, records, lists,
arithmetic and conditions. No arbitrary code or external imports are allowed.
Rust compares the candidate with the public partition. The agent can correct
it within three rounds and the shared request budget. After public agreement
the local verifier evaluates the private partition once. A mismatch excludes
the function. `inferred.module.json` contains only functions that matched the
supplied observations. Invoke it with the original argument names and function
ID. It is an independent review artifact and never replaces an existing method.
Case agreement does not prove equivalence, recreate a remote service, authorize
side effects or add a Shopware adapter for an unresolved platform.

## Verification

```sh
python3 -m unittest discover -s tests -p 'test_ucir*.py'
cargo test --manifest-path runtime/Cargo.toml --locked
python3 tools/ucir_parity.py
```

The test corpus includes both valid and intentionally unsupported inputs. In particular,
SwagExampleApp contains an unknown future manifest section. Its schema check must fail.
