# ZX: Shopware extensions as one Lean document

ZX reads a Shopware app or plugin into a typed capability graph, writes that graph as a Lean 4
document, and builds a Shopware package from the document again.

```
app or plugin  ──decompile──▶  capability graph  ──▶  Lean document (.lean / .leanui.json)
                                     ▲                         │  edit: Studio, editor, agent
Shopware package  ◀──compile──  capability graph  ◀──apply─────┘
```

```bash
python3 -m zx recompile path/to/Extension.zip -o zx-out --backend https://my-backend.example
```

Python 3.9 or newer, standard library only. Shopware itself needs no changes: apps and plugins are
compile targets of the same document.

## The idea

A plugin can run any PHP, so no tool can turn every extension into editable configuration.
ZX guarantees three things instead:

1. **Total.** Every package decompiles. A file the decompiler cannot read lowers that file's
   fidelity; it never stops the run.
2. **Lossless.** Compiling an unmodified graph returns the source package byte for byte.
3. **Checked.** A lifted file is regenerated from the model during decompilation and compared with
   the original. If the two differ, the file falls back to carried bytes and a finding is recorded.

On top of that, the Lean document states what a finished migration to an app has to satisfy, as
theorems. Migration becomes a list of open proof obligations that a person or an agent closes one
by one.

## The Lean document

`zx recompile` and `zx lean` write the same content in two spellings:

