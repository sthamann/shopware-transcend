# Transcend portable applications · v1

See the [strategic plan](../../STRATEGY.md) for the next architecture and [kernel guide](KERNEL.md) for the separate v2 draft. This page covers the existing v1 pipeline.

An application can outlive its original host if its public operations, dependencies, state and observable effects can be moved independently. A merchant or developer should be able to change where a capability runs while keeping the same integration for people and agents.

This is a working format proposal. The unit of portability is an operation with a declared contract. One application may contain several hundred operations with different degrees of portability. A successful build establishes no claim of complete behavioral equivalence.

[Offline browser example](Transcend.html) · [Manifest schema](app.schema.json) · [State schema](state.schema.json) · [Reference implementations](../../tools/profile-host.mjs) · [Tests](../../tests/test_apps.py)

## Architecture

```mermaid
flowchart TD
    A["Existing extensions"] --> C["Compiler and source graph"]
    B["Authored operations"] --> C
    C --> P["Portable application"]
    P --> H["Host binding"]
    O["Operator grants and context"] --> H
    H --> L["Local evaluation"]
    H --> R["Original service"]
    H --> X["Unavailable"]
    R --> T["Reviewed observations"]
    T --> V["Blind tests and replay"]
    V --> N["New candidate package"]
    N --> H
    L --> D["Decision and proposed effects"]
    R --> D
    D --> S["Shop transaction"]
    D --> J["Approved local transaction"]
    J --> Q["Outbox and receipts"]
```

The same logical action can be implemented by the original service today, a recorded answer for a bounded fixture, or a compiled local provider after verification. A change of implementation produces a new binding. Hosts select one implementation explicitly. A failed operation cannot silently switch implementations. The application cannot give itself access to services or a user account.

**The architectural test** is whether an operation retains its observable behavior when the platform, implementation or caller changes. The example uses original PHP, Rust, a separate JavaScript interpreter, a browser and an MCP client. The independent JS interpreter deliberately implements a small scalar subset. The shopping cart and order path runs in Shopware and Rust.

## Run the whole demonstration

Use a fresh destination and the prerequisites in [CONVERT.md](../../CONVERT.md), Python 3.11+, a current Node.js, unzip, and PHP CLI with FFI. The example uses the two included Shopware archives, WooCommerce handling fees, a Magento delivery date and a document workflow written in PHP and TypeScript. It needs no credentials. It writes only to the demonstration directory and temporary files.

```sh
composer install --working-dir=zx/analyzer --no-dev
npm ci --prefix zx/analyzer --ignore-scripts
cargo build --manifest-path runtime/Cargo.toml --release --locked
python3 tools/transcend_demo.py zx-out/portable --serve
```

Open the loopback address printed by the command. The first file, **workspace.tapp**, delegates storage cost to the reviewed example in [original.php](../../examples/apps/original.php). The second file, **local.tapp**, includes a learned integer function. The built-in training harness knows the outer function adds one unit and records the dependency's output accordingly. The compiler never receives an endpoint or credential. Four public observations select an affine expression and two held out observations check it. Replaying all six transactions compares values, state and effects. Four additional page counts compare PHP, Rust and JS. This only tests the supplied inputs.

**Transcend.html** runs the document projection offline using the JS evaluator. **evidence.json** contains the match results. **first.sqlite** is frozen after a local change and **second.sqlite** continues its state. This is a demonstration of transfer between two installations with the same image. Transfer into a different state schema requires a separately reviewed migration.

## Format contract

A .tapp is a deterministic ZIP with UTF-8 JSON. This draft uses SHA256 over exact bytes. The operator obtains the package digest through a trusted delivery channel. A hash alone does not establish a publisher's identity. The reference reader rejects traversal, duplicate members and symlinks. Its uncompressed budget is 128 MiB.

