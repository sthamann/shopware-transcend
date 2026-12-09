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
PHP host           ◀──link─────  the plugin's own PHP, unchanged, outside the shop
Veyndo app         ◀──convert──
```

```bash
python3 -m zx recompile path/to/Extension.zip -o zx-out --backend https://my-backend.example
```

Python 3.9 or newer, standard library only. Shopware itself needs no changes: apps and plugins are
compile targets of the same document.

## What works today

ZX takes an existing Shopware plugin, unchanged, and runs it with a shop that executes no foreign
code: the plugin's PHP runs in a host service next to the shop, the shop gets an app, and where the
plugin works inside a request (a cart being calculated, a page being loaded, a service of the shop
being replaced), a bus carries the shop's objects to the host and the plugin's changes back, checked.
The customer, the merchant and the Store API see what they would see with the plugin installed.

### From a plugin to a running app

```bash
python3 -m zx logic path/to/Plugin -o out            # what every entry point reads, writes, calls
python3 -m zx host  path/to/Plugin -o out --url https://host.example
```

`zx host` writes three things:

| Output | Goes to | What it does |
|---|---|---|
| `<Name>.host/` | a container next to the shop (`php runtime/bin/zx serve`) | the plugin's own files, byte for byte, and a runtime that links them against the shop's APIs instead of Shopware's kernel |
| `<Name>.host-app/` | the shop, as an app (`bin/console app:install`) | manifest, permissions, webhooks, custom entities, templates, snippets, configuration, storefront files, the bridge for storefront routes, the administration module, and `Resources/zx-bus.json`: one bus hook per place where the plugin works inside a request |
| `<Name>.bus.json` | optional (`bin/console zx:bus:register`) | the same hooks, for a shop where the app is installed without them |

### What of a plugin runs, and how

| In the plugin | How it runs | Shown with |
|---|---|---|
| Cart processors and collectors | bus hook `cart.process`, at the plugin's priority | `ZxCartRule`: 9 of 9 carts equal to the plugin installed |
| Listeners on events inside the request: entities loaded, pages loaded, listing criteria, any other | bus hook `event.sync`, at the listener's priority | `ZxShowcase`: Store API and storefront equal, 8 of 8 |
| Decorators of Shopware services, also on the cart's path | bus hook `service.decorate`; the decorated service answers through the shop | `ZxShowcase` with `ZxCartRule`: prices on pages and in carts equal |
| Structs of the plugin's own classes added to pages or entities | arrive in the shop as stand-ins that keep the getters and the JSON the class writes; templates read them as they would | `ZxShowcase` product page |
| Repository reads and searches, system configuration, the cart service, state machines | linked to the Admin and Store API, as the app and with its rights; inside a bus hook answered in-process by the shop | [PHP host](#php-host) |
| Storefront controllers and routes | the context gateway, a signed request with the customer's cart and context; the plugin's controller runs in the host, the shop renders | [PHP host](#php-host) |
| Administration modules, Admin API routes of the plugin | Shopware's own administration in an iframe served by the host, with the plugin's bundle | [PHP host](#php-host) |
| Entity definitions and migrations | custom entities in the shop; names mapped in both directions | [PHP host](#php-host) |
| Raw SQL | runs as written on a MySQL of the host that mirrors the tables it names | [PHP host](#php-host) |
| Subscribers to entity written / deleted and business events | webhooks | [PHP host](#php-host) |
| Scheduled tasks, console commands | `php runtime/bin/zx tasks`, `zx run` | [PHP host](#php-host) |
| Templates, snippets, configuration, storefront JS and CSS | carried by the app; JS built with Shopware's own build | [Cloud projection](#cloud-projection) |

### What the shop can rely on

- **No foreign code in the shop's process.** The shop builds only data objects (`Struct`) from what
  a host sends; a class it does not have becomes a stand-in without behavior.
- **Every change is checked before it is applied.** Ids, versions and the context are never
  changed by an app; prices and amounts only by a hook registered for money (the logic graph sets
  that when the plugin writes money); everything else only at the places of the hook's kind. A cart
  change is first applied to copies, where the invariants of a cart must hold (no product line item
  touched, discounts take off no more than the goods are worth, taxes add up, total at or above 0).
- **Reads go through the app's rights.** A hook that reads entities or configuration is answered by
  the shop as the app: the ACL of its integration applies, inside the request.
- **A host that is down does not take the shop down.** Pages, listings and the API go on as if the
  plugin were not installed. Where the plugin decides about money, ordering pauses until its host
  answers again; carts carry a blocking error meanwhile. After a host failed to answer, its hooks
  are skipped for 5 s, so that requests do not each wait for it; then one request tries again.
- **Every call has a hard budget**: the hook's `budgetMs` per round, three times that for all rounds
  together, at most 8 MB per message.
- **Installing the app installs its hooks**; deactivating it switches them off without a container
  rebuild, removing it removes them.
- **Only what the plugin reads crosses.** Large objects outside the places a hook reads are sent as
  placeholders and filled when the plugin's code touches them; the places are learned per hook.
- **Everything is measured.** Every bus call is logged with time, rounds, reads, bytes and the
  outcome (`bin/console zx:bus:stats`).

### Proving a migration

Each step has a tool that compares the virtualized plugin with the plugin installed in the same shop:

```bash
bin/console zx:bus:selftest                       # the shop's own objects through the wire and back
python3 tools/cart_scenarios.py tests/scenarios/ZxCartRule.json --shop URL --key KEY -o bus.json --compare native.json
python3 tools/page_compare.py   tests/scenarios/ZxShowcase.json --shop URL --key KEY --host DOMAIN -o bus.json --compare native.json
zx logic path/to/Plugin --trace zx-trace.jsonl    # what the code shows against what ran (ZxTrace plugin)
```

Run once with the plugin installed to write the reference, once with the app and the host. What is
not yet covered, and the cost of a bus call, are listed under [Synchronous bus](#logic-graph-and-synchronous-bus)
and [Not done](#not-done).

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

## PHP host

A cloud shop runs no foreign code in its own process, in any language. So the question for a plugin's
PHP is not what to compile it to, but where it runs and how it reaches the shop. `zx host` answers:
it runs as it is, in a service next to the shop, and is linked against the shop instead of against
Shopware's kernel.

```bash
python3 -m zx host path/to/Plugin -o zx-out --url https://host.example [--dev-secret s] [--grant entity:op]
```

| Output | What it is |
|---|---|
| `<Name>.host/` | `plugin/`: the plugin's files, byte for byte. `runtime/`: the linker and the remote classes. `public/index.php`, `composer.json`, `Dockerfile`. |
| `<Name>.host-app/`, `.zip` | The app for the shop: what the cloud projection writes, plus the bridge to the host. |
| `<Name>.host-plan.json` | The plan, with what runs in the host. |

**Linking.** The runtime builds a Symfony container from the plugin's own service configuration and
answers everything the plugin's classes ask Shopware for. `php runtime/bin/zx link` prints the answer
per constructor argument:

| Answer | Meaning |
|---|---|
| `plugin` | A service of the plugin itself. |
| `remote` | A class of the runtime that extends Shopware's class and does its work through the shop's APIs. |
| `copy` | Shopware's own service definition, taken from its DI configuration, when it and everything below it needs no trap. |
| `trap` | A generated subclass whose every method raises `Unlinked` and names itself. The service is built; the call fails, where it is made. |

| Shopware service | Remote variant |
|---|---|
| `EntityRepository`, `<entity>.repository` | Admin API search and sync. Criteria are converted by Shopware's own converter; rows become the plugin's entity classes again. |
| `SalesChannelRepository` | Store API, as the customer of the request. |
| `EntityWriterInterface` | The same sync API. |
| `CartService` | Store API cart routes, with the customer's context token. |
| `SystemConfigService` | `/api/_action/system-config`. |
| `StateMachineRegistry` | `/api/_action/state-machine/...`; with it Shopware's `OrderTransactionStateHandler` is a `copy`. |
| `RouterInterface` | The plugin's storefront routes as script URLs, Shopware's routes from the symbol table, API routes at the host. |
| `Environment` (Twig) | Notes template and variables; the shop renders. |
| `DefinitionInstanceRegistry`, entity definitions | The plugin's definitions and Shopware's 220, compiled. |
| `Doctrine\DBAL\Connection` | With `ZX_DATABASE_URL`: the host's own MySQL, which mirrors the tables a statement names (below). Without: a trap. |
| `EventDispatcherInterface`, `MessageBusInterface`, logger, cache, clock, HTTP client, validator, translator, request stack | Local. |

A plugin's tables are custom entities in the shop, with other property names than the plugin's
definition gives (`customEntityFroshShareBasketLineItemsId` for `shareBasketId`). `SchemaLink` reads
the shop's entity schema and maps criteria, payloads and rows in both directions. Three things the
shop cannot do for a custom entity the host does itself: it applies a definition's `getDefaults()` to
new rows; it makes joins over a value that is not an id (line items to products by product number)
with a second search; and it writes a plugin's mapping table through the many-to-many Shopware made.

**The bridge.** An app has one synchronous, signed call from a storefront request to its server that
carries the customer's cart and context: the context gateway. Every storefront route of the plugin
becomes a script endpoint, and a request to it takes this way:

```
browser  POST /gateway/context {route, query, form, ticket}     ticket: 32 hex digits, made in the browser
shop     POST <host>/gateway/context                            signed; with cart and sales channel context
host     runs the plugin's controller; writes its answer into the ticket (a custom entity) by Admin API
browser  GET  /storefront/script/zx-finish?ticket=...           a script reads the ticket once and deletes it
shop     renders the view, redirects, or answers JSON
```

A script in `base.html.twig` patches `fetch` and `XMLHttpRequest` for these URLs, so Shopware's own
storefront JavaScript (`form-ajax-submit`) and a plugin's work without change. A link or a form post
to a route gets a page that waits and then takes the same way. `renderStorefront()` is answered in
the shop, with the plugin's template as the app carries it; `redirectToRoute()`, `forwardToRoute()`
and `addFlash()` arrive as a redirect and as messages. The plugin's entities travel to the template as
JSON. Shopware's entities travel as references, and the script loads them in the shop with the
associations the plugin had asked for, because Shopware's templates hand them to Twig filters that
take objects only. `_loginRequired` redirects to the login page and back.

**Permissions.** An app must be granted every entity it reads. ZX finds the association paths in the
plugin's code (`addAssociation('lineItems.product.cover.media')`), walks them through the plugin's
definitions and Shopware's (`associations` in the symbol table) and writes the read rights into the
manifest, with the mapping entities and what the runtime itself needs. What it misses, the shop's
answer names, and `--grant` adds.

**SQL.** A cloud shop gives no SQL to anyone. But a plugin's SQL does not have to run in the shop; it
has to run on the tables it names, with what is in them now. With `ZX_DATABASE_URL` the host has a
MySQL of its own, one database per shop, and `Doctrine\DBAL\Connection` is a connection to it
(`Remote/Replica.php`). Before a statement runs, the names in the place of a table are read from its
text, and each table that is an entity is brought up to date through the Admin API: every row the
first time, after that the rows created or changed since, and the whole table again when the shop
has fewer rows than the copy. Then the statement runs as the plugin wrote it.

- The plugin's migrations run once on the new database, with foreign keys unchecked, and make its
  tables as they do in a shop. A table of Shopware is made by Shopware's `SchemaBuilder` from its
  definition, every column nullable: a variant's row leaves empty what it inherits.
- The session is set up as Shopware sets it up (UTC, `utf8mb4_unicode_ci`, no `ONLY_FULL_GROUP_BY`).
- A statement that writes to a mirrored table is refused with its text: the rows are the shop's.
  A table only the plugin knows lives in the host and is read and written there.
- The tables the SQL names are found in the plugin's PHP when the app is written, and the app is
  given the right to read them (`product_translation`, for a join over product names).

**Administration.** A module of a plugin is not a program of its own. It is made of Shopware's
components, mixins and services, and calls the Admin API with the session of the administration it
runs in. So it gets an administration. The manifest declares the module with the host as its source,
the shop shows it as an iframe, and in it the host serves Shopware's own built administration (from
the Composer package `shopware/administration`) with the plugin's bundle loaded into it, started with
the feature flags and ids of the shop's own. Its API is the host (`Http/Admin.php`):

| Call of the administration in the frame | Answer |
|---|---|
| the page itself | Signed by the shop with the app's secret; the host checks it and starts a session of its own for it. The login the administration looks for in a cookie is kept in memory, so a browser that gives a frame no cookies does not matter. |
| `_info/config` | The shop's, with the bundles replaced by Shopware's and the plugin's, both from the host. |
| `_info/me`, user settings, store and update checks | A user that stands for the app; empty answers where the shop would ask for a person. |
| `_admin/snippets` | The shop's texts and the plugin's `snippet/*.json`. |
| a route of the plugin's controllers of scope `api` | The controller runs in the host. |
| `_info/entity-schema.json` | The shop's, and the plugin's entities under their own names, made from the plugin's definitions by Shopware's `EntitySchemaGenerator`. The shop knows them only as custom entities under other names. |
| search, read, save and delete of an entity of the plugin (`search/frosh-share-basket`, `_action/sync`) | The host is the Admin API for them. The criteria are read by Shopware's `RequestCriteriaBuilder`, the search runs through the repository the plugin's PHP uses, which knows the names on both sides, and the answer is written as JSON:API from the definition. |
| everything else | Passed to the shop's Admin API as the app. |

The shop's administration waits five seconds for a frame to say `sw-app-loaded` and shows an error
otherwise; the page says so before the administration in it has started. The menu, the help and the
notifications of the inner administration are hidden; the outer one has them.

**JavaScript.** Neither kind is translated; both are built with Shopware's own build.
`tools/build_plugin_js.sh <shopware-root> <plugin-dir>` runs it in a Shopware project with Node, on a
copy and with a `plugins.json` that lists only the plugin, so the plugin is installed nowhere. It
writes what the build writes for an installed plugin: the administration bundle, which the host
serves, and the storefront file, which the app carries and the shop's theme compiler takes in.
`zx host` says when a plugin has sources and no built files (`ZX_HOST_ADMIN_NOT_BUILT`,
`ZX_HOST_STOREFRONT_NOT_BUILT`). A plugin from the store has both built.

**Besides requests.** `php runtime/bin/zx tasks` runs the plugin's scheduled tasks that are due,
`zx run <shop> <command>` one of its console commands against a shop, `zx map <shop>` shows the
entity mapping, `zx api <shop> METHOD path` makes one Admin API call as the app, `zx call <shop>
METHOD path [json]` one call of an Admin API route of the plugin. Webhooks for written and deleted
entities are dispatched to the plugin's subscribers as `EntityWrittenEvent`.

## Logic graph and synchronous bus

The PHP host answers what Shopware sends an app: webhooks, action buttons, the context gateway.
A plugin also works *inside* a request: a cart processor changes the cart while Shopware calculates
it, a listener adds to a page while it is loaded, a decorator replaces a service of the shop. For
that, ZX knows what each entry point of the plugin does, and Shopware gets a bus that calls the host
at the plugin's place and takes back checked changes.

**Logic graph (L2).** `zx logic <plugin>` parses the plugin's PHP with nikic/php-parser
(`zx/analyzer/`, `composer install` there once) and writes `<Name>.logic.json`. Per entry point
(cart processor and collector, event listener, route, decorator, scheduled task, command, Twig
extension, rule, CMS resolver, flow action, payment handler) it lists what it reads (configuration
keys, entities with the fields its criteria name, SQL, cart, context), what it writes, what it
dispatches and which calls stayed unresolved. Calls into the plugin's own classes are followed. The
entity of a repository comes from the `services.xml` argument, not from the parameter name. Each
entry point is sync (in the request) or async (a webhook will do). Every sync entry point becomes a
bus hook of one of three kinds, with its priority, failure mode (closed when it writes money), time
budget and the configuration domains and entities it reads:

| Kind | Where in the shop | The plugin gets | It may change |
|---|---|---|---|
| `cart.process` | a cart processor at the plugin's priority (and its collector) | original cart, cart to calculate, context, behavior, data when it reads it | line items, errors, extensions, data |
| `event.sync` | a listener at the plugin's priority, for any event dispatched in the request | the event object | what the event carries (entities, page, criteria) |
| `service.decorate` | a generated proxy that decorates the service, `getDecorated()` included | the method's arguments; its inner service answers through the shop | the arguments, the return value |

**Wire.** `zx/buskit/ZxBus/src/Wire/` is one format for both sides; the host loads the same files.
A tree carries any object graph with all its properties, private ones of parent classes included:
the same object at two places stays one object, enums, dates, entity definitions, requests, bytes
and non-finite floats keep their type, services and handles (anything the container builds, or
with a destructor) cross as a name only. The host rebuilds the objects with the plugin's classes,
runs the plugin's own code on them and sends back what changed: operations that set or remove a
value at a path, where a value that was already there is referred to, not copied. The shop builds
only data classes (`Struct`); an object of a class only the plugin has arrives as a stand-in that
keeps its getters, array access and the JSON the plugin's class wrote, so templates and the Store
API show it as the plugin would.

**Lazy parts.** The shop does not send what the plugin does not read. `Wire/Lazy` measures the full
trees and sends a view: an object larger than 2 KB, below the top level and outside the places this
hook read before, becomes `{"g": class, "id": n}`. The host builds such a node as a lazy ghost (a
subclass of the shop's class made with Symfony's `ProxyHelper`); when the plugin's code touches it,
the host answers `need` of kind `node`, and the shop sends that object one level deep, together with
every sibling of the same pattern (ids become `*`), and remembers the pattern for the next call. A
ghost nobody touched causes no operation. The page loaded event of a product page went from 145 KB
to 51 KB per call, its host time from 69 ms to 13 ms.

**Protocol.** One call is a conversation of up to ten rounds on `POST /bus/call`, signed with the
app's secret both ways. Parts the host already holds are sent as their hash (it keeps 64 MB of
trees); a part it lacks it asks for again. When the plugin's code reads through the Admin or Store
API, the host answers `need`: the shop makes the call as the app in-process (a sub-request with the
app's integration, so its ACL applies), and the host runs the code again with the answer. A read
the hook made the same way in two calls is sent along before the host asks, for as long as the
plugin uses it. A decorator's inner service is a need too: the shop runs its own service and sends
the changes and the return value. Where the logic graph shows that the decorator's method begins
with that call, with its own arguments unchanged (`innerFirst` in the registration), the shop runs
the inner service before it asks and sends the result with the first round; the host checks that
the plugin really makes that call first and refuses the answer otherwise. The showcase's price
decorator went from two rounds to one, p50 from 15 ms to 6 ms. A call that writes is an effect, made by the shop as the app after
the changes are applied. Within a request, an input seen before is answered from memory.

**Checks.** `Guard` checks every operation before anything is applied: identities (ids, versions,
entity names) and the context are never changed; prices, price definitions and amounts only by a
hook registered for money; everything else only at the places of the hook's kind. A cart hook's
changes are first applied to copies, where `CartInvariants` must hold: no product line item added,
changed or removed; a discount or credit takes money off, never more than the goods are worth or
the percentage allows; taxes add up and use rates the goods have; the cart total stays at or above
0. A hook of an app that is not installed or not active is skipped.

**Failure.** A hook that cannot be asked, times out or is refused acts as if the plugin were not
installed: pages, listings and the Store API go on. A fail-closed hook (one that writes money) also
pauses ordering: until it succeeds again (or for 120 s), every cart carries a blocking error, so
that no order is placed on what the app would have changed. Reading never breaks because a host is
down. A host that did not answer (refused, unreachable, over the budget) is not asked for 5 s: with
both hosts stopped, 3 of 130 hook calls tried to connect, product pages took less time than with the
hosts running.

**Registration.** `zx host` puts the hooks into the app (`Resources/zx-bus.json`). When the app is
installed, updated or removed, the bus plugin clears the container cache, and the next container
build puts the hooks in place; an app registers hooks for itself only (the bundle's name is its
folder). `bin/console zx:bus:register <Name>.bus.json` registers hooks by file
(`var/zx-bus/hooks.json`); an app's own file wins. What the bus learns (degraded marks, reads and
places per hook, which parts a host holds) lives in the pool `zx_bus.cache`, by default files in
`var/zx-bus/state` that outlive a deploy; on several nodes, point it at a shared pool (Redis).

`bin/console zx:bus:stats` reads `var/log/zx-bus.jsonl` (time, rounds, reads asked and
learned, memory hits, bytes); `bin/console zx:bus:selftest` sends the shop's own cart, context,
products and product page through the wire and back and changes them in eight ways.

Measured in a Shopware 6.7 shop in development mode, hosts in their own container on the same
Docker network, each plugin compared with itself installed in the shop:

| | |
|---|---|
| `ZxCartRule`: carts equal to the plugin installed (cart hook) | 9 of 9 (`tools/cart_scenarios.py --compare`) |
| `ZxShowcase`: Store API and storefront equal (three events, one decorator) | 8 of 8 (`tools/page_compare.py --compare`): product, listing, search, ids, two product pages |
| Both apps on one shop, carts equal to both plugins installed | 9 of 9 (the showcase's price decorator is on the cart's path) |
| Time per call, cart hook | p50 about 20 to 24 ms, p95 about 50 ms; 2 rounds where the plugin searches per cart |
| Time per call, events / decorator | p50 about 18 ms / 6 ms; one round each; the decorator answers half its calls from memory |
| Product page, showcase active | about 520 to 630 ms (was 600 to 800 ms) against about 360 ms with the plugin installed; the page event 51 KB (was 145 KB) |
| Host stopped | pages and API equal to the shop without the plugin, no request waits for the host; carts carry `zx-bus-degraded-…`; back to equal when it answers |
| Wire, guard and invariants without a shop | 34 cases, `php zx/buskit/tests/bus.php <shopware>/vendor/autoload.php` |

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
| `zx host <plugin> [-o dir] --url url [--admin-url url] [--dev-secret s] [--grant entity:op]` | Write the PHP host (the plugin's code and the runtime), the app with the bridge to it and, where the PHP analyzer is installed, `<Name>.logic.json` and `<Name>.bus.json`. `--admin-url` is the address a browser reaches the host at, where that is not `--url`. Exit code 2 for an app, or for a Shopware version without a context gateway. |
| `zx logic <plugin\|file.zx> [-o dir] [--trace file] [--json]` | Write `<Name>.logic.json`: entry points, what each reads, writes and calls, the bus hooks, the open places. With `--trace`, the comparison with a runtime trace. |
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
| `zx/host.py` | Plugin to PHP host and bridged app: scripts, bridge, manifest, read rights |
| `zx/hostkit/` | The runtime of a host, in PHP: `Linker.php`, `Shopware.php`, `Trap.php`, `Remote/` (repository, cart, configuration, router, state machine, `Replica.php` for SQL), `Http/` (gateway call, template variables, `Admin.php` and `admin.html` for the administration), `Shops.php` (app protocol) |
| `zx/logic.py`, `zx/analyzer/` | Logic graph: PHP syntax facts (php-parser), entry points, reads and writes, bus hooks, trace comparison |
| `zx/hostkit/src/Http/BusCall.php`, `BusChannel.php`, `Relay.php`, `Ghosts.php`, `Worker.php` | Bus side of the host: runs a hook of any kind, answers reads from what the shop sent, the decorated service through the shop, lazy objects for parts not sent yet, persistent worker |
| `zx/buskit/ZxBus/` | Shopware plugin: `Bus`, `Wire/` (shared with the host; `Lazy` for the parts sent later), `Guard`, hooks per kind, `CartInvariants`, `DegradedValidator`, `AppLifecycle` (hooks carried by apps), `zx:bus:register`, `zx:bus:stats`, `zx:bus:selftest` |
| `tools/cart_scenarios.py`, `tools/page_compare.py` | Compare carts, Store API answers and storefront pages of a shop with an earlier capture |
| `zx/tracekit/ZxTrace/` | Shopware plugin for test shops: records what a plugin's handlers read and write |
| `tools/cart_scenarios.py` | Runs cart scenarios against the Store API and compares two runs |
| `tools/build_plugin_js.sh` | Builds a plugin's administration and storefront JavaScript with Shopware's own build |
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

**PHP host.** FroshPlatformShareBasket 2.1.3 was given to `zx host` and its app installed in the same
shop, the host running in a second container (PHP 8.2, Shopware 6.7.16.2 as a Composer dependency,
no database). No line of the plugin was changed.

| Route of the plugin | In the shop |
|---|---|
| `POST /sharebasket/save` | Shopware's `form-ajax-submit` sends the form; the plugin saves the cart and the shop renders the plugin's template with the link into the page. Clicked in a browser. |
| `GET /loadBasket/{basketId}` | A second visitor opens the link: the cart is filled through the Store API, the shop redirects to the cart and shows the plugin's message. Clicked in a browser. |
| `GET account/saved-carts` | Redirects to the login when nobody is logged in. Lists the customer's carts with product name, number, quantity and image; the products are joined by product number in the host and loaded as entities in the shop. |
| `GET account/saved-carts/delete/{id}` | Removes the cart from the customer and redirects to the list. |

Saving the same cart twice in one session returns the same link and does not count twice, as the
plugin decides from its session. With the setting `showSavedCartsInCustomerAccount` off the plugin
redirects to the account page with its message. The scheduled cleanup task and the console command
`frosh:share-basket-cleanup` ran through `bin/zx`. A gateway call took 0.3 to 0.75 s, of which the
host needed 0.25 to 0.6 s for 4 to 8 calls to the shop; the finishing script 0.1 to 0.2 s. All on one
machine, the shop in development mode.

The plugin's administration module and its SQL, in the same shop:

| Part of the plugin | In the shop |
|---|---|
| Administration module `frosh-share-basket` (Vue, 290 lines, built by `tools/build_plugin_js.sh`) | "Share basket" is in the Marketing menu of the shop's administration. Opened, it shows the plugin's page "Products in saved baskets" with its columns and its filter sidebar, in the inner administration from the host. Seen in a browser. |
| `POST /api/frosh/sharebasket/statistics` | The module calls it; the controller runs in the host. Its query (`SQL_CALC_FOUND_ROWS`, `IFNULL`, a join from the plugin's two tables over `product` to `product_translation` twice, `GROUP BY` a column that is not selected, ids as binary parameters, `SELECT FOUND_ROWS()`) runs unchanged on the host's MySQL 8.0 and answers the product, how often it was saved and the quantity, with its name. With a sales channel as filter it answers the same row, with another id none. |
| The plugin's entity in the administration's own data layer | In the inner administration, `repositoryFactory.create('frosh_share_basket')` searched with a sorting, a range filter and the association `lineItems` (2 of 7 baskets, the line items attached to theirs), changed `saveCount` with `repository.save()`, read 105 back with `get()`, set it back to 5, and counted 7 ids. Run in the browser's console; the plugin's own module does not use it. |
| The copy behind it | First call: 4 tables, 42 rows, 8 calls to the shop. Every call after: 8 calls and no rows, until something changes. After a cart was saved again in the storefront, the next call fetched the one changed row and the answer went from 10 saves and 25 pieces to 12 and 29. |
| Storefront plugin `FroshShareBasketButtons` (TypeScript) | Built into the app, compiled into the shop's theme, registered on every page. After "Save cart" it is on the fragment the shop rendered, and its copy button selects the link. Run in a browser. |

Three things the shop showed here went into the runtime. The Admin API gives 100 rows a call. The
plugin's table has two unique keys and the custom entity that stands for it in the shop has none, so
the shop held rows the plugin's own table would have refused; the copy keeps the keys as plain
indexes and says so in the log. And MySQL 8 gives a new table another collation than Shopware's
unless told, which fails the first join between a mirrored table and a migrated one.

The other six plugins were linked, not run. Without a database for the host, and with one:

| Plugin | Services | Linked | With a trap | Unlinked | With `ZX_DATABASE_URL` | Routes found |
|---|---|---|---|---|---|---|
| FroshPlatformShareBasket | 13 | 12 | 1 | 0 | 13 / 0 / 0 | 4 storefront, 1 api |
| FroshPlatformMailArchive | 36 | 33 | 1 | 2 | 34 / 0 / 2 | 5 api |
| FroshPlatformTemplateMail | 13 | 10 | 2 | 1 | 11 / 1 / 1 | |
| FroshTools | 166 | 85 | 73 | 8 | 149 / 9 / 8 | 63 api |
| SwagLanguagePack | 15 | 6 | 9 | 0 | 14 / 1 / 0 | |
| SwagMigrationAssistant | 653 | 627 | 25 | 1 | 640 / 12 / 1 | 32 api |
| SwagPayPal | 306 | 256 | 24 | 26 | 262 / 18 / 26 | 14 storefront, 36 api, 12 store-api |
| | 1 202 | 1 029 | 135 | 38 | 1 123 / 41 / 38 | |

Linked means that the object can be built with every constructor argument answered by the plugin, a
remote class or a copy. It does not say that a method works: a service linked to the host's database
still fails where its SQL writes to a table of the shop, or reads one that is no entity. Each
container is built in 0.2 to 0.4 s. What is still trapped with a database is mostly the media
services (`FileSaver`, `MediaService`), the sales channel context services and the kernel;
SwagPayPal's unlinked services need its SDK package, which was not installed. What the shop showed on the way became part of the runtime: a token of an app that was
installed again still passes as a token and is answered 403, not 401; Shopware's checkout pages
replace the block the messages are in; a media's thumbnails are in the object without having been
loaded as an association.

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

- **Lean is looked up** in `$ZX_LEAN`, `PATH`, `~/.elan/bin`, `./.lean/*/bin` and
  `~/.elan/toolchains/*/bin`; a binary that does not answer `--version` (elan's shim without a
  default toolchain) is skipped. Without one, the tests check the Python evaluation of each theorem.
- **A lazy part is a subclass.** Plugin code that compares `get_class($object)` with a class name,
  or a class that is final, readonly or has a destructor, sees the difference: such objects are
  sent whole. The first call of a hook learns its places, so it takes a round more.
- **A decorator that changes its arguments before calling its inner service** still costs a round;
  only one that begins with the call, arguments unchanged, gets the result with the first round.
- **Store API routes of a plugin** are served by the host as before, not through the bus.
- **A read that depends on the cart** (a search for the products in it) is asked each time: learning
  sends along a read only when the same read was asked twice.
- **Once the inner service ran, what it did stands**, also if the plugin fails afterwards; what the
  plugin changed before calling it has passed the guard.
- **Isolation between hosts** is one process (and container) per app and the app's own secret on
  every message; there is no per-host limit on CPU or memory in the runtime itself. On several shop
  nodes the bus state must be a shared pool; that setup was not run, only one node.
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
- **What the PHP host does not do.** Listed, with the reason for each:
  - *SQL that writes to the shop.* The host's database is a copy to read from. `UPDATE product ...`
    is refused with its text; so is any write to a table of an entity. A mapping table cannot be
    mirrored (the Admin API gives it only through the entities it connects), nor a table of
    Shopware that is no entity (`messenger_messages`, `information_schema` of the shop): SQL on
    those finds an empty table or none. A table over 100 000 rows is refused rather than copied.
    The copy is as old as the last statement that named the table, and costs two calls to the shop
    per table and statement.
  - *The administration acts as the app, not as the person.* Whoever may open the module in the
    shop works in it with the app's rights; the rights of their own role are not applied, and a
    route of the plugin that asks for a privilege is not checked against them. What the app may not
    read, the inner administration shows as an error.
  - *The plugin's own entities in its administration* are answered by the host for search, ids,
    save and delete. Not for the rest of the Admin API: no versions, no clone, no aggregated
    search route, and an association of an entity of Shopware to one of the plugin is not there.
    Shopware's JSON:API encoder could not be used: it reads every association from the entity
    object, and ShareBasket's entity class declares one without a default.
  - *Overrides of Shopware's administration.* `Component.override('sw-product-detail', ...)` takes
    effect in the inner administration, not in the shop's own, where the merchant edits products.
  - *Routes of scope `store-api`* and of a plugin's own scopes are found and not served.
  - *The inner administration* is Shopware's whole administration (over 1 MB of JavaScript to start)
    for one module, and must be of the shop's version; only one module was run in it.
  - *The JavaScript build* needs a Shopware project with Node next to ZX. ZX does not run it itself.
  - *Events inside a request of the shop.* A subscriber to a page-loaded event is never called:
    nothing synchronous reaches the host then. ShareBasket shows its link again on the cart page
    that way; here it shows the button. Business events arrive as webhooks, but only written and
    deleted entities are turned back into the event objects subscribers expect.
  - *Decorators* of the shop's services are built and wrap a stand-in. The shop goes on using its own.
  - *Payment handlers, flow actions, CMS element resolvers* of a plugin are not connected to the
    app's payment and action endpoints.
  - *Template variables.* A plugin's object arrives as its JSON, so a template that calls a method
    on it fails. A Shopware entity is loaded again in the shop; what the plugin changed on the
    object is lost. An `EntitySearchResult` arrives as its JSON, not as a list.
  - *The bridge* needs JavaScript in the browser and Shopware 6.7.1. A link to a route shows a page
    that waits first, so a crawler sees no content there. A ticket is not bound to the session;
    it is 128 random bits, read once.
  - *One request costs* two extra round trips and a handful of API calls. Sessions, tokens and
    registrations are files of one host process.
  - *Only ShareBasket was run.* For the other six plugins the object graph builds; nothing of them
    was called. The runtime's PHP has no tests of its own here (no PHP on this machine); the tests
    cover the generator, and the runtime was exercised in the container.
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