| File | What it is |
|---|---|
| `<name>.leanui.json` | A [LeanUI](https://github.com/wieslawsoltes/LeanUI) SpecGraph (`{title, nodes, edges}`). It opens in LeanUI Studio. |
| `<name>.lean` | The Lean 4 module those nodes stand for. No imports. |

Every capability is one definition:

```lean
/-- app.webhook, remote -/
def app_webhook_checkout_order_placed : ZxCap :=
  { key := 12,
    ref := "app.webhook:checkout-order-placed",
    kind := "app.webhook",
    tier := ZxTier.tRemote,
    verdict := ZxVerdict.vAuto,
    props := [
      ("name", "checkout-order-placed"),
      ("url", "https://backend.example/webhook/checkout-order-placed"),
      ("event", "checkout.order.placed")
    ],
    events := [1],
    needs := [],
    grants := [] }
```

`zxSource` lists the capabilities of the extension as it was read. `zxTarget` lists the capabilities
of the app it is projected to. For an app, both are the same list. `events`, `needs` and `grants`
are numbers into the tables `zxEventNames` and `zxPrivilegeNames`; the theorems compute on them.

### Proof obligations

| Theorem | Says |
|---|---|
| `target_is_cloud_safe` | Nothing in the target runs native or unknown code inside the shop. |
| `no_event_is_lost` | Every event a source capability subscribes to is a webhook of the target or an internal event, unless the capability is deferred (manual, blocked, dropped). |
| `data_access_is_granted` | Every privilege a capability needs is granted by the target's `<permissions>`. |
| `everything_is_understood` | No source capability is opaque. |
| `migration_is_complete` | No source capability is left manual or blocked. |
| `keys_identify_capabilities` | No two capabilities of a list share a key. |
| `hooked_is_what_the_target_declares`, `granted_is_what_the_target_declares` | The two summary tables match the target capabilities. |
| `round_trip_is_lossless` | The document compiles back to the package it was read from (digests recorded by the recompiler). |

A statement that holds is proved with `decide`: Lean evaluates it. A statement that does not hold
yet is closed with `sorry` and marked `OPEN`. It becomes provable only by changing the document.

Setting a verdict to "done" without doing the work does not help. If a subscriber is marked
`vAuto` while the target has no webhook for its events, `no_event_is_lost` is false, and Lean
says so:

```
Tactic `decide` proved that the proposition
  zxAll (zxKeepsEvents (zxHooked ++ zxInternalEvents)) zxSource = true
is false
```

What Lean checks is the structure of the migration: placement, events, privileges, identity. It does
not check that a PHP method and the code that replaces it behave the same.

### Editing and building

```bash
python3 -m zx apply zx-out/MyPlugin.zx zx-out/MyPlugin.lean -o zx-out
```

`apply` takes the bundle and an edited document (`.lean` or `.leanui.json`), compares the document
with what the bundle exports today, and applies each difference:

| Edit in the document | Effect |
|---|---|
| Change `props` of a capability whose file is generated from the model | The file is regenerated (`manifest.xml`, `entities.xml`, `flow.xml`, `cms.xml`, `config.xml`, `services.xml`, `composer.json`). |
| Change `tier` | The capability is placed on that tier. |
| Change `verdict` of a source capability | The migration decision is stored in the bundle. |
| Remove a definition or its list entry | The capability and its files leave the package. |
| Add a definition of a declarative kind (`app.webhook`, `app.custom-entity`, ...) and list it | The entry is written into the matching file. |
| Add an `app.script` with the props `file` and `source` | The script file is created. |

Props of capabilities derived from PHP are read-only; a changed value is reported, not applied.
Edits to `zxTarget` of a plugin are stored in the plugin's bundle (`meta.appPatch`), so the next
projection keeps them. The plugin package itself stays byte-identical.

`apply` writes the updated bundle, the package, for plugins the projected app, and the re-exported
document with the obligations evaluated again. The loop for an agent is: edit the `.lean` file, run
`zx apply`, read which obligations are still open.

### LeanUI Studio

![The plugin fixture in LeanUI Studio](docs/leanui-studio.jpg)

The SpecGraph uses LeanUI's own node kinds: `lean_type`, `lean_def`, `lean_theorem`, `group`, and
`domain_entity` for a read-only view of the entities. The Studio's emitter turns these nodes into the
same Lean text as `<name>.lean`.

## How much of a file is understood

| Mode | Meaning | Examples |
|---|---|---|
| `lifted` | Regenerated from node configuration. Editing a node changes the output. | `manifest.xml`, `entities.xml`, `flow.xml`, `cms.xml`, `config.xml`, `services.xml`, `composer.json` |
| `described` | Bytes are carried. Behaviour is extracted into configuration and effects. | PHP classes, Twig templates, app scripts, snippets, JS bundles |
| `carried` | Bytes are carried as they are. | Images, vendor code, tests, unknown files |

## Where a capability runs

| Tier | Runs | Cloud-safe |
|---|---|---|
| `declarative` | as data inside Shopware | yes |
| `sandbox` | as Twig or browser code inside Shopware's sandbox | yes |
| `remote` | in an app backend, called by Shopware | yes |
| `native` | as PHP or administration code inside the shop process | no |
| `inert` | nowhere: tests, tooling, documentation | n/a |
| `opaque` | unknown; treated as native | no |

## Effects

Each node lists what it does, for example `dal:read:product`, `event:subscribe:checkout.order.placed`,
`service:decorate:<id>`, `twig:block:<template>#<block>`, `route:define:/bundle/{id}`, `net:out:<host>`,
`sql:raw`. Derived from effects:

- **Permissions.** The cloud projection writes `<permissions>` from the data access found in the code.
- **Findings.** `eval`, process execution, raw SQL and dynamic service lookup are reported.
- **Conflicts.** `zx conflicts a b` lists claims two extensions both make (same route, entity,
  decorated service, template block, administration component).
- **Surface.** `zx surface` lists every platform class, service, event, entity and template the
  extension depends on.

## What the decompiler reads

**Apps.** All manifest sections, custom entities, Flow Builder triggers and actions, CMS blocks,
configuration cards, app scripts with their hook and data access, storefront templates with the
blocks they override, snippets, theme configuration, storefront bundles. Unknown manifest sections
are kept as fragments.

**Plugins.** `composer.json`, the service container in XML, PHP (`services.php`) and YAML, and PHP
classes by role: plugin class with lifecycle methods, subscribers and `#[AsEventListener]` handlers
with event names and priorities, controllers with routes, entity definitions with fields and flags,
entity extensions, migrations with the tables they touch, scheduled tasks, decorators, cart
processors, payment handlers, flow actions, rules, Twig extensions, CMS resolvers, commands, message
handlers. Administration bundles are scanned for modules, component overrides and CMS elements.

PHP is read by a structural scanner (`zx/phpscan.py`), not executed. An event name built at runtime
is reported as unresolved, never guessed.

## Cloud projection

A plugin graph is placed on the cloud-safe tiers and written as an app package. Every source node
receives a verdict:

| Verdict | Meaning |
|---|---|
| `auto` | Moved completely. |
| `partial` | Moved; the report names what to check. |
| `remote` | Declared in the app. The logic has to run in an app backend. |
| `manual` | An app mechanism exists; the port has to be written. |
| `blocked` | Apps have no mechanism for this. |
| `dropped` | Not part of the runtime. |

Generated without further input: manifest metadata, permissions, webhooks for entity and business
events, lifecycle webhooks, custom entities from entity definitions, administration module
declarations, and the carried configuration, templates, snippets, storefront bundle and assets.
`<name>.backend-contract.json` lists each endpoint the backend must offer and the original PHP
handler behind it. The projection does not translate PHP into another language.

## Commands

| Command | Does |
|---|---|
| `zx recompile <package> [-o dir] [--backend url]` | Decompile, prove the round trip, project, write bundle, Lean document, packages, contract and report. |
| `zx lean <package\|file.zx> [-o dir]` | Write `<name>.leanui.json` and `<name>.lean`. |
| `zx apply <file.zx> <document> [-o dir]` | Apply an edited document; write bundle, packages and the re-exported document. |
| `zx decompile <package> [-o file.zx]` | Package to bundle. |
| `zx compile <file.zx> -o out.zip [--target origin\|cloud]` | Bundle to package. |
| `zx verify <package>` | Round-trip proof only. Exit code 1 if anything differs. |
| `zx inspect <package\|file.zx> [--effects] [--json]` | Show capabilities. |
| `zx surface <package\|file.zx>` | Platform symbols the extension depends on. |
| `zx conflicts <a> <b>` | Claims both extensions make. Exit code 1 on a hard conflict. |

A package is a directory or a ZIP. A `.zx` bundle is a ZIP holding `app.zx.json` and the original
bytes under `blobs/<sha256>`. Output archives are deterministic. `examples/` holds the output for the
two fixtures.

## Layout

| File | Role |
|---|---|
| `zx/ir.py` | Graph, nodes, digests |
| `zx/decompile.py`, `zx/phpscan.py`, `zx/liftxml.py`, `zx/xmlcodec.py`, `zx/schemas.py` | Package to graph |
| `zx/compile.py`, `zx/verify.py` | Graph to package, round-trip proof |
| `zx/cloud.py` | Projection of a plugin to an app |
| `zx/lean.py` | Graph to SpecGraph and Lean; parser for both spellings |
| `zx/apply.py`, `zx/patch.py` | Edited document to graph |
| `zx/validate.py`, `zx/report.py`, `zx/cli.py` | Findings, reports, command line |

A new declarative capability is one schema entry in `zx/schemas.py`:

```python
"webhooks": {"webhook": Entry("app.webhook", "remote", Spec(attrs=["name", "url", "event"]))}
```

## Verification

```bash
python3 -m unittest discover -s tests
```

43 tests. They cover byte-identical round trips, editing, adding and deleting nodes, PHP role and
value extraction, the service container readers, the cloud projection, the Lean document in both
spellings, and every edit `apply` supports. Property tests send 400 random manifests, 1,200 random
documents across the other six schemas, and 1,600 random PHP files through the pipeline, and 500
random strings through the Lean string codec.

**Published plugins.** Seven open-source plugins were cloned and run through the pipeline, read-only:
FroshPlatformMailArchive, FroshPlatformShareBasket, FroshPlatformTemplateMail, FroshTools,
SwagLanguagePack, SwagMigrationAssistant, SwagPayPal. 5,540 files, 2,280 capabilities. All seven
round-trip byte for byte, export to a Lean document that reads back identically in both spellings,
and come back unchanged from `apply` with an unedited document. Each takes about a second or less.

**Lean kernel.** The generated Lean was checked with Lean 4.37.0-rc2 on live.lean-lang.org:

| Document | Result |
|---|---|
| App fixture | Accepted. Three `sorry` warnings, one per open obligation. |
| Plugin fixture | Accepted. Two `sorry` warnings, one per open obligation. |
| Plugin fixture with a subscriber marked `vAuto` and the proof forced to `decide` | Rejected at `no_event_is_lost`, as intended. |
| Synthetic plugin with 1,225 capabilities | Accepted. Needs the raised recursion limit that every proof now carries. |

**LeanUI Studio.** The plugin fixture's SpecGraph was loaded into the public Studio. It reported
3 Lean types, 63 definitions, 9 theorems and 2 domain entities as verified, with the two open
obligations as warnings.

## Not done

- **Lean documents of published plugins** were generated and read back, but not sent through a Lean
  kernel. Only the fixtures and the synthetic plugin were.
- **Lean is not part of the test suite.** The tests check the Python evaluation of each theorem. The
  kernel runs above were done by hand.
- **LeanUI's pinned Lean version (4.14)** was not tested separately; the kernel check used 4.37.
- **Behaviour.** No theorem says that ported code does what the PHP did.
- **Published apps.** The corpus holds plugins only.
- **Shopware XSD validation.** Generated manifests are well-formed and re-lift cleanly; they have not
  been validated against Shopware's schema files.
- **Installation.** No package has been installed in a shop. Runtime parity is untested.
- **Other systems.** Reading extensions of other shop systems needs a decompiler front end per
  system. The graph, the Lean document and the Shopware back end would stay as they are.
- **Empty directories and file modes** are not recorded.
- **The Studio's domain view** (`domain_entity` nodes) is written on export and not read back.