| Member | Interpretation |
| --- | --- |
| app.json | Version, origin release digest, file digests, public operation contract and source inclusion flag |
| profile.json | Package inventory, event order, source evidence, UI inventory, missing host fields, dependencies, blocked declarations and the checkout contract |
| application.json | Linked UCIR program, procedures, providers and event bindings |
| catalog.json | Original exports and routes with the image digest and optional specialization entry |
| ui/*.json | Inert interface descriptions. A host renders the supported parts |
| ZxApplication.zip | Shopware target adapter. Other hosts can ignore this member |
| evidence.json | Optional local learning report. Training records stay outside the package |
| sources/*.ucir | Optional private source capsules for restoration, including assets and source metadata |

Public actions specify names, input types, output type, compatible events and whether they own state. The independent [operator policy](../../examples/apps/documents.json) chooses the event or trusted executable, host inputs, context, grants, permissible effects and delivery mechanism. Checkout has its own generated profile with date fields, cart shape, currency and tax assumptions. An unbound action or discovered declaration grants zero authority.

The current packages are tenant scoped. They carry executable logic and can contain sensitive literals, paths, UI metadata and dependencies even without source. Keep builds private and review redistribution rights. Use [the source capsule format](../../UCIR.md) for private restoration. Deploy only the operator reviewed slice. Never load arbitrary extension code into a trusted service.

## Host compatibility

| Capability | Reference support |
| --- | --- |
| Preservation | Original files and assets with --include-source. External infrastructure, databases and accounts need separate adapters |
| Execution | Rust UCIR for translated operations. Independent JS for a single pure scalar listener, direct field inputs and same-owner scalar providers |
| Original host | Operator managed read service over stdin and stdout. Server side writes use the separate delivery interface. The example does not provision third party services |
| Context | Host fields, per-owner configuration, current date, explicit event grants and exact recorded import answers. Unknown calls stop execution |
| UI and agents | Typed forms, CLI, stdio MCP. Original UI descriptions travel with the app. Complex vendor admin screens and interactive browser code need their host |
| Persistence | SQLite per installation, versioned object scope, optimistic recheck, checkpoint and restore, outbox, provider reconciliation and local compensation |
| Shopware | Gross EUR carts, item totals in cents, fee proposals and date fields. Shopware owns tax, the final order and persistence |

The operator can provide a service for applications outside the recognized commerce frameworks. Use a typed action with an empty events array in the contract and an absolute provider path in policy. Unresolved frameworks remain marked unresolved. Use [Documents](../../examples/apps/Documents) and [routes.json](../../examples/apps/routes.json) for authored local operations. The framework adapters cannot infer the semantics of arbitrary native code, external systems or private APIs from a source archive.

## CLI and control boundaries

Run from the repository root after the demonstration. The recorded installation pin comes from the operator controlled demo. For an external app, compare its trusted digest before binding.

```sh
d=zx-out/portable
app="$d/local.tapp"
pin=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["pin"])' "$d/installation.json")
profile() {
  op="$1"
  shift
  python3 -m zx app "$op" "$app" --sha256 "$pin" --policy "$d/operator.json" "$@"
}
profile inspect
profile check examples/apps/document-cases.json
profile check examples/apps/checkout-cases.json
profile preview preview_checkout --cart examples/apps/cart.json
profile propose toggle_follow --journal "$d/second.sqlite" > "$d/proposal.json"
```

Review the proposal and its digest outside the agent. A digest is a commitment to reviewed bytes. Authority comes from the operator's access to the private journal and CLI. Keep them out of the model's writable environment. An application digest or returned plan alone confers no write permission through MCP.

```sh
profile apply "$d/proposal.json" --journal "$d/second.sqlite" --approve "$REVIEWED_DIGEST"
profile mcp --cart examples/apps/cart.json --journal "$d/second.sqlite"
```

The stdio server exposes the approved tool names. Supplying a journal lets the agent prepare a stateful proposal without committing. A checkout preview can only be committed through the shop. The server does not accept a replacement cart, a subject, a grant, a raw transaction or a delivery destination from the caller.

For another build, use the SHA256 printed by convert. Inspect the graph before granting actions. The operator must supply the contract for non-checkout tools.

```sh
python3 -m zx app pack RELEASE --sha256 "$RELEASE_PIN" --contract contract.json -o my.tapp
python3 -m zx app graph my.tapp --sha256 "$APP_PIN"
python3 -m zx app bind my.tapp --sha256 "$APP_PIN" --policy operator.json
```

Bind returns the installation pin used by all further commands. The pin measures the policy, app, operator executables, declared file dependencies, host module files, UI, Rust binary and relevant checkout components. Bind again after code changes. Interpreters, external services and operating system isolation remain the operator's responsibility. The provider interface runs trusted code and requires separate isolation.

**Provider protocol.** A read executable receives one JSON object with operation read, action, tenant, subject and input. It returns an object containing only value. An effect dispatcher receives operation deliver or lookup, key, action, tenant, subject, scope, effects and value. The provider must deduplicate by key and return the same key with status delivered and a reference. A lookup can also return absent when the provider knows the operation did not happen.

**Lifecycle.** Use install with a new private journal. Commands enable, disable and upgrade require --previous with the current installation pin. Upgrades with nonempty state or unfinished deliveries stop. A proposal expires after five minutes or at a UTC date change. Apply checks the digest, installation epoch, object revision and replay under a transaction. The outbox records uncertain before invoking a provider. Deliver, status and reconcile take an operation ID. A lost acknowledgement requires lookup before another delivery. External exactly-once behavior depends on the provider. Compensate only restores the latest local revision. The payment or fulfillment system must handle any external reversal.

**State transfer.** Checkpoint freezes the source installation and exports committed state with its digest. Restore accepts the exported file and --approve on a fresh matching installation. Receipts stay in the original journal. Keep the source disabled after cutover and protect snapshots as private data. The implementation does not coordinate distributed leases.

## Reproduce the checks

```sh
python3 -m unittest discover -s tests -v
cargo test --manifest-path runtime/Cargo.toml --release --locked
# Optional in an environment with the Python MCP SDK
python3 tests/apps/mcp_client.py zx-out/portable
```

The [Store API integration](../../tests/apps/shopware.php) creates products, synthetic guests and orders. Run it only on an isolated fresh Shopware 6.7.17.0 installation with a localhost database named ucir, null mailer, loopback storefront at http://127.0.0.1:19838 and no other integrations. Install and activate ZxApplication from the four commerce packages and [shop policy](../../examples/apps/policy.json). Export the application and execution digests from the bind result as ZX_UCIR_APPLICATION and ZX_UCIR_EXECUTION. Set ZX_UCIR_LIB to the absolute Rust library path and ZX_UCIR_GRANTS to the compact sorted JSON grants. Run from the project root with ZX_DISPOSABLE_SHOP=1 and PHP FFI enabled.

The local Store API run persisted 38.68 EUR with and without a delivery date on 30 EUR net, 53.55 EUR at 45 EUR net, and rejected the past date with a client error and no order. The same four checks passed after deactivation, uninstall with data retention, and reinstall. No real payment was attempted.

The [five upstream revisions](../../tests/ucir/PACKAGES.md) yielded 4,272 byte-identical restored files, 133 event topics and 14 blocked agent declarations in a single private package. Full native release verification rejects Stripe's phpstan-stubs/wp-cli.php because its namespace declaration follows executable declarations. Portable packaging validates the linked image and generated adapter while keeping the original distribution inert. Full native verification remains strict. No live Stripe, PayPal or Magento service was validated.

## Standardization path

Publish the contract, test vectors and two evaluators together. Report results per host and operation with the exact source digest, runtime, input domain, effects and evidence. A public compatibility registry should distinguish preservation, declared operations, execution, replay against the original and a production integration. The current draft covers the first parts with executable examples. Independent maintainers, publisher identity, a registry, migration protocols and long running production validation remain open.
