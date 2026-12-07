# ZX: Shopware extensions as one Lean document

ZX reads a Shopware app or plugin into a typed capability graph, writes that graph as a Lean 4
document with a visual Shopware view, and builds packages from the document again: the Shopware
extension, a Shopware cloud app, and a [Veyndo](https://github.com/veyndo/veyndo) app.

```
app or plugin  ──decompile──▶  capability graph  ──▶  Lean document (.lean / .leanui.json)
                                     ▲                         │  edit: Studio, editor, agent
Shopware package   ◀──compile──      │       ◀──apply──────────┘
Shopware cloud app ◀──project──  capability graph  ──check──▶  Shopware's schemas and install rules
app backend        ◀──generate──
Veyndo app         ◀──convert──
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
| `<name>.leanui.json` | A [LeanUI](https://github.com/wieslawsoltes/LeanUI) SpecGraph (`{title, nodes, edges}`). It opens in LeanUI Studio and also holds the Shopware view: forms, tables, entities, services. |
| `<name>.lean` | The Lean 4 module the Lean nodes stand for. No imports. |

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
| Change the prop `source` of an app script or Twig template | The file gets the new text and is read again, so its hook, services and data access follow. |
| Change the Shopware view in the Studio (next section) | The configuration behind the view node changes. |

Props of capabilities derived from PHP are read-only; a changed value is reported, not applied.
Edits to `zxTarget` of a plugin are stored in the plugin's bundle (`meta.appPatch`), so the next
projection keeps them. The plugin package itself stays byte-identical.

`apply` writes the updated bundle, the package, for plugins the projected app, and the re-exported
document with the obligations evaluated again. The loop for an agent is: edit the `.lean` file, run
`zx apply`, read which obligations are still open.

### The Shopware view in LeanUI Studio

![The app fixture in LeanUI Studio: layers, design canvas and live preview](docs/leanui-shopware-view.jpg)

Besides the Lean nodes, the SpecGraph holds a Shopware view built from LeanUI's own view, view-model
and domain nodes. The Studio renders it in the preview, lists it in the layer tree and edits it on the
design canvas. The view shows the target: the app itself, or the app a plugin is projected to.

| Shopware element | In the Studio | Editable there |
|---|---|---|
| Configuration card (`config.xml`) | Card with one input, toggle, select or textarea per field, and a state per default value | Title, labels, placeholders, default values, select options; adding and removing fields |
| Custom field set | Card with one control per field | Title, labels, options; adding and removing fields |
| Custom entity | Domain entity, plus a card with a table bound to a collection | Adding, renaming, retyping and removing fields, `required`, references |
| Action button | Button | Label |
| Admin module, main module | Card with the module URL | Label, URL |
| Flow action | Card with one control per parameter | Label, URL, parameter labels; adding and removing parameters |
| Rule condition | Card with one control per constraint | Name, constraint labels; adding and removing constraints |
| Payment method, shipping method, tax provider | Card | Name, description |
| CMS block | Card with one badge per slot | Label |
| Cookie, cookie group | Toggles | Snippet names |
| Storefront template, webhook, flow trigger, app script | Badges | No. Templates and scripts are edited through their `source` prop. |
| App name and description | Heading and paragraph | Both |
| PHP services of a plugin | Service classes with their dependencies, handlers and routes; contracts for decorated core services | No. Derived from code. |
| Entity definitions of a plugin | Domain entities | No. Derived from code. |

A view node is bound to one place in a capability's configuration, for example
`config.card:erp` → `input-field.0.label.default`. The binding is not stored in the node, because the
Studio may drop fields it does not know. `zx apply` computes it again from the bundle and finds the
node by its id. A control that is new under a bound card becomes a new field; a control that is gone
removes its field. For a plugin these edits are work on the target and are stored in the bundle like
every other target edit.

LeanUI's field types are `String`, `Int`, `Nat` and `Bool`. A Shopware field keeps its own type
(`float`, `text`, `date`, `many-to-many`, ...) unless its type is changed in the Studio.

![The plugin fixture as a graph](docs/leanui-studio.jpg)

## Veyndo target

```bash
python3 -m zx veyndo path/to/Extension.zip -o zx-out
```

writes `<name>.veyndo/manifest.json`, a Veyndo app package, and `<name>.veyndo-plan.json`, one step
per capability with a verdict and a reason. `zx recompile` and `zx apply` write both as well, so an
edit in the Studio reaches the Veyndo package too.

A Veyndo app is a reviewed manifest: owned entities, managed list and save actions, native views on
admin and storefront surfaces, settings, event subscriptions, and an operator-run service for
everything that is code. A package holds no PHP, Twig or JavaScript. For a plugin the converter
starts from the projected app, so the same split applies as for a cloud app.

| Shopware | Veyndo | Verdict |
|---|---|---|
| Custom entity; entity definition of a plugin | Entity with fields, `list` and `save` actions, a native table and form on `admin.navigation` | auto, or partial when a field has no counterpart |
| Custom field set on product, customer, order | Entity that extends the core object, edited on the object's admin tab | auto |
| Configuration card | Settings (`string`, `secret`, `boolean`, `integer`) | auto, or partial for selections |
| Permissions | Permissions (`products.read`, `orders.read`, `data.read`, ...) | auto, or partial |
| Webhook for a business event | Event subscription, delivered to the operator service | remote |
| Admin module | Iframe surface served by the operator service | remote |
| Action button | Service action, called from a native button | remote |
| Flow action, flow trigger | `emit` action that automations may call, plus the app event it raises | remote, partial |
| CMS block | `storefront.block` surface with a native text block | partial: the markup has to be rebuilt |
| Payment method, shipping method, tax provider, rule condition, app script, Twig template, storefront JavaScript | Nothing generated. The plan names the Veyndo mechanism (payment provider contract, commerce hook, native view). | manual |
| Lifecycle webhooks, registration, cookies, snippets, assets | Nothing | dropped |
| PHP of a plugin | The verdict of the cloud projection is kept: the logic runs in the service, or stays open. | remote, manual, blocked |

Events without a Veyndo counterpart (`product.deleted`, `customer.deleted`) are reported as manual.
Veyndo's limits (12 entities, 16 fields per entity, 24 actions, 16 surfaces, 16 settings, 12 events)
are kept: what does not fit is left out and reported.

`zx/veyndo.py` also contains `validate`, a mirror of the rules of Veyndo's manifest compiler
(identifiers, permissions, entities and fields, actions, surfaces, views, settings, events). It was
written from the compiler's source. It is not the compiler: see "Not done".

## What ZX knows about Shopware

ZX does not carry its own idea of the app system. `zx/shopware/versions/<version>/` holds two things
taken from a Shopware checkout of that version:

- **Shopware's XML schemas** (`xsd/`, MIT, licence included): `manifest`, `custom-fields`, `entities`,
  `admin-ui`, `flow`, `cms`, `mcp`, `config`. Where `xmllint` is installed, every package ZX reads or
  writes is validated against them.
- **A symbol table** (`symbols.json`), read from Shopware's PHP and Twig as text. For 6.7.17.0: 225
  entities, the 11 entities Shopware sends webhooks for, 37 business events with the privileges each
  one demands, 51 script hooks, 18 flow `aware` names, the configuration components apps may use,
  330 storefront templates with their 2,275 blocks and inheritance, and the names of its 522 routes.

Three versions are included: the releases `6.6.10.32` and `6.7.17.0`, and `trunk` (commit
`d4111d6908`, 2026-12-07). The newest release is the default, because that is what a shop runs.
`--shopware 6.6` on any command, or `$ZX_SHOPWARE`, selects another; `6.6` means the newest 6.6 held.
`tools/shopware_symbols.py /path/to/shopware` adds a version from a sparse checkout.

The same app gets different answers per version, as it would from the shops. `SwagCompleteApp` is
valid for 6.7.17.0 and trunk. Against 6.6.10.32, `zx lint` reports that `<tab>`, `<seo-url>`, `<crud>`,
`<documents>` and the context gateway are not in that version's schemas, that `mcp.xml` and
`custom-fields.xml` are not read at all, and that the `document-generation` script hook and the
`public-access` requirement do not exist there.

The validator applies the rules Shopware's installer applies, before Shopware does:

| Finding | Rule |
|---|---|
| `NOT_HOOKABLE` | A webhook on an entity Shopware sends no webhooks for. |
| `WEBHOOK_PERMISSION` | A webhook whose event needs a privilege the app does not hold (`<crud>` and write privileges include read). |
| `MCP_PERMISSION` | An MCP tool that requires a privilege missing from `<permissions>`. |
| `CONFIG_COMPONENT` | A `<component>` in `config.xml` that apps may not use. |
| `MISSING_TRANSLATION` | A description in a language the app has no label for. |
| `ADMIN_UI_ENTITY`, `ADMIN_UI_REFERENCE` | `admin-ui.xml` names an entity or field that `entities.xml` does not define. |
| `UNKNOWN_EVENT`, `UNKNOWN_ENTITY`, `UNKNOWN_SCRIPT_HOOK`, `UNKNOWN_REQUIREMENT`, `UNKNOWN_AWARE` | A name this Shopware version does not know (warning). |
| `UNKNOWN_TEMPLATE`, `UNKNOWN_TWIG_BLOCK` | A template extends a storefront template, or overrides a block, that this Shopware version does not have (warning). |
| `FILE_NOT_READ` | A declarative file in a format this Shopware version does not have, for example `mcp.xml` on 6.6 (warning). |

A second group of rules is in no schema and no validator of Shopware. Each one is what a running
Shopware 6.7 shop did when an app broke it (see "A real shop" below), and the finding quotes the
error that shop gives:

| Finding | What the shop does |
|---|---|
| `CUSTOM_ENTITY_CYCLE` | Custom entities that refer to each other in a circle, or to themselves. Shopware adds the reverse side of every association itself. It accepts the app as valid, installs it, and from then on every request of the shop ends in a segmentation fault (HTTP 503). |
| `CUSTOM_ENTITY_REFERENCE` | An association to a table that does not exist. The installation is refused, and the leftover blocks the installation of every other app until it is removed. A warning if the name looks like another app's entity. |
| `CUSTOM_ENTITY_LABEL`, `CUSTOM_ENTITY_CASCADE`, `CUSTOM_ENTITY_NAME` | `custom-fields-aware` without a string `label-property`; a cascading or required one-to-many into Shopware's own tables; names that are not SQL identifiers. Refused at installation. |
| `SCRIPT_PERMISSION` | A script reads an entity through `services.repository` without the privilege: 403 'Missing privilege'. An app's own custom entities need none; the shop grants all four. |
| `SCRIPT_STORE_CUSTOM_ENTITY` | A script reads a custom entity through `services.store`: 'Definition for entity ... does not exist'. |
| `SCRIPT_WITHOUT_RESPONSE` | A Store API script without `{% block response %}`. |
| `SEO_URL_VARIABLE`, `SEO_URL_WITHOUT_SCRIPT` | An entity SEO URL template gets one variable, the entity name in camel case; a SEO URL to a script hook nobody answers gives HTTP 204. |
| `THEME_JSON`, `THEME_FILE_MISSING` | `theme.json` that cannot be read, or names a file the package does not hold ('Unable to resolve file'). |
| `TEMPLATE_PHP_CONSTANT` | A template reads `constant('Class::NAME')` of a class an app does not have: HTTP 500 on every page with that template. |
| `TEMPLATE_UNKNOWN_ROUTE` | A template builds a URL for a route Shopware does not have: HTTP 500 as soon as that part is rendered. |
| `THEME_APP`, `THEME_LABELS_DEPRECATED`, `SHIPPING_WITHOUT_PRICE` | Notes: an app with `theme.json` shows its templates and styles only where the theme is assigned; labels in `theme.json` are read from snippets since 6.7; an app's shipping method stays blocked until the merchant gives it a price. |

The two template rules are errors where nothing stands between the template and the page, and
warnings inside an `{% if %}`: themes link to other extensions under a condition
(`{% if b2bSuite %}`), and that can be right. `constant(...) is defined` is Twig's own question and
no finding.

```bash
python3 -m zx lint path/to/Extension.zip
python3 -m zx lint path/to/Extension.zip --shopware 6.6
```

For a plugin, `lint` checks the app the plugin is translated to. The Lean document states the first
rule as a theorem, `webhooks_exist_in_shopware`, over a table of the events Shopware offers.

## How much of a file is understood

| Mode | Meaning | Examples |
|---|---|---|
| `lifted` | Regenerated from node configuration. Editing a node changes the output. | `manifest.xml`, `entities.xml`, `custom-fields.xml`, `admin-ui.xml`, `flow.xml`, `cms.xml`, `mcp.xml`, `config.xml`, `services.xml`, `composer.json` |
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

**Apps.** Every element and attribute of Shopware's eight app schemas has a name in the model: all
manifest sections including documents, requirements, gateways, SEO URLs and `<crud>` permissions;
custom entities and their administration pages (`admin-ui.xml`); custom field sets, inline or in
`custom-fields.xml`; Flow Builder triggers and actions; CMS blocks with their preview and styles; MCP
tools, prompts and resources (`mcp.xml`); configuration tabs and cards. Also app scripts with their
hook and data access, storefront and document templates with the blocks they override, component
assets, snippets, theme configuration, storefront bundles, `manifest.local.xml`. Sections Shopware
does not define are kept as fragments.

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

Webhooks are declared only for events Shopware offers, together with the privileges those events
demand. An entity event Shopware does not send is `blocked`, with the list of entities it does send.
A repository whose entity cannot be read from the code is reported, not guessed from a variable name.

A plugin leans on its PHP in places an app cannot follow. The projection resolves each of them, so
that the app it writes can be installed without taking the shop down, and says so in the plan:

| In the plugin | In the app |
|---|---|
| Entities that declare both sides of an association, or themselves as parent | The parent's one-to-many stays. The reverse side and the self-reference are left out: Shopware adds the reverse side itself, and declaring it crashes the shop. |
| An association to a table of another extension | Left out; Shopware would refuse the installation. |
| A one-to-many into Shopware's tables | `on-delete="set-null"`; a cascade is refused. |
| `new CustomFields()` | `custom-fields-aware` with the entity's name, label or title field as `label-property`; without a string field it is left out. |
| `constant('Plugin\\Class::NAME')` in a template | The value, read from the plugin's PHP. A constant that cannot be read makes the template `manual`. |
| `path('plugin.route', {...})` in a template | `path('frontend.script_endpoint', ({...})\|merge({'hook': ...}))`: the one route an app can add to. A script in `Resources/scripts/storefront-<hook>/` stands in for the controller. It names the route, the PHP method it was, and answers 501 until it is written. |

## App backend

```bash
python3 -m zx backend path/to/Extension.zip -o zx-out
cd zx-out/<Name>.backend && python3 selftest.py
APP_SECRET=... APP_URL=https://my-backend.example python3 server.py
```

For every URL an app declares, ZX writes one function into `handlers.py` and a server that speaks
Shopware's app protocol around them (`server.py`, Python standard library only):

- registration with proof, confirmation, and secret rotation when a shop registers again;
- HMAC-SHA256 checks on every request (`shopware-shop-signature`, as header or as the last query
  parameter of an iframe URL), and a signature on every answer to a verified request
  (`shopware-app-signature`), whatever its status and also when the body is empty: Shopware checks
  it before it looks at the status;
- an Admin API client per shop, with the credentials from the confirmation;
- endpoint types: webhooks, action buttons, administration modules, payment (pay, finalize, validate,
  capture, refund, recurring), tax, checkout, context and in-app-purchase gateways, flow actions, MCP
  tools, prompts and resources; scheduled tasks of a plugin become jobs.

Stubs answer with the response that leaves the shop as it is: `{}` for tax (the shop keeps its own
taxes), an empty list for gateways, `{"preOrderPayment": {}}` for payment validation. A payment
that is not written answers `{"message": ...}`, which Shopware turns into a failed transaction and
its payment error page; nothing is reported as paid. For a plugin, each stub names the PHP method it takes over, `PORTING.md` lists the work, and
the PHP sources lie next to it under `legacy/`. `selftest.py` plays Shopware's side against the
server. A second `zx backend` run keeps a `handlers.py` that was edited, unless `--force` is given.

An app names its vendor's backend. To try it against the generated one, give the address that
backend is reachable at; ZX then also writes the app with every backend URL moved there
(`<Name>.rehosted-app.zip`, paths unchanged, `<allowed-hosts>` extended):

```bash
python3 -m zx backend path/to/App.zip -o zx-out --backend https://my-tunnel.example
```

For a plugin the same command writes the app it is translated to, built for that backend
(`<Name>.cloud-app.zip`). A shop on the same machine cannot ask the store for the app's secret;
`--dev-secret <secret>` writes one into the manifest, as Shopware allows for development. The host
goes into `<allowed-hosts>` without its port, which is how Shopware compares it.

## Commands

| Command | Does |
|---|---|
| `zx recompile <package> [-o dir] [--backend url]` | Decompile, prove the round trip, project, check against Shopware, write bundle, Lean document, packages, backend, contract and report. |
| `zx lean <package\|file.zx> [-o dir]` | Write `<name>.leanui.json` and `<name>.lean`. |
| `zx apply <file.zx> <document> [-o dir]` | Apply an edited document; write bundle, packages and the re-exported document. |
| `zx decompile <package> [-o file.zx]` | Package to bundle. |
| `zx compile <file.zx> -o out.zip [--target origin\|cloud\|veyndo]` | Bundle to package. |
| `zx lint <package\|file.zx>` | Check the app (for a plugin: the app it becomes) against Shopware's schemas and install rules. Exit code 1 on an error. |
| `zx backend <package\|file.zx> [-o dir] [--backend url] [--dev-secret s] [--force]` | Write the app backend: server, handler stubs, self-test. With `--backend`, also the app pointed at it. |
| `zx veyndo <package\|file.zx> [-o dir]` | Write the Veyndo package and its plan. Exit code 1 on a rule violation. |
| `zx check <file.lean\|package\|file.zx>` | Let a local Lean 4 check the document. Exit code 3 when no Lean is installed. |
| `zx verify <package>` | Round-trip proof only. Exit code 1 if anything differs. |
| `zx inspect <package\|file.zx> [--effects] [--json]` | Show capabilities. |
| `zx surface <package\|file.zx>` | Platform symbols the extension depends on. |
| `zx conflicts <a> <b>` | Claims both extensions make. Exit code 1 on a hard conflict. |

Every command takes `--shopware <version>`. A package is a directory or a ZIP. A `.zx` bundle is a ZIP holding `app.zx.json` and the original
bytes under `blobs/<sha256>`. Output archives are deterministic. `examples/` holds the output for the
three fixtures:

| Fixture | What it is |
|---|---|
| `SwagCompleteApp` | Uses every declaration of the app system. Valid against all eight schemas of 6.7.17.0 and trunk; no errors or warnings, two notes. Installed and exercised in a Shopware 6.7 shop. |
| `SwagExampleApp` | Wrong on purpose in three places: a webhook without its privilege, a section Shopware does not know, a development secret. `zx lint` names each. |
| `SwagExamplePlugin` | A plugin with a subscriber, a decorator, an entity, a scheduled task, a controller, an administration module, and a template that reads a PHP constant and links to the controller. |

## Layout

| File | Role |
|---|---|
| `zx/ir.py` | Graph, nodes, digests |
| `zx/decompile.py`, `zx/phpscan.py`, `zx/liftxml.py`, `zx/xmlcodec.py`, `zx/schemas.py` | Package to graph |
| `zx/compile.py`, `zx/verify.py` | Graph to package, round-trip proof |
| `zx/cloud.py` | Projection of a plugin to an app |
| `zx/lean.py` | Graph to SpecGraph and Lean; parser for both spellings; call into a local Lean |
| `zx/studio.py` | The Shopware view: LeanUI view, view-model and domain nodes, their bindings, reading edits back |
| `zx/apply.py`, `zx/patch.py` | Edited document to graph |
| `zx/veyndo.py` | Graph to Veyndo manifest; mirror of Veyndo's manifest rules |
| `zx/backend.py` | App graph to an app backend: protocol server, handler stubs, self-test |
| `zx/shopware/` | Shopware's XML schemas and symbol table, one folder per Shopware version; schema check |
| `tools/shopware_symbols.py` | Rebuilds `zx/shopware/` from a Shopware checkout |
| `zx/validate.py`, `zx/report.py`, `zx/cli.py` | Findings, reports, command line |

A new declarative capability is one schema entry in `zx/schemas.py`:

```python
"webhooks": {"webhook": Entry("app.webhook", "remote", Spec(attrs=["name", "url", "event"]))}
```

## Verification

```bash
python3 -m unittest discover -s tests
```

122 tests, two of which run only where Lean 4 is installed and four only where `xmllint` is. They
cover byte-identical round trips, editing, adding and deleting nodes, PHP role and value extraction,
the service container readers, the cloud projection, the Lean document in both spellings, every edit
`apply` supports, the Shopware view and its way back into `config.xml`, `manifest.xml` and
`entities.xml`, and the Veyndo conversion with its rules. Property tests send 400 random manifests,
1,800 random documents across the other nine schemas, and 1,600 random PHP files through the
pipeline, and 500 random strings through the Lean string codec.

**Coverage of the app system.** One test walks Shopware's schema files, in each of the three versions,
and fails for any element or attribute that no ZX `Spec` names (about 140 elements and 44 attributes
per version; a second test removes two names and expects exactly those two to be reported). `SwagCompleteApp` uses every
capability kind ZX defines, round-trips with nothing kept outside its schema, is valid against all
eight schemas, and passes through the Studio view, the Veyndo conversion, the Lean document and the
backend generator. 27 deliberate mistakes, one per rule, are made in that app one at a time;
each has to produce exactly one finding, and the app still has to round-trip.

**Shopware's own test apps.** The 113 fixture apps in Shopware's test suite round-trip byte for
byte, with no fragment node. All 226 schema-valid XML files among Shopware's fixtures (160 manifests,
18 entity files, 13 `admin-ui`, 13 `config`, 9 `flow`, 7 `custom-fields`, 5 `cms`, 1 `mcp`) lift with
nothing left untyped. The findings ZX raises on those apps are the cases Shopware's tests set up to be
refused. These fixtures are read from a Shopware checkout and are not part of this repository.

**Published apps.** 29 apps from 29 public repositories were cloned and run through the pipeline,
read-only: carrier and payment integrations (BitBag DHL, DPD and Poczta Polska, Novalnet, Braintree),
five Shopware themes, FriendsOfShopware apps, SDK examples, two MCP apps and others. 2,585 files, 873
capabilities, 61 backend endpoints. All 29 round-trip byte for byte, with no fragment node and no
file falling back to carried bytes. 22 of the 29 are without an error for 6.7.17.0 (23 for 6.6.10.32).

What `zx lint` reports on them was checked case by case against the Shopware checkouts:

- Two schema violations, both real: a `<placeholder>` inside a `<datetime>` custom field (BitBag DHL),
  and `<capture-url>`, which 6.7 removed (the example of `app-php-sdk`; valid for 6.6).
- Four permissions on names that are not Shopware entities (`manufacturer`, `prices`,
  `order_payment_method`).
- For 6.7.17.0, 134 templates, all but one of them in the five themes, extend a parent that Shopware
  no longer has or that another extension provides (the product detail page, the address editor, Customized Products,
  quick view, B2B), and 58 override blocks that are gone. Against 6.6.10.32 it is 62 and 26.
- The rules a running shop taught find more in the same themes. 14 templates read a PHP constant of
  SwagPayPal or Customized Products outside of any condition, for example in the footer; in a shop
  without that plugin the page fails. Four templates link to `frontend.account.payment.page`, a
  route 6.7 removed. In seven templates, links to routes of B2B and other extensions stand under a
  condition and are warnings. One script reads `payment_method` without the privilege (BitBag DHL).

This corpus also found two mistakes in ZX's own table, now corrected: entity names Shopware builds
from another constant (`product_feature_set_translation`) and entities defined outside the core
bundle (`notification` in 6.6) were missing, which produced false `UNKNOWN_ENTITY` warnings. As a
cross-check, every class in the 6.7.17.0 checkout that extends an entity definition base class now
has its name in the table, except the abstract and dynamic ones.

**App backend.** The generated self-tests pass for the three fixtures (67, 40 and 24 checks). A
separate test starts the generated server and performs registration, confirmation, a webhook, an
action button, an MCP tool call, an iframe request and a re-registration with signatures it computes
itself, including the refusals: wrong signature, unconfirmed shop, another shop's id.

**Published plugins.** Seven open-source plugins were cloned and run through the pipeline, read-only:
FroshPlatformMailArchive, FroshPlatformShareBasket, FroshPlatformTemplateMail, FroshTools,
SwagLanguagePack, SwagMigrationAssistant, SwagPayPal. 5,540 files, 2,280 capabilities. All seven
round-trip byte for byte, export to a Lean document that reads back identically in both spellings,
and come back unchanged from `apply` with an unedited document. Their Shopware views hold 893 view
nodes (82 bound to configuration) and 199 service nodes. Each converts to a Veyndo manifest that
passes the rule mirror. Each step takes about a second or less.

The apps these seven plugins are translated to are valid against Shopware's schemas and break no
install rule; their backends have 30 endpoints. Getting there took three corrections the schema
check forced: `store-api-aware` on every entity field, `parent` on every administration module, and
entity field names given as PHP constants; and four more that only a shop could force (see "A real
shop"). What remains are warnings that are true: four permissions
on entities of other extensions (`subscription`, `swag_language_pack_language`), and four templates
and two blocks SwagPayPal extends that Shopware 6.7 no longer has. Against 6.6.10.32 two of those
templates exist, and `notification` is reported instead, because SwagPayPal's current code targets 6.7.

**A real shop.** Shopware 6.7.16.2 runs in a local container (`dockware/shopware`, development
mode). Three kinds of package were installed in it with `bin/console app:install`, after
`app:validate` accepted each, with the generated backends running next to it unmodified.

*The complete app.* The shop registered with the generated backend and confirmed. A script then
drove the shop and checked 18 things, all of which hold: the backend reads and writes through the
Admin API with what it was granted and is refused what it was not; both administration frames
load; the action button answers; `/brands` and the entity SEO URL `/brand/Acme` render through
script and template; the Store API script answers; a flow with the app's action runs; context and
checkout gateway are asked; an order goes through the app's tax provider and the shop keeps its own
taxes; the unwritten payment ends as a failed transaction on Shopware's payment error page; MCP
tool and resource reach the backend. MCP prompts of apps fail inside Shopware 6.7.16.2 itself. The
backend's log shows every endpoint type called by the shop. An update of the app in place
(`app:update`) went through as well.

*The app of the plugin fixture.* Valid, installed, registered; `app.installed` and
`product.written` arrive, the backend reads the custom entity, the administration frame and the
configuration form load, the stand-in script answers 501.

*The apps of the seven published plugins.* All seven install. The shop then runs with nine active
apps, 24 custom entities, 30 webhooks, 39 app templates and 14 app scripts. A walk through the
storefront as a customer answers 200 on every page: home, product, category, search, a filled
cart, guest registration, checkout, the placed order's finish page, account pages; the order
reaches the backends as webhooks. The six stand-in scripts answer 501.

That last result took four corrections, each found by the shop and none by a schema:

- The first installation crashed the shop for good. FroshPlatformShareBasket declares both sides of
  an association, as every plugin does; as custom entities that is a circle Shopware never comes
  out of. Shopware's own `app:validate` accepts it.
- A self-reference with a cascade was refused at installation. An association to a table that does
  not exist is refused too, and its leftover blocks every later installation until it is removed.
- The product page answered HTTP 500: SwagPayPal's templates read PHP constants of the plugin in 83
  places.
- The filled cart answered HTTP 500: a template linked to a route of the plugin's controller.

Each is now a rule of `zx lint` and a step of the projection (see "Cloud projection"). The shop
also corrected ZX in the other direction: it grants an app the privileges on its own custom
entities, so a rule that demanded them was wrong, and two findings on a published app with it.

The container setup is not part of this repository. Any Shopware 6.7 with `bin/console` will do:
`zx backend <package> -o out --backend http://<host>:<port> --dev-secret <secret>`, copy the app
into `custom/apps/`, start `server.py`, `app:install --activate`.

**Lean kernel.** The generated Lean was checked with Lean 4.37.0-rc2 on live.lean-lang.org:

| Document | Result |
|---|---|
| App fixture | Accepted. Three `sorry` warnings, one per open obligation. |
| Plugin fixture | Accepted. Two `sorry` warnings, one per open obligation. |
| Plugin fixture with a subscriber marked `vAuto` and the proof forced to `decide` | Rejected at `no_event_is_lost`, as intended. |
| Synthetic plugin with 1,225 capabilities | Accepted. Needs the raised recursion limit that every proof now carries. |

The two fixtures were checked again after script and template sources became props. The theorem
`webhooks_exist_in_shopware` and its tables were added later; see "Not done".

**LeanUI Studio.** Both fixtures were loaded into the public Studio, Shopware view included. Its
verifier reported no errors: for the app 2 states, 2 collections, 2 domain entities, 56 definitions
and 9 theorems; for the plugin 2 states, 1 collection, 2 domain entities, 9 services, 63 definitions
and 9 theorems. The open obligations appear as warnings. The preview and the design canvas render
the view as in the screenshot above.

**Veyndo rules.** The rule mirror accepts all 40 app manifests in Veyndo's repository
(`extensions/apps/*/manifest.json`), and rejects the 18 broken variants in the tests.

## Not done

- **Lean is not installed on the machine this was built on.** `zx check` and the two kernel tests run
  as soon as a `lean` binary is found (`$ZX_LEAN`, `PATH`, `~/.elan/bin`, `./.lean/*/bin`). Until then
  the tests check the Python evaluation of each theorem, and the kernel runs above were done by hand.
- **Lean documents of published plugins** were generated and read back, but not sent through a Lean
  kernel. Only the fixtures and the synthetic plugin were.
- **The latest additions have not been through a Lean kernel or the public Studio.** The theorem
  `webhooks_exist_in_shopware`, the tables `zxOffered` and `zxShopware`, and the view nodes for
  documents, MCP, administration pages and declarations are covered by the tests here only.
- **Edits in the Studio** were tested by changing the exported document the way the Studio does
  (fields of a node, new nodes with a parent edge, removed nodes), not by clicking in the Studio and
  saving. The Studio's loader takes a document's node ids as they are; its save path was not exercised.
- **Veyndo's own compiler was not run.** It needs a Rust toolchain. `validate` mirrors its rules from
  the source; a manifest that passes here can still be refused there. No package was installed in a
  Veyndo shop.
- **Veyndo targets without output:** payment providers, commerce hooks (prices, shipping, tax, cart
  rules), storefront markup and scheduled tasks. The plan names them; nothing is generated.
- **PHP is shown, not edited.** The service graph of a plugin is a view. Its logic moves to a backend
  or service by hand or by an agent; no theorem says that ported code does what the PHP did.
- **LeanUI's pinned Lean version (4.14)** was not tested separately; the kernel check used 4.37.
- **An installed app of a plugin does not do what the plugin did.** It installs, the shop works
  around it, and every declaration reaches the backend. The handlers and the stand-in scripts are
  stubs; the PHP behind them is not translated.
- **One shop, one version.** The installation test ran on Shopware 6.7.16.2 in development mode,
  checked with the table of 6.7.17.0, the nearest release held. No 6.6 shop and no production
  mode were tried.
- **Not exercised in the shop:** payment finalize, capture, refund and recurring; the in-app-purchase
  gateway; document templates, CMS blocks and the theme's compiled styles as a customer sees them.
  The administration was not clicked through in a browser; its frames and API were requested.
- **The remote shop that was first meant for the test did not answer** (TLS handshake fails).
  Nothing was installed anywhere but in the local container.
- **Three Shopware versions.** Other versions, and the commercial extensions whose entities,
  templates and routes apps may refer to, need their own table from `tools/shopware_symbols.py`.
- **Rules from a shop are the ones that shop showed.** Templates are checked for PHP constants and
  routes. A Twig function or filter that a plugin's PHP added, a route name in a hidden
  `redirectTo` field, or a variable a controller passed are not detected; the last is in the plan
  as a note on every carried template.
- **`xmllint` is needed for the schema check.** Without it `zx lint` says "not checked" and applies
  the rules only.
- **Other systems.** Reading extensions of other shop systems needs a decompiler front end per
  system. The graph, the Lean document and the back ends would stay as they are.
- **Empty directories and file modes** are not recorded.
