# Transcend · Executable applications for people and agents

Start with the [architecture and strategic plan](STRATEGY.md) and the [kernel guide](docs/transcend/KERNEL.md).
The new v2 draft lets an agent generate, inspect, compose and change typed applications.
Programs travel independently of their host, permissions and live state. Run
`python3 tests/test_transcend_kernel.py` to exercise the kernel in isolation.

## Existing extension virtualizer and v1 packages

Compile Shopware, WooCommerce and Magento 2 extensions into a common package with `zx`.
Review portable procedures, hybrid Rust execution and dependencies that still need their host.

**[Portable apps and agent access](docs/transcend/README.md)** · Build a single .tapp from five
modules and run it across Rust and an independent JavaScript evaluator. Switch a document
service from original PHP to an offline learned implementation, move application state,
and expose reviewed operations through MCP. [Download the offline demo](docs/transcend/Transcend.html)
or run `python3 tools/transcend_demo.py zx-out/portable --serve` after installing the prerequisites.
The format is a draft with explicit support boundaries.

**[Run four extensions together](https://transcend-lab.vercel.app/?demo=all)** · The protected
Lab compiles a Shopware app, a WooCommerce extension, a Magento observer and a Shopware plugin
into a single Rust application. Change the delivery date or simulate an ERP outage. See the
[application guide](APPLICATION.md) for the CLI, service binding and Shopware integration.

**[Render templates](APPLICATION.md#ui-and-host-context)** · Select a template and edit its
input data to run a view in Rust. Supported Twig, Vue and Magento snapshots become inert
node trees. A fragment can omit styles, actions, parent blocks and nested templates.

**[Learn a missing computation](OPENAI.md#specialize-an-import)** · Record a pure service,
reserve blind examples and let OpenAI propose a local expression. The runtime compares
values, state and effects before exporting a separate candidate for review.

**[Transcend Lab](lab/README.md)** · Deploy a private browser workspace to compile packages,
inspect code paths, run selected methods and simulate carts on the Rust engine.

**[Convert complete extensions](CONVERT.md)** · Run `python3 -m zx convert PATH -o zx-out/release`
to compile a plugin, an app, a ZIP or an extension collection. Open the generated `index.html`
to review capabilities, generated bindings, native dependencies and Shopware builds. The compiler
can combine several foreign extensions in one plugin and compare results against a trusted original.

**[Public package checks](tests/ucir/PACKAGES.md)** · Reproduce the file, procedure and
invocation counts on Shopware PayPal, WooCommerce Stripe and three Magento modules.
Use `python3 tools/ucir_audit.py PATH` for another extension. To try stateful execution
in the browser, open the [two order export scenarios](lab/README.md#replay-and-learning).

**[Portable extensions with UCIR and Rust](UCIR.md)** · Build a source capsule, link supported
pricing and checkout decisions from different platforms, review collisions in Studio, and run
the plan from Shopware through one local adapter. Experimental, with explicit partial coverage.

**[Optional OpenAI compiler](OPENAI.md)** · Inspect masked methods, test proposals in Rust,
and compare static and assisted conversion on WooCommerce, Magento 2 and Shopware fixtures.

TRANSCEND virtualizes an extension: it reads the code (never runs it while reading), turns it into
one format, a capability graph with a Lean document, and runs the code itself, unchanged, in a host
next to the shop. The shop sees an app. The extension sees the platform it was written for.

**A plugin is code that runs inside the shop. TRANSCEND takes the shop out of that sentence.**

Shopware has two kinds of extensions. A plugin runs its PHP in the shop's own process: it can do
anything, which is why merchants have thousands of them, and why a cloud shop cannot take any of
them. An app runs on a server of its own and talks to the shop through webhooks and APIs: it is safe,
which is why it can do far less. Every merchant who moves to the cloud meets that wall, and every
vendor who wants to be in the cloud writes the plugin a second time.

TRANSCEND removes the choice. It reads a plugin, understands what every part of it does, and runs it as it
is, byte for byte, as an app: the plugin's PHP in a host next to the shop, linked against the shop's
APIs instead of Shopware's kernel, and a bus that carries the shop's own objects to the host at the
exact places where the plugin works inside a request (a cart being calculated, an order being
written, a page being loaded) and takes back the plugin's changes, checked, before the shop applies
them. The shop runs no foreign code. The customer, the merchant and the Store API see what they see
with the plugin installed, and the tools here prove it, cart by cart and page by page.

It is not built around one plugin. Fifty open-source plugins, from a one-file listener to the
payment plugins of Mollie, PayPal and Adyen with 144 to 198 entry points each, are read: 1,112
entry points, 1,110 placed, two left unserved (a Twig node visitor and Twig token parsers, which
change how the shop compiles templates). Nine of them run in a real shop as apps, next to each
other, without a line changed. An order surcharge plugin adds its logistic fee and cash-on-delivery
fee to the shop's carts from the host, as its own line items; a minimum order value adds its
surcharge and a delivery date calculator skips the weekend, both as installed natively, and an
access protection answers the storefront with its 401. Four of the nine are from the
[FriendsOfShopware](https://github.com/FriendsOfShopware) community:
[HtmlMinify](#tested-on-plugins-it-was-not-built-for) minifies every page the shop renders
(133,642 to 87,910 bytes) from a `kernel.response` listener in the host; ProductCompare's compare
pages are byte for byte what the plugin installed renders; ShareBasket saves a cart and restores it
in another session; Altcha's captcha guards the registration form: no solution or a forged one is
refused, a solved one passes once and its replay is refused. A large closed-source plugin of about
1,800 files, 704 entry points and 71 migrations runs the same way: three orders placed with the app
and with the plugin installed natively in the same shop leave the same totals, line items, states,
custom fields and stock, 93 of 93 values equal.

Around that runtime sits a model of the extension itself:

- **A logic graph** (`zx logic`) that says, for every entry point, what it reads, what it writes,
  where it has to run (in the shop's request, in the host, as a webhook) and why.
- **A Lean 4 document** with a visual Shopware view: the extension as typed data, the migration as
  theorems that close one by one, editable by a person, an editor or an agent.
- **A workbench** (`zx studio`, [TRANSCEND Studio](#transcend-studio-the-workbench)): load an
  extension or pick one, and follow it from its files to the capability graph, the map of who talks
  to whom, the sandbox core, the Lean proofs, a simulated bus call with measured times, a one-click
  install into Shopware and live load profiles; a WooCommerce extension or Magento 2 module built
  into a host the same way; agents that check findings on request. A read-only copy with 73
  extensions is [published](https://sthamann.github.io/shopware-transcend/studio/).
- **A review** (`zx audit`, `zx carts`, [the review page](#reviewing-an-extension-findings-statements-carts)):
  SQL, code, files, output and access control read along the way the input takes, each finding
  with line, reason and fix, four more Lean statements that hold only without findings, and
  generated carts against the running shop.
- **Compilers from that document**: the Shopware package again (byte for byte when unmodified), a
  Shopware cloud app, an app backend, and a [Veyndo](https://github.com/veyndo/veyndo) app.

**WooCommerce extensions go into the same format.** A WooCommerce extension is a WordPress plugin:
PHP that hooks callbacks onto `woocommerce_cart_calculate_fees`, `woocommerce_check_cart_items`,
`woocommerce_checkout_order_processed` and so on. `zx` reads it and writes the Shopware plugin that
carries it: the extension byte for byte, a WordPress runtime for the API it calls, its settings as
the shop's configuration, and a cart processor, a cart validator and an order subscriber that fire
its hooks on `WC_Cart` and `WC_Order` over the shop's own cart and order. From there it is a plugin
like any other: same host, same bus, same Lean document. **Three extensions from wordpress.org run
in the shop unchanged**: a minimum order amount that blocks the checkout with its own message, a
min/max/step quantity control whose answer is the storefront's quantity field, and Pay for Payment
(2,191 functions, the Freemius SDK and a bundled PHP-DI inside) whose fee per payment method is a
line item of the cart and of the placed order ([below](#woocommerce-extensions-in-the-same-format)).

**Magento 2 modules too.** A module's totals collectors, observers and plugins (interceptors) run on
Magento's own objects, a quote and an order built over the shop's cart and order, in a runtime of
Magento's object manager next to the module, byte for byte. **29 modules from GitHub are installed in
the lab shop as apps**: 14 run their code in a host (fees per payment method, custom fees from a
table, a surcharge per product, a weight limit per shipping method, an e-mail rule that stops the
order, order observers), 15 whose code has no place in a shop are apps of their settings
([below](#magento-2-modules-in-the-same-format)).

```
app or plugin  ──decompile──▶  capability graph  ──▶  Lean document (.lean / .leanui.json)
                                     ▲                         │  edit: Studio, editor, agent
Shopware package   ◀──compile──      │       ◀──apply──────────┘
Shopware cloud app ◀──project──  capability graph  ──check──▶  Shopware's schemas and install rules
app backend        ◀──generate──
PHP host + bus     ◀──link─────  the plugin's own PHP, unchanged, outside the shop
Veyndo app         ◀──convert──
```

```bash
python3 -m zx host path/to/Plugin -o out --url https://host.example     # the plugin as app + host
python3 -m zx host path/to/woo-extension -o out --url https://host.example   # a WooCommerce extension, the same
python3 -m zx host path/to/magento-module -o out --url https://host.example  # a Magento 2 module, the same
python3 -m zx describe path/to/any-extension     # what it is in the one port schema (transcend.port/1)
python3 -m zx bundle ext-a ext-b ext-c -o out    # extensions of any platform as one plugin, one host
python3 -m zx recompile path/to/Extension.zip -o zx-out --backend https://my-backend.example
```

Python 3.9 or newer, standard library only; the PHP analyzer and the host need PHP 8.2 and Composer.
Shopware itself needs no changes beyond the bus plugin (`zx/buskit/ZxBus`), which is the one piece
of code the shop runs on behalf of all apps, and builds nothing but data from what they send.

### Where this goes

- **Every plugin a cloud candidate.** The question for a plugin stops being "is there an app
  version?" and becomes "which of its parts may the shop let in?", answered per entry point, with
  a reason, before anything is installed. What the logic graph places on the bus, in the host or
  in neither is a list a vendor can work down, not a rewrite.
- **One runtime contract for many shops.** A host serves any number of shops, each with its own
  database for the plugin's tables and its own registration. The shop's side is one plugin that
  checks every change against invariants it does not have to trust the vendor for.
- **Proofs instead of hope.** Each step has a comparison against the plugin installed in the same
  shop, and the Lean document states what a finished migration has to satisfy. A migration is done
  when its obligations are closed and its comparisons are equal.
- **Other platforms as sources and targets.** WooCommerce extensions and Magento 2 modules come in
  today, through [one port schema](#one-schema-for-every-platform-the-port) that a further platform
  joins with an adapter and a runtime; Veyndo apps go out. A plugin understood once is a plugin that can move.

## The pieces and who does what

TRANSCEND is two things that are easy to mix up: a **runtime** that runs a plugin as an app, and a **model**
of the plugin in which its migration is described, checked and edited. The runtime is what a shop and
its customers meet. The model is what a vendor, an agent or a reviewer works with. Lean and LeanUI
belong to the model: a shop and a host run without them.

| Piece | What it is | Its job |
|---|---|---|
| `zx` (this repository, Python) | decompiler, logic graph, compilers | reads a plugin or app into a capability graph, says for every entry point what it reads and writes and where it has to run, and writes everything below from that graph |
| Host (`<Name>.host/`, PHP) | the plugin's PHP, byte for byte, and a runtime | the cloud service that holds the plugin's code: one per app, any number of shops |
| App (`<Name>.host-app/`) | an ordinary Shopware app | what the shop installs: manifest, permissions, webhooks, custom entities, templates, configuration, and the list of bus hooks |
| ZxBus (`zx/buskit/ZxBus`, a Shopware plugin) | the shop's side, once per shop, for all apps | calls the host at the plugin's place inside a request, builds only data from the answer, checks every change before it is applied |
| Lean document (`<Name>.lean`) | the plugin as typed data, the migration as theorems | the contract: what the app has to satisfy (nothing native in the shop, no event lost, every read granted, nothing opaque); Lean decides which obligations hold. `zx host` writes it for the app with its host, `zx lean` for the app without PHP |
| LeanUI SpecGraph (`<Name>.leanui.json`) and LeanUI Studio | the same document as a graph, with a Shopware view | the visual builder: the app's configuration cards, custom fields, entities, flow actions, rule conditions and modules as forms and tables on a canvas, edited there and written back into the package by `zx apply` |
| Veyndo | another commerce platform | a second target compiled from the same graph |

```
BUILD TIME, once per plugin version                         RUN TIME, every request

plugin ──zx decompile──▶ capability graph ──zx logic──▶ logic graph
                              │      ▲                      │  entry points, reads, writes,
                              │      └── zx apply ◀──┐      │  where each one runs, and why
                              ▼                      │      ▼
                     Lean document ◀──── LeanUI Studio, editor, agent
                     (obligations open / closed)
                              │
             zx host ─────────┴──────────────┐
                ▼                            ▼
     <Name>.host-app/  ──app:install──▶  shop + ZxBus  ◀──bus/call, signed──▶  <Name>.host/  (zx serve)
     manifest, hooks                     builds data only                      the plugin's PHP
```

The visual builder is where the parts of an app that are configuration live: a merchant-facing
settings card, a custom field set, an entity, a flow action's parameters. Those are lifted into the
model, shown as editable forms, and regenerated when changed. The parts that are code (a cart
processor, a subscriber) are shown as services with their dependencies and handlers, read-only: they
are not rewritten, they run in the host as they are. So the Studio and the host divide the plugin
between them: what can be edited as data is edited as data, what is code keeps running as code, and
the Lean document says, per capability, which of the two it is and whether the app is complete.
[The Lean document](#the-lean-document) and [the Shopware view](#the-shopware-view-in-leanui-studio)
have the details.

## What works today

TRANSCEND takes an existing Shopware plugin, unchanged, and runs it with a shop that executes no foreign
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

### How a plugin becomes an app, step by step

What `zx host` does with a plugin, in order. Nothing in it runs the plugin's code; it reads.

1. **Read the package.** A zip, a folder or a repository with a plugin in it (tool folders, lock
   files and tests beside the plugin are named and left out). Its `composer.json` gives the name,
   the PSR-4 roots and the plugin class.
2. **Decompile** into the capability graph: every file becomes a capability with a kind (service,
   entity definition, migration, template, snippet, configuration card, storefront script, ...), a
   tier (declarative, sandbox, native, inert) and a fidelity (lifted into the model, described,
   or carried as bytes). Service files are followed through their imports, prototypes
   (`<prototype>`, `Acme\:` with `resource:` in YAML, `$services->load()`) and autoconfiguration.
3. **Analyse the PHP** (`zx logic`, nikic/php-parser): per entry point, what it reads (configuration
   keys, entities and the fields its criteria name, SQL tables, cart, context), what it writes, what
   it dispatches. Event names are resolved from constants, `::class`, concatenations, Shopware's
   extension points and static methods, against Shopware's own constants by version. Each entry point
   is then placed: **bus** (it works inside a request of the shop), **host** (only the plugin's own
   code reaches it), **webhook** (it may run after the request), or **unserved**, each with a reason.
4. **Project the app.** The manifest gets the plugin's name, labels and version (a higher app version
   for every build); the permissions it needs, computed from what the code reads, with association
   paths walked through the definitions; the webhooks for its asynchronous listeners and the app's
   lifecycle; its tables as custom entities; its configuration, with components only plugins may use
   turned into the input fields apps may use; templates, snippets and built storefront JavaScript.
   The files are checked against Shopware's own XSDs of the target version.
5. **Write the host**: the plugin's files byte for byte in `plugin/`, the runtime in `runtime/`, the
   wire classes the shop uses too in `runtime/wire/`, a `Dockerfile`, and `host.json` with the app's
   name and its shop-facing routes.
6. **Write the bus hooks** into the app (`Resources/zx-bus.json`): one entry per place in a request,
   with everything the shop needs to call it and to check its answer. The two hooks of the order
   surcharge plugin:

   ```json
   {"hook": "cart.process", "service": "Act\\OrderSurcharges\\Cart\\LogisticSurchargeProcessor",
    "priority": -5000, "failure": "closed", "money": true, "budgetMs": 250,
    "reads": {"config": ["ActOrderSurcharges.config"], "entities": []},
    "writes": ["cart:add", "cart:remove"], "types": ["cod-fee", "logistic-surcharge"]}
   ```

   `failure: closed` because it writes money: without its answer the shop takes no order. `types` are
   the line item types the plugin brings, the only ones besides discounts it may add to a cart.
   Shopware services the plugin calls that no API mirrors are listed in `services`
   (`QuantityPriceCalculator` here) and run in the shop for the app.
7. **Install.** The shop installs the app like any other. The host gets the registration, signed with
   the app's secret, and keeps the shop's credentials. ZxBus reads `zx-bus.json` and puts the hooks
   into the shop's container. On activation the host runs the plugin's migrations in its own database
   for that shop and makes the rows they write into Shopware's tables in the shop, as the app.

### The host: the cloud service with the plugin's code

A host is one long-running PHP process per app (`php runtime/bin/zx serve`), started from the
`Dockerfile` it is written with. At start it builds a Symfony container from the plugin's own service
configuration and links every service the plugin asks Shopware for: to a service of the plugin, to a
remote class that does the work through the shop's Admin or Store API, to Shopware's own class where
it needs nothing of the kernel, or to a relay that runs a Shopware service in the shop
([PHP host](#php-host) has the table). That takes about 0.2 s, once; then the process serves request
after request from memory. Several processes can share one port.

| It answers | For |
|---|---|
| `GET /register`, signed | the shop installing the app; the host keeps one entry per shop |
| `POST /bus/call`, signed both ways | a bus hook inside a shop's request: cart, event, decorated service, tagged service, rule, Twig call, route |
| `POST /webhook/...` | the plugin's asynchronous listeners, the app's lifecycle (migrations on activation and update) |
| `POST /gateway/context` | a storefront route of the plugin, through the app's context gateway |
| `/admin/...` | the plugin's administration module, in Shopware's own administration in a frame |
| `zx tasks`, `zx run`, `zx sql` | its scheduled tasks, console commands, SQL as its code would run it |

A bus call is a short conversation. The shop sends the objects the plugin works on (the cart, the
event, the method's arguments) as trees: everything the plugin's code may read, objects it does not
read as placeholders it can ask for, parts the host already holds as a hash. The host rebuilds them
with the plugin's own classes, runs the plugin's method, and answers with the operations that change
what it changed. If the code reads something the call did not carry (a repository search, a
configuration value, a service of the shop), the host answers with what it needs instead; the shop
gets it as the app, in its own process, and the host runs the method again with the answer. Each
round's SQL on the plugin's tables is one transaction, kept only when the round answers. The shop
then checks the operations, tries them on copies, checks the cart's invariants, and applies them.

Each shop has its own database in the host for the plugin's tables (`ZX_DATABASE_URL`), and a copy
of the Shopware tables the plugin's SQL names, brought up to date through the Admin API before a
statement runs. The host holds no state the shop needs: stopped, the shop goes on as if the plugin
were not installed, and only where it decides about money does the shop stop taking orders until it
answers.

### What of a plugin runs, and how

| In the plugin | How it runs | Shown with |
|---|---|---|
| Cart processors and collectors | bus hook `cart.process`, at the plugin's priority; a collector that is no processor: `cart.collect` | `ZxCartRule`: 9 of 9 carts equal to the plugin installed |
| Listeners on events inside the request: entities loaded, pages loaded, listing criteria, any other | bus hook `event.sync`, at the listener's priority | `ZxShowcase`: Store API and storefront equal, 8 of 8 |
| Decorators of Shopware services, also on the cart's path and on writing an order | bus hook `service.decorate`; the decorated service answers through the shop; its return value may be a value class of Shopware (`StockDataCollection`) | `ZxShowcase` with `ZxCartRule`: prices on pages and in carts equal; a large closed-source plugin's order persister and stock storage: orders placed, stock taken off once |
| Decorators of the plugin's own services | in the host, as Symfony decorates them | 27 in the closed-source plugin |
| Listeners on the HTTP kernel (`kernel.request`, `kernel.response`, ...) | where their own guard says: on the plugin's routes or paths in the host; on routes or paths of the shop a bus hook the shop calls only for those requests | HtmlMinify: its `kernel.response` listener, guarded by the response's content type, minifies every HTML page of the shop; the changed response comes back and is changed in place in the shop. [Where an entry point runs](#where-an-entry-point-runs) |
| Listeners on console and Messenger worker events | in the host, around the plugin's commands and jobs | 5 in the closed-source plugin |
| Services of Shopware the plugin is built with (cart calculator, document generator, mail service, number ranges, sales channel context factory, ...) | run in the shop for the app, by name, if the registration lists them and the shop's policy allows them; arguments are data, the context is the app's | [Services of the shop](#services-of-the-shop) |
| Structs of the plugin's own classes added to pages or entities | arrive in the shop as stand-ins that keep the getters and the JSON the class writes; templates read them as they would | `ZxShowcase` product page |
| Repository reads and searches, system configuration, the cart service, state machines | linked to the Admin and Store API, as the app and with its rights; inside a bus hook answered in-process by the shop | [PHP host](#php-host) |
| Routes of every scope: Admin API, Store API, storefront | bus hook `route.call`: the shop registers each route at the plugin's path, name, methods, requirements and defaults (`_acl`, `_httpCache`, `XmlHttpRequest`, `csrf_protected`, ...; defaults of the class's `#[Route]` apply to each method's route, the method's own win), checks the caller as for any route of that scope, and sends the request with its body and context; the controller runs in the host with the kernel's request, controller and response events; its response comes back with status, headers and cookies; a storefront page it renders is rendered by the shop, with the theme | ProductCompare: `/compare`, `/compare/content`, `/compare/offcanvas` equal to the plugin installed; ShareBasket: save and restore a cart; Altcha: `/altcha/challenge`, rate-limited as the plugin configures; 568 routes of the closed-source plugin in the shop's router |
| Rule conditions (`Rule` subclasses) | bus hook `rule.match`: a stand-in of the plugin's own class name in the shop's rule registry; `match` is asked in the host with the condition's values and the scope; constraints and the rule builder's fields come from the plugin's class once and are cached; the stand-in implements the plugin's own interfaces, and their methods are asked in the host too | 4 conditions of the closed-source plugin: in `/api/_info/rule-config`, evaluated per cart, invalid values refused on save, true and false where they should be. The fixture's rule is `instanceof` its plugin's interface in the shop, and `describe('kg')` comes back from the host |
| Twig filters, functions and tests | bus hook `twig.call`: an extension in the shop's Twig, for storefront, mails and documents; each call is asked in the host, the same call once per request | the closed-source plugin's invoice template renders with its 4 filters |
| Any other service the shop finds by tag: tax providers, flow actions, document renderers, cart validators, payment handlers, CMS resolvers, route scopes, ... | bus hook `service.tagged`: a stand-in of the plugin's own class (some registries key by class) with the plugin's tags and attributes; methods that return a literal (`getName`, `getType`, `getId`, `requirements`) are answered in the shop, the others in the host. The stand-in implements the plugin's own interfaces and the other interfaces of Shopware its class has; a property of Shopware's type that the plugin sets by its default (a route scope's `allowedPaths`) has that default; its hook is made only when the host is asked, so the shop's container may build it while it compiles | Altcha: its captcha in the shop's captcha registry (`shopware.storefront.captcha`), asked in the host on every registration. A tax provider on an order, a flow action writing an order's custom fields, a cart validator on every cart (closed-source plugin). `tests/fixtures/ZxExtensions` as an app: its payment handler pays an order through `/store-api/handle-payment` and writes the transaction's custom field; its CMS resolver fills a slot of a page from `/store-api/cms/{id}`; its own route scope `zx_note` answers 412 without its header and 200 with it, `isAllowed` asked in the host |
| Administration modules and overrides | the plugin's built bundle is loaded by the shop's own administration, as a plugin's is: its module, menu entry, component overrides and rule builder conditions are there natively; the iframe module of the app stays | `/api/_info/config` lists the plugin's bundle |
| Entity definitions and migrations | custom entities in the shop; names mapped in both directions; the plugin's migrations run in the host's database, each once, when the app is activated or updated (webhooks `app.activated`, `app.updated`) or at its first use; rows they write into tables of Shopware (document types, mail templates, flows, custom field sets, number ranges, tax providers, payment methods) are made in the shop through the Admin API, as the app; a column, index or foreign key they add to a table of Shopware (`ALTER TABLE product ADD COLUMN ...`) is added by the bus for the app, only what adds, recorded per app and taken away when the app is removed without its data | Altcha: its three migrations add and merge its entry into the shop's captcha configuration (`JSON_MERGE_PATCH`, computed by MySQL on the host's copy and written back as the app). The closed-source plugin: 71 of 71 migrations, 12 of them with rows in the shop. The fixture: its payment method and document type made, `product.zx_note` and `idx.zx_note` added, both gone after `app:uninstall` |
| Raw SQL | runs as written on a MySQL of the host that mirrors the tables it names; what a bus hook writes there is one transaction per round | [PHP host](#php-host) |
| Privileges the plugin checks (`$source->isAllowed('commerce_operations:read')`) | the host's context is the app as the shop knows it: Shopware's privileges as the app's role has them, the plugin's own as granted | [PHP host](#php-host) |
| Subscribers to entity written / deleted and business events | webhooks; entity events, a placed order and mails are rebuilt as their event objects ([not the other business events yet](#not-done)) | [PHP host](#php-host) |
| Scheduled tasks, console commands | `php runtime/bin/zx tasks`, `zx run` | [PHP host](#php-host) |
| Templates, snippets, configuration, storefront JS and CSS | carried by the app; JS built with Shopware's own build; a configuration component only plugins may use becomes the input field of the same kind (`sw-switch-field` to `bool`); a PHP constant a template reads is written in, also one put together from others | [Cloud projection](#cloud-projection) |
| Services registered by a prototype and tagged by autoconfiguration (`<prototype namespace="X\" resource="../../"/>`, `#[AutoconfigureTag]`) | tagged as Symfony would, by the type they extend or implement, and placed like any other service | Altcha's captcha (`#[AutoconfigureTag]` under a prototype), ShareBasket, TemplateMail |
| Shopware services the plugin is built with that read entities themselves (`ProductReviewLoader`, ...) | run in the host as Shopware's own class; the app is granted what they read, from Shopware's own code, by version | ProductCompare's review loader: `product_review`, `language`, `locale` |
| Rate limiters, cache pools and locks (`shopware.api.rate_limiter` in the plugin's `packages/*.yaml`, `cache.app`, `LockFactory`) | in the host, per host, with the plugin's limits; pools and locks in the host's own storage, so a used captcha stays used over a restart | Altcha |
| Links to its own storefront routes through the app script endpoint | written by the shop as the plugin's own path (`/compare`, not `/storefront/script/compare-page`) | ProductCompare's offcanvas link |

### Tested on plugins it was not built for

To check that the rules are general, twelve plugins of the
[FriendsOfShopware](https://github.com/FriendsOfShopware) community were taken from their
repositories as they are and read; four were built as apps, installed in the same Shopware 6.7 shop
next to the bus and compared with themselves installed natively.

```bash
python3 -m zx logic path/to/FroshProductCompare -o out
python3 -m zx host  path/to/FroshProductCompare -o out --url http://host:8004
```

| Plugin | Entry points | Where they run | Unserved |
|---|---|---|---|
| FroshTools | 88: 57 routes, 18 listeners, 12 commands, 1 job | 57 `route.call`, 1 `event.sync`, 1 in the host, the rest webhooks and host commands | 0 |
| MailArchive | 14: 5 routes, 6 listeners, 2 jobs, 1 command | 5 `route.call`, 6 `event.sync` | 0 |
| ShareBasket | 9: 5 routes, 2 listeners, 1 job, 1 command | 5 `route.call`, 2 `event.sync` | 0 |
| TemplateMail | 7: 3 tagged services, 3 listeners, 1 command | 1 `service.tagged`, 3 `event.sync` | 0 |
| ThumbnailProcessor | 7: 2 decorators, 4 listeners, 1 route | 2 `service.decorate`, 2 `event.sync`, 1 `route.call` | 0 |
| ProductCompare | 7: 3 storefront routes, 4 listeners | 3 `route.call`, 4 `event.sync` | 0 |
| AltchaCaptcha | 3: 1 route, 2 tagged services | 1 `route.call`, 1 `service.tagged` (the captcha) | 0 |
| FlowBuilderInsights | 3: 2 listeners, 1 job | 2 `event.sync` | 0 |
| RobotsTxt | 2: 1 route, 1 Twig extension | 1 `route.call`, 1 `twig.call` | 0 |
| HtmlMinify | 1 `kernel.response` listener | 1 `event.sync`, only for HTML responses | 0 |
| LazySizes, FilterSearch | templates and storefront JS only | carried by the app | 0 |

What ran in the shop, as apps:

| Plugin | What was checked | Result |
|---|---|---|
| ProductCompare | add products, the offcanvas, `/compare/content`, the `/compare` page, compared tag by tag with the plugin installed | `/compare/content` and `/compare/offcanvas` byte for byte equal after ids and timestamps are normalized; `/compare` differs only in the debug toolbar |
| HtmlMinify | every storefront page | minified in the shop's response: the home page 133,642 to 87,910 bytes. The host runs in production mode; the plugin installed in a shop in development mode does nothing, as it says |
| ShareBasket | save a cart, open the link in a new session | the new session has the cart, quantities included |
| AltchaCaptcha | a challenge, the registration form without, with a forged and with a solved captcha, the solved one again | challenge signed by the host with the plugin's secret; refused, refused, customer created, replay refused. Its migrations merged its entry into the shop's captcha configuration, the other captchas kept |

Each plugin needed something no earlier plugin had, and each became a rule, not a case:

- **Event names put together from constants** (`ProductDefinition::ENTITY_NAME . '.written'`, a
  constant of the plugin made of two others): resolved, with Shopware's own constants read from its
  source by version.
- **Services registered by a prototype and tagged by autoconfiguration**: tagged by their type or
  `#[AutoconfigureTag]`, as Symfony does.
- **A kernel listener guarded by the response's content type** is a bus hook on the shop's HTML
  responses, and **a response a listener changes comes back** and is changed in place.
- **Shopware services that read on their own** get the app the rights they need, from a table of what
  each service of Shopware reads, made from Shopware's code.
- **Configuration components only plugins may use** become the input field of the same kind.
- **Rate limiters, cache pools and locks** of the plugin work in the host.
- **A migration whose value MySQL computes** (`JSON_MERGE_PATCH`) is computed on the host's copy and
  written back to the shop.
- **Links to the plugin's storefront routes** are the plugin's paths again.
- **A plugin that does not admit the shop's version** (RobotsTxt asks for `~6.7.0.0`, the shop is
  6.7.16) is named before it is installed: `SHOPWARE_VERSION_EXCLUDED`. Shopware would refuse it
  as a plugin too.

A large closed-source plugin (about 1,800 files, 704 entry points, 71 migrations, 568 routes, an
order persister and stock storage decorator, rule conditions, a tax provider, flow actions, document
renderers and Twig filters) was taken the same way: 618 bus hooks, 38 entry points in the host, 485
of 485 services linked, 71 of 71 migrations; three orders placed with the app and with the plugin
installed natively from the same snapshot leave 93 of 93 compared values equal, with `ZxCartRule`
and `ZxShowcase` still equal on the same shop.

#### A second round: payment, CMS, tax, B2B and surcharge plugins

Nineteen more open-source plugins were taken from their repositories as they are: the payment
plugins of Mollie, PayPal (Shopware's own) and Adyen, the blog of OpenBlogware, a tax provider,
five more FriendsOfShopware plugins, an abandoned-cart plugin and eight of Actualize (passkeys, B2B
registration, quote documents, price hiding, order surcharges, ...).

| Plugin | Entry points | Bus hooks | In the host | Unserved |
|---|---|---|---|---|
| Mollie | 198: 93 routes, 61 listeners, 29 tagged services, 6 commands, 5 jobs, 2 rules, 1 cart collector, 1 Twig extension | 93 `route.call`, 34 `event.sync`, 9 `service.tagged`, 2 `rule.match`, 1 `cart.collect`, 1 `twig.call` | 22 | 0 |
| PayPal | 153: 66 routes, 57 listeners, 11 decorators, 11 jobs, 4 tagged, 4 commands | 66 `route.call`, 50 `event.sync`, 7 `service.decorate`, 3 `service.tagged` | 3 | 0 |
| Adyen | 144: 77 tagged services, 45 routes, 12 listeners, 5 commands, 4 jobs, 1 decorator | 62 `service.tagged` (payment handlers among them), 45 `route.call`, 11 `event.sync`, 1 `service.decorate` | 1 | 0 |
| OpenBlogware | 53: 34 tagged services (CMS resolvers, ...), 13 listeners, 5 routes, 1 decorator | 9 `service.tagged`, 5 `route.call`, 2 `event.sync`, 1 `service.decorate` | 2 | 0 |
| FroshAI | 48: 42 routes, 4 listeners, 2 jobs | 42 `route.call` | 4 | 0 |
| ActPasskey | 31: 23 routes, 7 listeners, 1 Twig extension | 23 `route.call`, 4 `event.sync`, 1 `twig.call` | 1 | 0 |
| ActPriceHide | 12: 11 listeners, 1 command | 8 `event.sync` | 3 | 0 |
| 10 more (InformationBar, abandoned cart, MailAddressTester, Mjml, Adminer, QuoteDocument, NewsletterCheckout, PrimaryOrderRefs, B2bRegistration, a Canadian tax provider) | 1 to 8 each | 0 to 6 each | 0 | 0 |
| ActOrderSurcharges | 2 cart processors | 2 `cart.process` | 0 | 0 |
| FroshDevelopmentHelper | 3: a command, a Twig node visitor, a listener | none | 1 | 1: the node visitor changes how Twig compiles, which the shop does itself |

In all, 679 entry points, 503 of them bus hooks. Two ran as apps next to the seven already in the shop:

| Plugin | What was checked | Result |
|---|---|---|
| ActOrderSurcharges | a cart with a product, the logistic fee and the cash-on-delivery fee switched on in its configuration | the cart has both fees (4.90 and 5.95) as the plugin's own line items, in the Store API and on the storefront's cart page; switched off, carts equal to the shop without it (9 of 9) |
| ActInformationBar | installed and active, its configuration without its display-only component | pages and carts as without it (the page comparisons differ only in stock counts that orders of earlier runs had moved) |

What this round added, again as rules:

- **More ways to name an event**: `ExtensionDispatcher::post(CmsSlotsDataResolveExtension::NAME)`
  is `cms-slots-data.resolve.post`; a static method of the plugin that returns a literal
  (`RefundOrderAction::getName()`); a constant holding `X::class`; `'subscription.' . X::class`. The
  constants of every `*Events` class of Shopware are in the tables.
- **An event class of the plugin's own** is dispatched by its own code in the host and is listened
  to there, not on the bus.
- **Service configuration in YAML** (`Mollie\Shopware\: {resource: ...}`), service files that
  `services.xml` imports, and named arguments (`<argument key="$repository" .../>`), which give the
  entity of a repository.
- **`#[AutoconfigureTag('flow.action', ['key' => ..., 'priority' => 900])]`**: the tag's attributes
  too, so a flow action is found under its key.
- **A plugin's own `LineItem` class** arrives in the shop as a real `LineItem` that keeps the
  plugin's class name and properties (`Zx\Bus\Wire\Of\...LineItem`), so the shop's code that asks
  `instanceof LineItem` gets one, and a stored cart reads it back. Another app's host that does not
  have the class gets the same.
- **Line items of the plugin's own types** may be added, changed and removed by its hook, never as
  goods; Shopware's own types stay refused.
- **A configuration component of the plugin's administration that only shows something** (an info
  box) is left out of the app's configuration; a card left empty goes with it.

#### A third round: nineteen more, three of them as apps

Nineteen more plugins, the most-starred Shopware 6 plugins on GitHub that the first two rounds did
not have: two more payment plugins (Pay.nl, Nets), FACT-Finder's search, a tag manager, Matomo,
an image hotspot CMS element, MoorlFoundation (the base of a family of CMS plugins), Shopware's
agentic commerce `SwagUcp`, a minimum order value, a delivery date calculator, a storefront access
protection, WebP images and others.

| Plugin | Entry points | Bus hooks | In the host | Unserved |
|---|---|---|---|---|
| MoorlFoundation | 81: 36 tagged services, 18 routes, 16 listeners, 5 decorators, 3 Twig extensions, ... | 18 `route.call`, 16 `service.tagged`, 10 `event.sync`, 5 `service.decorate`, 3 `twig.call` | 3 | 0 |
| Pay.nl | 66: 27 listeners, 20 routes, 18 tagged services, 1 cart processor | 23 `event.sync`, 20 `route.call`, 3 `service.tagged`, 1 `cart.process` | 0 | 0 |
| Nets Checkout | 33 | 11 `route.call`, 3 `event.sync`, 3 `service.tagged` | 8 | 0 |
| FACT-Finder | 32 | 10 `route.call`, 5 `event.sync`, 1 `service.decorate`, 1 `twig.call` | 7 | 0 |
| WbmTagManagerEcomm | 25 | 4 `route.call`, 3 `service.tagged`, 2 `event.sync`, 1 `twig.call`, 1 `service.decorate` | 2 | 0 |
| topi payment | 16 | 6 `event.sync`, 2 `route.call`, 1 `service.decorate` | 0 | 0 |
| 12 more (abandoned cart, SwagUcp, Matomo, tags, bundle example, Koality, price on request, promotion to cart, WebP, ...) | 1 to 9 each | 1 to 6 each | 0 | 0 |
| Image hotspot | 3 | 1 `service.decorate`, 1 `event.sync` | 0 | 1: Twig token parsers change how the shop compiles templates |

292 entry points, 185 bus hooks, 20 in the host, one unserved. Three ran as apps, next to the nine
already in the shop, and were compared with themselves installed natively in the same shop:

| Plugin | What was checked | Result |
|---|---|---|
| AreanetMinimumOrderValue | a cart of 19.99 and a cart of 494.99 with a minimum order value of 50 | the small cart gets the plugin's surcharge line item of 30.01 with its label in the customer's language, the large one none; totals 60.85 and 481.09, as with the plugin installed |
| AreanetBetterDeliveryTime | the delivery date of a cart on a Wednesday, Saturdays and Sundays excluded | 2026-12-10 to 2026-12-14 instead of Shopware's 2026-12-10 to 2026-12-12, as with the plugin installed |
| JeboehmAccessProtection | the storefront with the protection on, with an allowed IP range, with only another IP | `401` with the plugin's `WWW-Authenticate` realm; `200`; `401` again |

Each of the three needed something general:

- **A decorator that extends the class it decorates** (`DeliveryBuilder extends DeliveryBuilder`,
  overriding one method): Shopware calls the inherited `build()`, which calls the override through
  `$this`. The proxy in the shop now sends every public method of such a decorator to the host, not
  only the ones it declares; before, the override was never reached.
- **A line item type written where the item is made** (`new LineItem($id, 'minimumOrderValue')`) is
  one of the plugin's own types, which its hook may add.
- **The plugin's own snippets are translated in the host**, in the language of the call's sales
  channel context, so a label the plugin sets with `trans()` is text, not its key.
- **A service Shopware decorates is not copied into the host.** The core `RequestTransformer` is a
  pure class, but in the shop the storefront's decorator finds the sales channel by its domain; a
  copy would have given the plugin a request without one. Such a service now runs in the shop, as
  the app (`ShopServices`), and the services an autowired class takes in its constructor are named
  in the app's registration, so the shop lets it.
- **A request the bus makes itself is plumbing.** A listener on every response
  (`BeforeSendResponseEvent`) read its configuration during its call; the shop answered that read
  with an internal API request, whose response fired the listener again, nine levels deep, until
  the 8 MB limit of a call stopped it (15 s for a page). Kernel events of the bus's own requests now
  reach no app: natively the plugin reads without a request. 0.75 s again, with the protection's 401.
- **`sw-tagged-field`** (a list of free words, here the allowed IPs) is a textarea in the app, one
  word per line; the host gives the plugin the list it reads.
- **A repository that keeps the plugin one folder down** (`Vendor/PluginName/composer.json`) is read
  as that plugin; analyzer notices of a newer PHP go to stderr, not into its JSON.

### Many apps on one shop: what it costs

Twelve apps on one Shopware 6.7 shop: the nine open-source plugins above, the closed-source plugin,
and the two fixtures (`ZxCartRule`, a cart processor; `ZxShowcase`, three listeners and a price
decorator). Twelve hosts, one process each, in one container on the same Docker network. The shop
runs in development mode on Docker Desktop, with Symfony's profiler not collecting (it records every
bus call, its internal requests and their payloads, and here the client waited until the profile was
written: with it, no app was 260 ms on the home page, nine apps 582 ms). Median of 15 requests after
warm-up, two rounds alternating no app, nine apps and twelve apps, the rounds within 3 % of each
other (`tools/bus_latency.py`, December 2026):

| Request | No app | The nine apps of before | All 12 |
|---|---|---|---|
| Home page | 149 ms | 298 ms | 320 ms |
| Product page | 188 ms | 404 ms | 441 ms |
| Store API product | 106 ms | 181 ms | 194 ms |
| Store API listing, 24 products | 107 ms | 174 ms | 190 ms |
| Store API: add a product to a cart | 99 ms | 614 ms | 721 ms |
| Storefront cart page | 177 ms | 747 ms | 864 ms |

Against the first measurement of the nine apps, made with the profiler collecting and a baseline
within 2 % of today's (260, 342, 138, 138, 134 and 319 ms then; 261, 336, 144, 140, 133 and 322 ms
now): adding a product to a cart went from 1,142 to 875 ms (−23 %), the cart page from 1,436 to
1,394 ms. The home page went from 471 to 582 ms and the product page from 977 to 1,048 ms: those
pages do more now, because calls that failed then succeed (the learned reads of a storefront POST,
the information bar's translated entity), and a failed call is a short one.

Where it goes, per request with all twelve (`zx:bus:stats` reads the same log). A call the shop makes
while it answers another call's read counts in both, so the time is given in the hosts, not in total:

| Request | Bus calls | In the hosts | Of it the plugins' own code |
|---|---|---|---|
| Home page | 13 | 90 ms | 81 ms |
| Product page | 23 | 106 ms | 85 ms |
| Store API product | 10 | 13 ms | 3 ms |
| Store API listing, 24 products | 7 | 16 ms | 4 ms |
| Store API: add a product to a cart | 82 | 155 ms | 27 ms |
| Storefront cart page | 164 | 469 ms | 210 ms |

The hosts spend most of a page's time in the plugins' own code (HtmlMinify minifying 133 KB of HTML
three times per page); on a cart the hosts are 155 ms for 82 calls, under 2 ms a call, and the rest
of the 620 ms the apps add is the shop: building the trees, the round trips, checking what came back.

Each app alone, against no app, from the first measurement (profiler collecting; median, product
page / adding to a cart):

| App | Product page | Add to cart | What it does there |
|---|---|---|---|
| ZxShowcase | +165 ms | +68 ms | three page and entity events, a price decorator called per price |
| HtmlMinify | +86 ms | 0 | the whole HTML response to the host and back, minified |
| ProductCompare | +80 ms | +46 ms | its page listeners |
| Closed-source plugin | +42 ms | +63 ms | tagged services, decorators, a cart processor, collector and validator |
| ActInformationBar | +25 ms | 0 | a page listener |
| ActOrderSurcharges | 0 | +106 ms | two cart processors, money, fail-closed |
| ZxCartRule | 0 | +234 ms | one cart processor, see below |
| Altcha, ShareBasket | 10 ms or less | 0 | listeners only where they act |

The three apps of the third round together, today (twelve against nine apps, profiler not
collecting): +37 ms on the product page, +107 ms when adding to a cart (a cart processor and the
delivery builder, called in every pass), +22 ms on the home page (the access protection's listener on
every response, which asks the shop for the request's sales channel: one more round).

What the numbers say:

- **The cost is per call, and the number of calls is what the shop asks for.** A bus call costs 2 to
  20 ms here, under 2 ms of it in the host; a page asks a handful of them, and a listing of 24 products no more than a single
  product (the hooks are called once per event, not per product). Apps add up about linearly: the product
  page with eight apps is close to the base plus the sum of each app alone.
- **The cart is where it grows.** Shopware calculates a cart again until its rules and line items no
  longer change, at most eight times per request (`CartRuleLoader`), and every cart hook is called
  each time. `ZxCartRule` takes its discount out of the cart Shopware keeps, so Shopware sees a
  change in every pass and calculates eight times, installed natively as well; with it, adding a
  product makes 82 bus calls with the twelve apps. A pass whose input is the same as before is answered
  from memory, but these passes are not the same.
- **On a cart the plugins' code is the smaller part.** 27 ms of the hosts' 155 ms are the plugins'
  own code; the rest of the 620 ms is the shop building trees, the dry run and the HTTP round trip.
- **A host is small.** Resident memory of the twelve host processes after the runs: 58 to 119 MB
  each, 239 MB for the closed-source plugin (1,800 files, 485 services linked).

#### Making a call cheaper, and a host wider

Where the time of a bus call went, on a cart with all apps (before): 867 ms of bus calls for one
add-to-cart, of it 201 ms building trees in the shop, 310 ms in round trips to the hosts (240 ms
of them inside the hosts) and 259 ms for the shop's checks; the plugins' own code about 0.3 ms a call. So the work was on the wire, in
PHP, on both sides:

| Step, on a real cart (514 objects, 3,383 values; context 35 KB, cart 53 KB) | Before | Now | |
|---|---|---|---|
| Tree: objects to the wire | 3.2 ms | 2.3 ms | −30 % |
| Rebuild: the wire to objects | 6.3 ms | 2.8 ms | −55 % |
| Diff: what the plugin changed | 5.4 ms | 3.4 ms | −38 % |

CPU time (`getrusage`), old and new wire alternating in one process, because this machine was
heavily loaded by other work during all runs (load average 10 to 60): wall-clock times of the shop
moved by more than the changes did. What changed:

- **Per class, once:** which kind of object it is, its properties with their mangled names and
  types (`get_mangled_object_vars` instead of reflection per object), a blank instance to clone,
  and one closure per declaring class that sets all its properties at once.
- **Scalars take a fast path**, without a path array per value; strings are checked for UTF-8 once.
- **References are indexed only when one appears.** Most trees have none.
- **The dry run rebuilds once.** The shop rebuilt the objects for the check and again to apply;
  now it applies the operations to the rebuilt objects and checks those.
- **Two bugs that made calls fail, and so made earlier numbers wrong:** a read the shop answers
  with an internal request read the body of the outer request (`Request::create` without content
  reads `php://input`): every learned configuration read in a storefront POST failed with "The JSON
  payload is malformed". And a criteria association named `prices` was refused as money. Before the
  fix a cart's calls included failing ones; `ZxCartRule` now needs one round instead of two.

**Cart hooks of one app that Shopware runs one after the other are one call** (`cart.bundle`): the
host runs them in order and calculates the amount between them as Shopware would. Only neighbours
in Shopware's own order are bundled, never across a processor of the shop or of another app, and
not when the amount calculation is decorated. In the twelve apps here no two cart processors are
neighbours (the surcharge processors sit between Shopware's delivery processors), so this saves
nothing on this shop yet; it is tested in `zx/buskit/tests/bus.php`.

**A host has workers.** `zx serve --workers=N` (or `ZX_WORKERS`, 4 in the generated Dockerfile)
forks N processes after the plugin is linked, on one listening socket; a supervisor restarts one
that dies. The Dockerfile used `php -S` before, which would have linked the plugin on every request.
Recorded cart calls of `ActOrderSurcharges`, replayed against its host:

| Workers | Clients | Calls per second | Median |
|---|---|---|---|
| 1 | 1 | 134 to 142 | |
| 1 | 8 | 366 to 425 | |
| 1 | 32 | 383 | 78 ms |
| 4 | 8 | 530 to 618 | |
| 4 | 32 | 882 to 1,069 | 23 to 28 ms |

No call missing, no error. Behind a shop the shop is the limit: its PHP-FPM had five children here,
and four host workers gained about 12 % end to end.

**Why not Rust.** Of a host's 2 ms per call, the plugin's code is a tenth; the rest is building the
shop's objects from the wire and diffing them afterwards, and that has to happen in PHP, because the
plugin's PHP works on those objects. A Rust server in front would take the HTTP parsing, which is
the small part, and add a hop. What scales a host is processes (workers, then more containers behind
one URL); what makes a call cheaper is sending less and building less, which is what changed here.

#### Second round: the memory works, and a host scales out

**Every pass of a calculation looked new.** The bus remembers, per request, what a hook answered for
an input, and answers the same input from memory. On an add-to-cart it hit 21 of 246 calls. The
parts the shop sent, dumped pass by pass, said why: from the second pass on, the carts differed in
nothing but `uniqueIdentifier`, a random id a `LineItem` draws in its constructor. Every processor
that adds its own line item (a fee, a discount, a surcharge) draws a new one in every pass, so no
pass was ever the same as the one before. No plugin can depend on the value of a random id, so the
memory's key now leaves it out. A remembered answer that passed the dry run once is not checked again.

One add-to-cart, from the bus log (sums over all calls of the request; this machine ran at a load
average of 50 to 80 during both runs, so the absolute times are higher than in the tables above, and
the ratios are what counts):

| One add-to-cart | Before | Now |
|---|---|---|
| Apps installed / taking part in the cart | 12 / 8 | 13 / 9 (with the [WooCommerce example](#woocommerce-extensions-in-the-same-format)) |
| Bus calls | 82 | 102 |
| of them sent to a host | 75 | 32 |
| Bus time | 2,022 ms | 957 ms |
| in the hosts | 557 ms | 130 ms |
| the plugins' own code | 187 ms | 27 ms |
| the shop's checks (dry run) | 188 ms | 41 ms |
| building trees in the shop | 471 ms | 374 ms |
| bytes sent to hosts | 1.02 MB | 0.43 MB |

The same carts, the same totals: 481.09 for the cart of the earlier rounds, every delivery date as before, orders placed.

**A tree sent once is good for every worker.** The shop sends a large tree once and then only its
hash. The host kept the trees in the worker process that took them. With four workers per host the
next request often reached another worker, which answered `missing`, and the shop sent the tree
again in one more round: 4 to 6 such rounds per four add-to-carts. Now a host keeps the trees in a
store all its workers share (`PartStore`): content-addressed, so nothing is ever overwritten and no
worker locks, and each entry is sealed with an HMAC of the host's `APP_SECRET`, so a shared store
cannot hand a worker a tree the shop never sent. Each worker still keeps the trees it used last in
memory and asks the store on a miss only. Measured again with four workers on every host: no resend
round in four add-to-carts.

| `ZX_PARTS` | Shared by |
|---|---|
| unset | the workers of one host (`var/parts`) |
| `/a/directory` | every node that mounts it |
| `redis://host:port` | every node that reaches the Redis (entries expire after `ZX_PARTS_TTL`, default an hour) |
| `off` | nobody: per worker, as before |

**More nodes for one app.** A host's state is files under `ZX_VAR` (the shops it is registered
with, sessions, tasks, locks) and its parts. Several containers of one host behind one address work
when they share `APP_SECRET`, `ZX_VAR` on a volume with working file locks, and `ZX_PARTS`. The
Redis store is written but not tested (no Redis ran here); the directory store is what the
measurements used.

What would bring it down further, not done yet: building the trees is now the largest share (374 of
957 ms), and a tree of an unchanged object is built again for every hook that gets it; memory keyed
by what a hook reads rather than its whole input; a changed cart sent as a diff against the one the
host has (most of the bytes are a cart sent again with one line changed); a binary wire format
instead of JSON; a host next to the shop instead of across a network.

### WooCommerce extensions in the same format

A WooCommerce extension is a WordPress plugin: a PHP file whose header names it, callbacks put on
hooks with `add_action` and `add_filter`, and calls to WordPress and WooCommerce (`get_option`,
`WC()->cart`, `wc_add_notice`, `$order->update_meta_data`). TRANSCEND reads it the way it reads a
Shopware plugin, without running it, and writes the Shopware plugin that carries it, the bridge:

```
woo extension  ──zx woo──▶  bridge plugin  ──zx host──▶  host + app  ──▶  the shop, through the bus
                             port/wordpress/wp-content/plugins/<slug>/  the extension, byte for byte, where WordPress keeps it
                             port/wordpress/runtime/  a headless WordPress and WooCommerce (zx/wpkit), missing.php: stubs
                             port/woo/<slug>/         port.json: its options, read from its settings arrays, forms and activation
                             port/kit/, port/ports.json  the port contract every platform shares (see below)
                             src/Bridge/              Totals, Check, Quantity, OrderPlaced: the contract's services
                             src/Resources/config/    config.xml from its settings, services.xml
```

**What can run in the shop is read first** (`zx/wpreach.py`). A real extension is mostly code that
never runs in a cart: wp-admin pages, AJAX handlers, templates, a licensing SDK. The reach analysis
starts at the hooks the shop carries, follows calls through functions, methods (by their receiver:
`$this->`, `self::`, `Class::`), `new`, includes and the extension's own `do_action`, and blanks what
WordPress only runs in wp-admin (`if (is_admin()) {...}`, code after `if (!is_admin()) return;`).
What it lacks is counted only in what it reaches; a function or class the extension tests for first
(`function_exists`, `class_exists`, `X::class`) is an optional integration, absent in the shop, and
the extension takes its own other way.

`zx host` takes the extension's folder directly; `zx woo` writes the bridge, to read it. From the
bridge on, nothing is special: the same capability graph, logic graph, host, bus hooks and Lean
document as for any plugin. Where each hook goes:

| The extension hooks | In the shop | What the bridge does |
|---|---|---|
| `woocommerce_before_calculate_totals`, `woocommerce_cart_calculate_fees`, `woocommerce_after_calculate_totals` | a cart processor (bus: `cart.process`) | fires them on a `WC_Cart` over the cart being calculated; each `add_fee()` becomes a line item of type `wc-fee`. A taxable fee is net, as in WooCommerce, and taxed like the cart's goods, in proportion to their rates |
| `woocommerce_check_cart_items`, `woocommerce_update_cart_validation`, `woocommerce_add_to_cart_validation` | a cart validator (bus: `service.tagged`) | the item checks for each line with its quantity, then the cart's; each `wc_add_notice()` is an error of the cart: an error notice blocks the order, with the extension's own text (snippet `checkout.wc-notice`). A `false` without a notice of its own is one |
| `woocommerce_quantity_input_args`, `_min`, `_max`, `_step`, `woocommerce_store_api_product_quantity_*` | a subscriber of `sales_channel.product.loaded` (bus: `event.sync`) | asks them for each product the shop loads; the answer is the product's `minPurchase`, `maxPurchase` and `purchaseSteps`: the storefront's quantity field and the shop's own cart follow it |
| `woocommerce_new_order`, `woocommerce_checkout_order_created`, `woocommerce_checkout_order_processed` | a subscriber of `checkout.order.placed` (webhook) | the host reads the order again through the Admin API and fires them on a `WC_Order`; its meta data and notes are the order's custom field named after the extension (`wc_smart_fees`: `{data, comments}`), written back by `save()` |
| `plugins_loaded`, `init`, `woocommerce_init`, ... | the host, once per worker | fired when the host loads the extension |
| `register_activation_hook` | the host, once per worker | run as WordPress runs it on activation; what it writes (`add_option`, `update_option`) are the extension's defaults |
| `woocommerce_get_settings_*`, `register_setting`, its own settings form | the app's configuration | read, not run: each setting (`checkbox`, `number`, `text`, `select`, ...) becomes a field of `config.xml`, and `get_option()` answers from the shop's configuration, a checkbox as `'yes'`/`'no'`. An option of its own shape (an array its settings page writes) is set by its WordPress name in the field *Further WordPress options (JSON)* |
| hooks the extension fires itself | the host | carried as they are |
| anything else (mails, templates, wp-admin, product price filters, payment and shipping methods, REST) | not carried | named with its file, line and reason; a warning in the report |

The runtime is a headless WordPress: about 450 functions and the classes an extension meets
(`WC_Cart`, `WC_Product`, `WC_Order`, `WC_Customer`, `WC_Session`, `WC_Payment_Gateways`, `WP_Error`,
`WP_User`, ...), answered from the shop's request. A product's id is a number, as WooCommerce's are
(from the shop's UUID), its post meta are its custom fields; the shop's payment methods are the
gateways (`cod` and `bacs` for cash on delivery and prepayment, else the technical name), the
session holds the payment and shipping method the customer chose; WordPress's and WooCommerce's own
options (`active_plugins`, `woocommerce_currency`, `home`, ...) come from the sales channel. No
wp-admin, no network (an HTTP request is a `WP_Error`, as offline), no cron (a scheduled job is noted,
not run), no mail. Every function the extension calls in reached code that the runtime does not
define is named before anything runs (`WOO_RUNTIME_MISSING`, a warning) and defined in
`wordpress/runtime/missing.php` to end the hook with `Zx\Wp\Unsupported` naming it, if it is ever
called: the rest of the extension loads, and the shop goes on as the hook's failure mode says.

**Three extensions from wordpress.org, unchanged**, built with `zx host` from their folders and
installed in the shop above, next to the twelve apps and the test extension below:

| Extension (wordpress.org) | Reached of its code | Carried | In the shop |
|---|---|---|---|
| Minimum Order Amount for WooCommerce 1.6.0 | 33 of 49 functions, 8 of 15 files | `woocommerce_check_cart_items`, its activation, its settings form as 6 fields | one product of 19.99 in the cart: the order is blocked with *"A Minimum of EUR50.00 is required before checking out. Current cart's total: EUR16.80"* (it compares WooCommerce's subtotal, net); its notice on shop pages (`woocommerce_before_main_content`) is a template hook, not carried |
| Min Max Control (Min Max Quantity & Step Control) 8.1.1 | 185 of 309 functions, 26 of 54 files | 7 quantity hooks, 2 item checks, its activation | with its store-wide rule set as JSON (minimum 2, step 2, maximum 12): the product page's quantity field is `min="2" max="12" step="2"`, the Store API's product says the same; 3 in the cart: *"Please enter a valid value. The two nearest valid values are 2 and 4"*; 20: *"Maximum quantity should 12 of "Variant product""* |
| Pay for Payment for WooCommerce 3.0.3 | 1,465 of 2,191 functions, 143 of 332 files (the Freemius SDK and a prefixed PHP-DI included) | `woocommerce_cart_calculate_fees` at priority `PHP_INT_MAX - 1`, `woocommerce_checkout_order_created`, 4 activations | its per-method settings as JSON: cash on delivery 2.00 + 3 % gives the line *"Pay for Payment: cash on delivery"* 4.40 on 79.96 of goods; prepayment −1.50; invoice (not configured) nothing; order 10039 placed with the fee line, total 95.21; its order hook ran and, as in WooCommerce's free version, left the order as it was |

What a call costs, from the shop's bus log (calls that reached the host, median): minimum order
7.3 ms (host 2.1, the extension 0.18), quantity rule on a product load 6.1 ms, Pay for Payment's fee
11.7 ms (host 3.0, the extension 0.46). Most cart calls are not made at all: the bus's memo answers
294 of 406 of the minimum order's. Booting an extension in a worker, its activation included, took
2.8 ms, 3.9 ms and 25 ms outside the shop. Four things were fixed in the runtime on the way, each
found by an extension (`$network_wide` for activation, `WC_Product::get_backorders()`, a product's
price and its maximum before the shop has calculated them).

**Also tested end to end** with an extension written for the test in WooCommerce's own style
(`tests/fixtures/woocommerce/wc-smart-fees`: a small-order fee below a subtotal, a quantity limit
per product, a meta field and a note on each order that paid the fee, a settings section, default
rules written on activation, and a mail hook that is not carried). Built with `zx host`, installed
as the thirteenth app of the shop above, next to the twelve:

| What the customer does | What the extension does, in Shopware |
|---|---|
| One product of 19.99 in the cart (below the threshold of 50) | the line item "Small order fee (free from €50.00)", 5.89: the fee of 4.95 plus 19 % tax, in the Store API and on the storefront's cart page |
| Three of them (59.97) | no fee |
| Eleven of them (limit 10) | the error "You can order at most 10 of Variant product." on the cart page, the order blocked |
| An order with the fee | the order has the fee line, the meta `_wcsf_fee_paid = 4.95` and the note "Small order fee of €4.95 charged." in its order data |

The twelve apps' cart is unchanged with it (481.09). The runtime's own tests run without a shop
(`php zx/wpkit/tests/runtime.php`, 32 checks): hooks by priority with their argument counts, filters,
options and their order (the shop's configuration, its JSON, the activation's defaults, the caller's
default), activation, prices in the request's currency, notices, escaping, sessions and gateways,
offline HTTP, stubs.

What it is not yet: three real extensions ran, and the runtime covers what they and extensions of
their kind call, not WordPress. Its reach analysis over-approximates (a method is followed by its
name where the receiver is not known), so it may count code that never runs; what it lacks there
is a stub, not a fatal error. Not carried: the extension's own settings pages (an option of its own
shape is set as JSON, by its WordPress name; an option whose name is built at run time, like Pay for
Payment's `pay4pay_payment_method_<gateway>`, has to be known by name), translations (`__()`
answers the English msgid), WooCommerce's session beyond one request, `WC_Cart` methods that change
line items (`set_quantity`, `remove_cart_item`), product price filters, templates and their notices,
mails, payment and shipping methods of its own, REST and AJAX endpoints, premium features behind a
license. The order hooks run after the order is placed (a webhook), so they cannot stop it, as
`woocommerce_checkout_order_processed` cannot in WooCommerce either. Statics of the extension live
as long as a worker, not a request. A product's meta are the custom fields the shop loaded with it.

### Magento 2 modules in the same format

A Magento 2 module is PHP wired by XML: `etc/di.xml` (preferences, constructor arguments, virtual
types, plugins that run around, before or after a public method), `etc/events.xml` (observers),
`etc/sales.xml` (totals collectors of the quote), `etc/adminhtml/system.xml` with the defaults of
`etc/config.xml` (its settings). TRANSCEND reads the XML and the PHP without running them, says
where each part can act in a shop, and writes the Shopware plugin that carries it:

```
magento module  ──zx magento──▶  bridge plugin  ──zx host──▶  host + app  ──▶  the shop, through the bus
                                 port/magento/<Vendor_Module>/  the module, byte for byte; port.json: what its XML says
                                 port/magento/runtime/  Magento's object manager, events, config, quote, order, sales rules, tax (zx/mgkit)
                                 port/kit/, port/ports.json  the port contract every platform shares (see below)
                                 src/Bridge/            Totals, Check, OrderPlaced: the contract's services
                                 src/Resources/config/  config.xml from system.xml, services.xml
```

`zx host` takes the module's folder directly (a folder with `registration.php` and `etc/module.xml`,
or a repository with one inside); `zx magento` writes the bridge, to read it. Where each part goes:

| The module has | In the shop | What the bridge does |
|---|---|---|
| totals collectors of `sales.xml`, observers of `sales_quote_collect_totals_before/after` and `sales_quote_address_collect_totals_*` | a cart processor (bus: `cart.process`) | collects a quote built from the cart, its address and items (net and gross, tax, weight, the product's custom fields as attributes); every amount code a collector sets is a line item of type `mg-total`, a change to subtotal, shipping or discount is one too, tax split by the goods' rates. A collector that reaches a class the runtime lacks is skipped and noted, the others run |
| observers of `checkout_submit_before`, `sales_model_service_quote_submit_before` | a cart validator (bus: `service.tagged`) | runs them on the quote; an exception (`LocalizedException` or any other) is an error of the cart with the module's message: the order is blocked |
| plugins on `Magento\Payment\Model\MethodList`, observers of `payment_method_is_active` | the same validator | the shop's payment methods as Magento's (`cashondelivery`, `banktransfer`, `checkmo`, else the technical name); a method the module removes is refused (`payment-method-blocked`) |
| plugins on `Magento\Shipping\Model\Rate\Result` | the same validator | the shop's shipping methods as rates (`carrier_method` from the technical name, the cart's price); a rate the module removes is a refused method (`shipping-method-blocked`) |
| observers of the placed order: `sales_order_place_before/after`, `sales_order_save_after`, `sales_order_save_commit_after`, `sales_model_service_quote_submit_success`, `checkout_submit_all_after`, ... | a subscriber of `checkout.order.placed` (webhook) | the host reads the order and fires them on Magento's order and its quote; what they set on the order and the comments they add are the order's custom field named after the module (`bold_ordercomment`: `{data, comments}`), one per module, so that several modules' webhooks do not write over each other. An exception is too late here and is noted as a comment |
| `system.xml` with `config.xml`'s defaults | the app's configuration | switches, numbers, texts, selects with their options, secrets; a list of payment methods, shipping methods, countries or customer groups selects the shop's own and is read back as Magento's codes; a table (`ArraySerialized`) is JSON. `ScopeConfigInterface` answers from it, any other path from the field *Magento: further configuration* (JSON, path to value), then from `config.xml` |
| `di.xml`: preferences, arguments, virtual types, plugins on its own classes or the runtime's | the host | Magento's object manager: shared instances for one request, generated factories, proxies and extension attributes, around, before and after plugins in `sortOrder` |
| controllers and routes, layouts, templates and UI components, admin pages and ACL, cron, the web API, `db_schema.xml` and setup scripts, catalog price rendering, invoices and credit memos | not carried | named with the reason in the report; a module with nothing else is written as an app of its settings, what it does in Magento listed in `Resources/zx-port.json` |

**The runtime** (`zx/mgkit`, about 5,300 lines of PHP, 170 classes and interfaces) is what modules of
this kind call: the object manager with `di.xml`, the event manager with `events.xml`, the scope
config, stores and currency, customer sessions and groups (0 not logged in, 1 the sales channel's
default group, else the shop's group), quote, addresses, items and products, the totals of
`sales.xml`, payment method lists and shipping rates, orders and their items, cart price rule
conditions, exceptions and phrases. A class a module uses and the runtime does not define is named
before anything runs (`MAGENTO_RUNTIME_MISSING`) and generated as a stand-in that throws
`Zx\Mg\Unsupported` naming it, if it is ever called. No network, no database of Magento's, no
mails, no cron, no Magento tax engine. Every shared object lives for one request, as in Magento.
`php zx/mgkit/tests/runtime.php` runs the fixture without a shop; `zx/mgkit/tests/smoke.php` runs
every place of a bridge on sample carts and orders.

**29 modules from GitHub**, downloaded and not changed, each built with `zx host` and installed in
the lab shop next to the apps above. The modules' PHP was only read on the laptop; it ran in the
lab's host container. 14 have code with a place in the shop and run in a host each:

| Module (licence) | Carried | In the lab shop |
|---|---|---|
| JosephLeedy Custom Fees 1.0.0 (OSL-3.0), 93 PHP files | totals collector, order observers | its fee table as JSON, a fixed handling fee of 2.50 and an eco fee of 3 %: the lines *Handling fee* 2.50 and *Eco fee (3%)* 0.50 (3 % of Magento's net subtotal, 16.80) in the cart and on order 10042, 1.51 on three products. Its tax collector needed Magento's tax calculation and was skipped; since then it taxes its fee: 2.50 net is a line of 2.98 with 19 % ([the port](#one-schema-for-every-platform-the-port)) |
| Mageprince Payment Fee 2.1.9 (GPL-3.0 in composer.json, a vendor licence in the files) | totals collector, order observers | fees per method as JSON: *Payment Fee* 3.50 with cash on delivery, 1.00 with prepayment, none with invoice |
| Mageprince Extra Fee 3.1.0 (same) | totals collector, order observers | *Extra Fee* 10.00 on every cart (its default), 7.50 as configured; on order 10041 |
| SwiftOtter Shipping Surcharge 2.1.1 (no licence) | totals collector, `sales_model_service_quote_submit_success` | the product's custom field `shipping_surcharge` = 1.25: *Shipping Surcharge* 1.25 for one, 3.75 for three; order 10049 with the line 2.50 and `shipping_surcharge: 2.5` written by its order observer |
| LCB Shipping Method Filter 1.0.5 (OSL-3.0) | plugin on `Rate\Result` | Express at most 2 kg: 0.5 kg in the cart, Express offered; 2.5 kg, Express chosen: `shipping-method-blocked` |
| MageKey Customer Restriction 2.1.4 (MIT) | `checkout_submit_before` | e-mail rule *deny* `@example\.com$`: a guest order with such an address is refused with *This action is currently restricted* |
| Bold Order Comment 0.0.1 (MIT), Risecommerce Order Comments 1.0.1 (OSL-3.0), SR Delivery Date 2.0.3 (OSL-3.0) | `sales_model_service_quote_submit_before` | they run on every order and copy fields of Magento's checkout onto it; the shop's checkout did not ask for them, so they arrived empty. Since then Bold's and Risecommerce's field is the customer's comment of the shop's checkout (on the order: `bold_ordercomment: {bold_order_comment: "Please ring twice"}`), and SR's delivery date and comment are checkout fields, custom fields of the order. SR's check only rejects a malformed date |
| Panth Advanced Cart 1.0.18 (MIT), Phpro Sales State Events 1.0.1 (MIT) | order observers | run on every order: Panth copies a note the shop's cart does not have, Phpro dispatches its own events when state or status change; nothing to write |
| C4B Free Product 1.0.0 (OSL-3.0) | `sales_quote_collect_totals_before` | resets gift items before the totals; the gifts come from a cart price rule's action, which was not carried. Since then cart price rules and their actions are: its rule adds the free product, a line of the shop's product at 0 |
| Faonni Shipping Tweaks 2.4.1 (OSL-3.0) | plugin on `Rate\Result` | hides the other rates when a free one exists; the lab has no free shipping method, so nothing to hide |
| Beecom Payment Restriction 0.1.1 (MIT) | plugin on `MethodList` | needs `Beecom\Core`, a package not in the module: its plugin is not loaded and noted; the app installs and does nothing |

15 are admin pages, storefront templates and JavaScript, price display or customer account
behaviour, with no code that has a place in a shop's cart or order: Deploy eCommerce Trojan Order
Prevent, MagePsycho Discount Limit, Magenerds Base Price, Aune Auto Invoice, bitExpert Force Login,
comsolit Rappenrunden, Deved Disable Registration, EcomHouse Free Shipping Goal Bar, Faonni Price,
Lillik Price Decimal, MagePal Custom Shipping Rate and Guest to Customer, MageSuite Shipping Addons,
mediarox Checkout Placeholder, Team23 Restrict Zip Codes. Each is an app of its settings, installed
and active, and its report says what it does in Magento and why that is not carried (for example
a plugin on `PriceCurrency`: the shop rounds and shows prices itself). Since then two of them run
as code: Team23 reads its postcode list from its own XML file and leaves listed postcodes no
shipping and only the payment methods it allows; Deploy eCommerce checks the body of Magento's
REST checkout call, which the runtime now gives the address plugins, and refuses an address with
template code (*This request is not permitted.*).

What a call costs, from the shop's bus log (calls that reached the host, median): 5.9 to 11.4 ms
per call, of it 2.3 to 2.7 ms in the host and 0.2 to 0.6 ms in the module's own PHP; of 1,550 to
1,790 bus calls per module, 76 to 84 % were answered by the bus's memo and never made. Five things were
fixed on the way, each found by a module: Shopware reads a configuration default that looks like
JSON as JSON (a table's default is left to `config.xml`), two settings of one module with the same
field id (MageKey: the key is the shortest unique path), two hosts given one port by the lab, the
order webhooks of several Magento apps writing over each other's custom field, and a product's
custom fields, which the shop keeps in a stored cart only for its rules: a module that reads product
attributes gets them from the product repository, cached five minutes per product.

**Since then** (each through the [port](#one-schema-for-every-platform-the-port), so for WooCommerce
the same): **cart price rules with their actions.** Magento keeps a merchant's rules in its database;
here they are the field *Magento: cart price rules* (JSON, Magento's `salesrule` columns with the
rule editor's condition tree) of the module that adds an action (`discountRules` of
`CalculatorFactory`, validators of `Validator\Pool`). `by_percent`, `by_fixed` and `cart_fixed` are
built in; a module's own action runs as in Magento, C4B's free product among them: its gift is a
line of the shop's product of that number at 0. **A tax calculation**: `TaxCalculationInterface`
and `CommonTaxCollector` for collectors that tax their own amounts (JosephLeedy's fee tax): the
rate of a tax class is the setting `zx/tax/class/<id>`, else the rate of the cart's goods.
**Checkout fields**: an attribute a module adds to the quote and order (`db_schema.xml`, setup
scripts) is either the customer's comment of the shop's checkout (Bold, Risecommerce) or a custom
field of the order (SR's delivery date). **A module's own XML configuration** (`Config\Data` with
its reader, Team23's list of postcodes). **Magento's REST checkout call** for plugins on the
address services: they run in the area `webapi_rest` with the call's body (addresses, e-mail,
payment), as Deploy eCommerce expects; an HTTP error they throw blocks the order.

What it is not yet: 29 modules ran, and the runtime covers what they and modules of their kind
call, not Magento. Not carried: Magento's tax engine with its rules, zones and rates (a tax class
has one rate, as above), the shop's checkout asking for a module's field (the field is the
order's custom field; the storefront has no input for it), stock for a gift, invoices, credit
memos and shipments, admin pages, layouts, templates and UI components, cron, the web API, the
module's own tables and EAV attributes (a product attribute is the product's custom field of the
same name). Six modules name a vendor core package that is not in them. A module's settings are
set in the shop; a table of rows as JSON. Order observers run after the order is placed and cannot
stop it, as in WooCommerce.

### One schema for every platform: the port

WooCommerce and Magento are two platforms; the next is meant to be a third adapter, not a third
bridge. Every carried extension is described in **one schema** (`transcend.port/1`, `zx/port.py`)
and runs against **one contract** (`zx/portkit`), whatever it was written for:

```
zx describe <any extension>         the descriptor: platform, id, places, hooks, settings,
                                    checkout fields, what is not carried and why
zx bundle <a> <b> <c> -o out        extensions of any platforms as one Shopware plugin:
                                    one runtime per platform, one host, one app
```

**The places** are the shop's, named once: `cart.totals` (lines of the cart), `cart.check`
(errors that block the order), `cart.payment` and `cart.shipping` (methods a cart refuses),
`product.quantity` (minimum, maximum, steps), `order.placed` (data and notes on the order),
`checkout.fields` (values the order carries), `settings`. A WooCommerce fee and a Magento totals
collector are both `cart.totals`; `woocommerce_check_cart_items` and `checkout_submit_before` are
both `cart.check`. A Shopware plugin or app is described in the same schema from its capability
graph (`zx describe` on a Shopware plugin), with the places only Shopware has (`storefront.route`,
`storefront.template`, `admin`, `api`, `flow.action`, ...) named as such.

**The contract.** A platform's runtime implements `Zx\Port\Platform`: `cart()`, `check()`,
`product()`, `order()`, each taking one neutral request (the shop's cart, customer, addresses,
methods, totals, the order's checkout fields; built by `Zx\Port\Shop`) and answering one neutral
result (lines with a net amount and a tax of `goods`, `none` or a rate; messages; the methods left;
purchase limits; data per extension for the order). The Shopware side (`Zx\Port\Bridge`: Totals,
Check, Quantity, OrderPlaced) is the same for every platform. Adding a platform is an adapter in
`zx/platforms.py` (`detect`, `descriptor`, `extension`, `kit`) and a runtime of its API that
implements `Platform`; neither the bridge nor the bus changes. What the contract carries is
checked without a shop: `php zx/portkit/tests/ports.php <plugin> <settings.json>` runs every
platform of a bundle on a small and a large cart.

**A bundle** is one plugin and one host for many extensions, of one platform or several. Each
extension keeps its own settings, prefixed in the app's configuration (`x1…`, `x2…`), and a switch
of its own (`x1Active`): switched off, its code takes no part, the others' does. Each writes its
own order data (a custom field of the order named after it, `{data, comments}`); checkout fields are custom fields
`zx_checkout_<plugin>__<key>` of the set `zx_checkout_<plugin>`, created when the app is installed.

**Idle hosts.** `zx serve --idle=S` (or `ZX_IDLE=S`) links the host on the first request and ends its
workers after S seconds without one; the next request links again (about 0.2 to 0.5 s). A lab
installs with it when `ZX_LAB_IDLE` is set. With a bundle, one listening process stands in for
many extensions, and none uses memory while no shop asks.

**A product's custom fields** reach every runtime the same way (`attributes` of an item): the
shop's stored cart keeps them only for its rules, so the contract reads them from the product
repository, cached per product.

**In the lab**: `python3 tools/port_lab.py <extensions...> --name X --settings s.json --order` builds
the bundle, installs it with its host, sets each extension's settings (a Magento path is mapped to
its field), fills carts through the Store API and places an order, and prints one JSON line per
step. The extensions' code runs only in the host container.

What the lab showed (10 Dec 2026, a Shopware 6.7.16 lab shop with other apps installed):

| Bundle | What ran | Result in the shop |
| --- | --- | --- |
| 7 downloaded Magento modules as one plugin (`x1` to `x7`) | Bold, Risecommerce, SR Delivery Date, C4B Free Product, JosephLeedy Custom Fees, Team23 Restrict Zip Codes, DeployEcommerce Trojan Order Prevent | installed and active, one host; at 6 items (over 100) C4B's rule adds the gift, a line of the shop's product at 0; JosephLeedy's handling fee 2.50 net is a line of 2.98 with 19 % tax; the order carries the customer's comment in Bold's and Risecommerce's order data and SR's delivery date and comment as checkout fields |
| the same, through the contract in the host container | Team23 with its own `restrict_zip_codes.xml` | postcode 26465 (on its list): no shipping method, and of the payment methods only paid in advance (Magento's bank transfer, as set); postcode 48624: everything |
| WooCommerce and Magento in one plugin | wc-smart-fees, Acme_MinimumOrder, Acme_GiftRule (the test fixtures) | the WooCommerce fee, the Magento collector's surcharge and the rule's 10 % in one cart; at 6 items the rule's gift and gift wrap; the WooCommerce extension's order hook sees the other extensions' charges as fees and their discounts as discounts |

The lab found these, each fixed and covered by a test where it could be: setting names Shopware's
`config.xsd` refuses (`x1_active`, now `x1Active`), a bundle taken for a Magento module, hooks of
methods a bridge class inherits, three missing rights (`product:read`,
`shipping_method_price:read`, `order:update`), calls to `parent::` not followed, a gift line the
bus refused as a good, Magento constants and classes the modules use (`CartItemInterface`, the
rule `Validator`, `Config\Data`, `Module\Dir`, `BooleanUtils`, `array_first`), a fee's tax not
attributed to its line and a rate of 19.2 instead of 19, the address of shipping rates without its
country, and a WooCommerce order that counted another platform's discount as a fee. One module
still notes a failure: JosephLeedy's discount on fees reads `Discount::COLLECTOR_TYPE_CODE`, a
constant of Magento's own discount collector, which is not carried; its fees are not affected.
SR's own order data stays empty in the lab: the shop's checkout has no input for its field, so
the lab writes the field after the order.

The lab also showed why idle hosts matter: twelve hosts of earlier runs with four workers each
filled the host container's memory (5.2 GB, swap full) and slowed the shop's console to minutes;
with one worker each, all hosts together need 1.25 GB.

What "complete" can and cannot mean here: a platform is not its API. What a runtime offers is what
the extensions of its kind call, read from them and tested on them; a class or function it lacks
is named before anything runs and fails where it is called, and every extension's descriptor lists
what of it is not carried (`notCarried`), with the reason. Templates, admin pages, a platform's own
database and its checkout UI stay with the platform.

### What the shop can rely on

- **No foreign code in the shop's process.** The shop builds only data objects (`Struct`) from what
  a host sends; a class it does not have becomes a stand-in without behavior.
- **Every change is checked before it is applied.** Ids, versions and the context are never
  changed by an app; prices and amounts only by a hook registered for money (the logic graph sets
  that when the plugin writes money); everything else only at the places of the hook's kind. A cart
  change is first applied to copies, where the invariants of a cart must hold (no product line item
  touched, discounts take off no more than the goods are worth, taxes add up, total at or above 0;
  besides discounts, only line items of the types the plugin brings, never as goods).
- **Reads go through the app's rights.** A hook that reads entities or configuration is answered by
  the shop as the app: the ACL of its integration applies, inside the request.
- **A host that is down does not take the shop down.** Pages, listings and the API go on as if the
  plugin were not installed. Where the plugin decides about money, ordering pauses until its host
  answers again; carts carry a blocking error meanwhile. After a host failed to answer, its hooks
  are skipped for 5 s, so that requests do not each wait for it; then one request tries again.
- **Every call has a hard budget**: the hook's `budgetMs` per round, three times that for all rounds
  together, at most 8 MB per message. The budget is the host's time: what the shop does to answer a
  round (the inner order persister of a decorator, 620 ms on a cold shop) moves the deadline on, and a
  host that answered within its budget is not marked down for a timeout the shop caused.
- **Installing the app installs its hooks**; deactivating it switches them off without a container
  rebuild, removing it removes them. Each `zx host` build is a higher app version
  (`1.2.3.<minutes since 2026>`), so `app:refresh` takes new permissions and hooks.
- **The administration loads the plugin's built JavaScript**, as it would with the plugin installed:
  that is code of the vendor in the merchant's browser, not in the shop's PHP process.
- **Only what the plugin reads crosses.** Large objects outside the places a hook reads are sent as
  placeholders and filled when the plugin's code touches them; the places are learned per hook.
- **Everything is measured.** Every bus call is logged with time, rounds, reads, bytes and the
  outcome (`bin/console zx:bus:stats`).

### Reviewing an extension: findings, statements, carts

Running an extension outside the shop says nothing about whether its code is safe. `zx audit` reads
each package (without running it) for the mistakes that turn into security holes, writes each one
down with its line, the reason and the fix, and adds four statements to the Lean document that hold
only when there is nothing against them. `zx carts` fills generated carts in a running shop with all
its extensions active and checks rules every cart has to keep. `zx studio` puts both on one page.

```bash
python3 -m zx audit path/to/Plugin path/to/woo-extension.zip -o review --kernel
python3 -m zx carts --shop http://localhost:8000 --key <sales channel access key> -n 30 --kernel -o review
python3 -m zx studio review -o review/review.html          # --redact for a page to publish
```

| Rule | What counts | Severity |
|---|---|---|
| SQL from input | request input (`$_GET`, a `Request`, a `RequestDataBag`, a route placeholder, a WordPress REST request) that reaches a DBAL call, `$wpdb` or a query builder's `where`/`orderBy` without a parameter, a cast, a typed getter (`getInt`), a `match` with literal arms or an allow-list check that ends the request | high |
| Code, commands, files | input that reaches `unserialize`, `eval`, a shell, `call_user_func`, a file function or `include`; `unserialize` without `allowed_classes` at all | high; low |
| Output and redirects | input written into a `Response`, `echo`, `printf` without escaping; a redirect to an address from the request; Twig `{{ …\|raw }}` of request or customer data, of other data, `autoescape false` | high, medium; high, low |
| Access control | an Admin API route without `_acl` (writing: medium, reading or only the caller's own data: low); a WordPress AJAX, `admin_post` or REST handler that changes data without a nonce or capability check; a key in the package | medium, low |

The input is followed through assignments, `foreach`, `preg_match` and `parse_str` and into the
extension's own functions and methods (call targets from `$this`, typed properties and parameters),
until a sanitizer ends it. A function that hands its parameter back passes the input on; a lookup by
id (`getPaymentByTransactionId($transactionId)`) does not, nor does a service or an API call. Code of
other vendors in the package (`vendor/`, Freemius) and minified files are skipped. For a WooCommerce
extension each finding says whether a storefront request reaches it in the shop: an admin page or
an AJAX handler is a finding for the extension in WordPress, not for TRANSCEND.

The statements in the Lean document, next to the ten of the migration:

```lean
def zxSqlFindings : List String := []          -- file:line of every high or medium finding of the rule
theorem no_sql_from_input : zxSqlFindings = [] := by rfl
theorem no_code_or_paths_from_input : zxCodeFindings = [] := by rfl
theorem no_unescaped_input_in_output : zxOutputFindings = [] := by rfl
theorem access_is_checked : zxAccessFindings = [] := by sorry    -- open: a list with entries is not []
```

**On the 56 extensions of this page** (50 Shopware plugins, three wordpress.org extensions, three
fixtures): 3,478 PHP files, 14,950 functions, 787 SQL calls, 441 templates and 252 Admin API routes
read in a few minutes. 47 of the 56 have all four statements proved; Lean 4.35 accepted all 56
documents. The findings at high and medium, the first three rows read line by line against the code,
the routes by sample:

| Findings | Count | Checked |
|---|---|---|
| SQL from request input | 2 (one plugin) | real: request fields in an `ORDER BY` and a `WHERE` of an Admin API route |
| URL from a request header fetched by the server | 1 | real: any HTTPS address, inside the network as well, when a configuration is set |
| Redirect to an address from the request | 2 (one plugin) | real: a finish and an error address taken from the request |
| Admin API route without `_acl` that writes | 45 (eight plugins) | checked by sample, no `_acl` and no privilege check in the method: any administration user or integration may call them; whether a role should be refused is the vendor's call |

These go to their vendors first: which plugins they are in is not on this page, and the published
review page (`--redact`) leaves out the nine extensions with a finding at high or medium. At low: 72 Twig
`|raw` of data that is not the customer's (CMS and configuration texts), 48 reading or per-user
Admin API routes without `_acl`, 4 `unserialize` without `allowed_classes`. On the way there the
review was made to stop at what turned out to be wrong on these plugins: an ACL given as a constant,
the result of a service read as input, a header that only names the referer, the whole request
passed to a function that only takes an id from it, a webhook route that authenticates itself.

The generated carts in the test shop with sixteen extensions active as apps (four WooCommerce
extensions among them, three from wordpress.org, and the closed-source plugin): of 30 carts, 26
were filled (four drew a product with variants, which no cart takes; the generator skips those
now), each read twice and switched through the three payment methods and back. All kept the six
rules: every call answered and none with 5xx, position price the sum of the lines, total the
position price plus shipping, nothing below zero, a second read changes nothing, the payment round
trip leaves the first total. The extensions added a fee per payment method, a logistic surcharge, a
cash-on-delivery fee, a discount from 100 and a small-order fee as their own line items;
`carts_keep_invariants` is proved by `rfl`. A cart read took 3.4 s at the median on this laptop
with sixteen apps on one host. A second run stopped at cart 30 when the shop's Docker stopped
answering (also the storefront); a call without an answer now counts against the first rule
instead of ending the run.

[The review page](https://sthamann.github.io/shopware-transcend/review.html) is the page for
people: a list of the extensions with their status, and for each what it does (in the words of its
capabilities: checkout, storefront, routes, events, data), its findings with filter, code, reason,
fix and the way the input took, its statements as proved or open, and its settings as the
administration shows them. The page is one HTML file with its data inside; LeanUI Studio stays the
expert view of the same document.

### TRANSCEND Studio: the workbench

`zx studio` with no folder starts the workbench on this machine (Python's standard library, no
build step, it answers only `127.0.0.1` and pages of its own origin):

```bash
ZX_LIBRARY=~/plugins:~/woo-extensions python3 -m zx studio --open      # http://127.0.0.1:8740/
```

The library on the left lists the repository's fixtures, the folders in `ZX_LIBRARY` and what was
uploaded. A ZIP dropped on it is unpacked into `zx-out/studio/uploads`; its paths are checked and
nothing in it runs until it is installed. Each extension then goes through nine stages, each a tab:

| Stage | What it shows |
|---|---|
| Source | the platform adapter that read it, files by language, every file readable, and the files the adapter added (for WooCommerce: the bridge with the WordPress runtime) |
| Graph | the capability graph: every node by where it runs (declarative, sandbox, host, native, carried), the plan's verdict as its colour, edges to what it uses inside the package and in Shopware; a click shows configuration, effects, dependencies and files |
| Communication | who talks to whom, in six lanes: what fires in the shop, the way it takes (a ZxBus hook with priority, failure mode and budget, or a webhook, a message, a route through the context gateway), the plugin's handler in the host, what it reads, what it returns (a price it sets in red) and what it sends elsewhere (events, HTTP); a click follows a box upstream and downstream |
| Sandbox core | the shop side (ZxBus, the app with its manifest, privileges, ticket entity) and the host side (the plugin's PHP unchanged, the runtime, built assets, its own database), the bus hooks, the storefront routes, the plan per capability, diagnostics, the schema check and the manifest |
| Lean | every theorem, proved or open, the Lean module, and a button that has the Lean kernel check it |
| Review | what the extension does, every finding with code, reason and fix |
| Simulation | one bus call of a hook as a sequence diagram, played step by step: the tree the bus builds, the calls answered from memory, the request with what it carries (a part the host has seen is sent as its hash), the runtime, the plugin's method, the diff, the answer, the check, the changes the shop applies. Where the lab shop logged calls of the app, every step carries the median of those calls; "Run a cart through the shop" makes one and shows every bus call it caused |
| Shop | one-click install into the lab shop, apps switched on and off, and load profiles (storefront, Store API cart, storefront checkout, Store API reads, mixed) with visitors and rounds: every request and every bus call appears as it happens, then medians and p95 per request, per app and hook calls, time and bytes; with a baseline, the same run again with the app switched off |
| Port | the extension's settings, admin pages, storefront places and line item types in the neutral model, side by side as the source platform declares them, as the Shopware administration shows them, and as Veyndo settings; the `config.xml` and the Veyndo package |

The pipeline runs in a second or two for most packages (SwagPayPal, 1,087 host files: six seconds)
and is cached per package digest. Install, profiles and the cart button need the lab of this
repository: Docker with a shop container and a host container (`ZX_SHOP_CONTAINER`,
`ZX_HOST_CONTAINER`, `ZX_SHOP_URL`, `ZX_SHOP_HOST`; defaults `zx-shop`, `zx-capsule`,
`http://localhost:8180`, `localhost`). `zx/deploy.py` does what "From a plugin to a running app"
does by hand: `zx host`, the host copied into the host container with its own database and port (a
host that runs already keeps its port and its `var/`), the plugin's own Composer packages, `zx link`,
`zx serve`, the app into `custom/apps`, `app:install --activate`.

**Other shop systems.** `zx/platforms.py` is the one place a shop system plugs in. An adapter
recognises a package, reads its surfaces into the neutral model of `zx/surfaces.py`, and turns it
into what Shopware reads: the plugin itself, a bridge plugin with a runtime of the platform's API
(WooCommerce, Magento 2), or an app made from its surfaces when none of its code has a place in a
shop. The Magento 2 adapter reads `etc/adminhtml/system.xml` with the defaults of `etc/config.xml`
and `etc/adminhtml/menu.xml`: a yes/no select becomes a switch, a `validate-number` field a number,
an `obscure` field a password, a select its options, a source model of payment methods, countries
or customer groups a select of the shop's own, a table JSON. Its Source tab lists the files the
bridge adds (the runtime, `mg-config.json`, `src/Bridge/`), its Graph tab the module as one carried
node, and "Install" builds the host and the app ([Magento 2 modules](#magento-2-modules-in-the-same-format)).

**The published Studio.** [TRANSCEND Studio](https://sthamann.github.io/shopware-transcend/studio/)
is the same page, read-only, as static files (`zx studio --export docs/studio`): 73 extensions with
every stage computed (38 Shopware plugins, 24 Magento 2 modules, the three WooCommerce extensions
from wordpress.org, eight examples), the Lean kernel's verdict for each, simulations from the
documents. Install, load profiles, uploads and agents need the lab and are switched off there. Seven
plugins with a finding at high or medium are left out until their vendors are told; of the Magento
modules, the five whose licence is proprietary, missing or contradictory are not published.

**Agents.** On a finding or an open obligation, "Verify with an agent" has Claude check it against the
code (`zx/agents.py`): with the Anthropic SDK installed and signed in (`ant auth login` or
`ANTHROPIC_API_KEY`), one request with the code around the place and a JSON verdict
(`claude-opus-5-5`, structured output); otherwise with Claude Code (`claude -p`) started in the
extension's folder with read-only tools, so it reads the code itself. The verdict (confirmed,
refuted, uncertain), its evidence and a suggested fix are shown as the agent's opinion next to the
item; nothing is changed by it. `ZX_AGENT=off` switches it off. Every run costs tokens and starts
only on a click.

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
TRANSCEND guarantees three things instead:

1. **Total.** Every package decompiles. A file the decompiler cannot read lowers that file's
   fidelity; it never stops the run.
2. **Lossless.** Compiling an unmodified graph returns the source package byte for byte.
3. **Checked.** A lifted file is regenerated from the model during decompilation and compared with
   the original. If the two differ, the file falls back to carried bytes and a finding is recorded.

On top of that, the Lean document states what a finished migration to an app has to satisfy, as
theorems. Migration becomes a list of open proof obligations that a person or an agent closes one
by one.

## The Lean document

### What Lean is for

Lean answers one question, with a proof instead of an opinion: **is this app finished, and may it
run in the cloud?** Every run of `zx host`, `zx lean`, `zx recompile` and `zx apply` writes the plugin
as a Lean 4 file: each capability one definition (what it is, where it runs, what was decided for it,
which events it listens to, which privileges it needs and grants), and ten theorems about them. A
stock Lean 4 checks the file without any library: 0.6 s for the information bar, 5 s for the 32,800
lines of the closed-source plugin's document (Lean 4.35, M-series Mac).

What that brings:

- **A status nobody can talk up.** "Done" is a theorem that holds, not a ticket that was closed.
  What is still open is a list of named capabilities, so a person or an agent knows what is left.
- **A contract an agent cannot fake.** Marking a capability as done without doing the work makes
  another theorem false (below); Lean computes the statements from the document.
- **One checked view across tools.** The same document is the LeanUI Studio graph, the input of
  `zx apply` and the record of every migration decision.

What it does not do: it does not prove that two pieces of PHP behave the same (the cart, page and
order comparisons do that), and it is not in the request path. Shop, host and customers never load it.

Two commands write a document, for two questions:

| Command | The target it states | The question it answers |
|---|---|---|
| `zx host` | the app together with its host: a capability whose handlers the bus or the host reaches is placed `remote` (`ZxVerdict.vRemote`) | is the app finished as it runs today? |
| `zx lean`, `zx recompile` | the app without PHP: every PHP capability is work to port | what is left to drop the host? |

For the information bar the first is 10 of 10, the second has `migration_is_complete` open with nine
capabilities to port (three subscribers, two Admin API controllers, three data migrations, its admin
module). For the plugins tested here, `zx host` gives, each document checked with Lean 4.35:

| Plugin | Proved | Open, by name |
|---|---|---|
| ActInformationBar, ActOrderSurcharges, AreanetMinimumOrderValue, FroshPlatformHtmlMinify, AreanetBetterDeliveryTime, ZxCartRule, ZxShowcase | 10 / 10 | nothing |
| FroshPlatformShareBasket | 9 / 10 | `migration_is_complete`: three entity extensions of core entities (customer, product, sales channel); its administration, in the package as source only |
| FroshAltchaCaptcha | 9 / 10 | `migration_is_complete`: its administration (an override of `sw-settings-captcha-select-v2`), source only |
| FroshProductCompare | 8 / 10 | an entity extension of cross-selling; its administration (overrides of three product-detail components), source only; `everything_is_understood`: one folder not read |
| JeboehmAccessProtection | 8 / 10 | `everything_is_understood`, `migration_is_complete`: one folder not read |
| the closed-source plugin | 8 / 10 | 1,356 capabilities run in the host, its administration overrides included; open: one subscriber whose event name is only known at runtime, eight folders not read (examples, videos, hardware, part of `src`) |

A capability counts as reached when every handler of its class is: through a bus hook in the request
(event, cart, decorator, route, Twig, tagged service, rule), by the host itself (scheduled tasks,
commands, what the logic graph places in the host, such as a decorator of the plugin's own service),
or as a webhook. A migration runs in the host's database; a built administration bundle is loaded by
the shop's administration from the host, overrides included (one shipped as source only is built with
`tools/build_plugin_js.sh` first). Which handler a hook reaches is the logic graph's judgement; Lean makes
sure that nothing is left out and that the events and privileges add up.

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
| `no_event_is_lost` | Every event a source capability subscribes to is a webhook of the target, an internal event, or an event its handler receives in the PHP host (`zxHostEvents`, empty without a host), unless the capability is deferred (manual, blocked, dropped). |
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
  zxAll (zxKeepsEvents (zxHooked ++ zxInternalEvents ++ zxHostEvents)) zxSource = true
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

[LeanUI Studio](https://wieslawsoltes.github.io/LeanUI/) is an open-source IDE that runs in the
browser, Lean 4 included (WebAssembly, nothing to install). A `.leanui.json` opens there with
*Export ▸ Load Module Graph*; *Export ▸ Save Module Graph* writes the edited document back.

![The minimum order value plugin in LeanUI Studio: layer tree, design canvas with a selected field, inspector and live preview](docs/studio-edit.jpg)

A real edit, on the minimum order value plugin from [the plugins it was not built for](#tested-on-plugins-it-was-not-built-for):

1. `zx decompile Plugin -o p.zx` and `zx lean p.zx -o .` write the document (83 nodes).
2. In the Studio's Design view the layer tree shows the *Administration* card with its three fields,
   the storefront block and the snippets. Selecting `cfg_card_minimumOrderValue` and setting its text
   in the inspector to *Minimum order value (gross, EUR)* changes the canvas and the live preview at
   once. The saved document differs in that one node.
3. `zx apply p.zx edited.leanui.json -o out` reports
   `target config.card:card set input-field.0.label.default Minimum order value (gross, EUR)`, writes
   `config.xml` of the app with the new label (the German label stays), checks it against Shopware's
   schema and evaluates the obligations again. The plugin package stays byte-identical: the edit is
   work on the app and is kept in the bundle.

![The information bar plugin in the Design view: data, storefront, administration, automation](docs/studio-infobar.jpg)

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

## What TRANSCEND knows about Shopware

TRANSCEND does not carry its own idea of the app system. `zx/shopware/versions/<version>/` holds two things
taken from a Shopware checkout of that version:

- **Shopware's XML schemas** (`xsd/`, MIT, licence included): `manifest`, `custom-fields`, `entities`,
  `admin-ui`, `flow`, `cms`, `mcp`, `config`. Where `xmllint` is installed, every package TRANSCEND reads or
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
entities declared with attributes (`#[Entity('name')]` on the entity class, `#[Field]`, `#[ForeignKey]`,
`#[ManyToOne]` and the like on its properties), which read as the same fields a definition class lists,
entity extensions, migrations with the tables they touch, scheduled tasks, decorators, cart
processors, payment handlers, flow actions, rules, Twig extensions, CMS resolvers, commands, message
handlers. Administration bundles are scanned for modules, component overrides and CMS elements.

PHP is read by a structural scanner (`zx/phpscan.py`), not executed. An event name built at runtime
is reported as unresolved, never guessed. A class constant is followed to its value where that takes
no running: a literal, another constant (`self::A`, one a parent class or an interface declares), and
strings joined with a dot (`'core.captcha.' . self::NAME . '.config'`). Anything else stays unknown.
Route defaults written with Shopware's constants
(`PlatformRequest::ATTRIBUTE_ROUTE_SCOPE => [StorefrontRouteScope::ID]`) read as the strings they stand for.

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
| `constant('Plugin\\Class::NAME')` in a template | The value, read from the plugin's PHP: a string, a number, also through a class that inherits the constant. A constant that cannot be read makes the template `manual`. |
| A field of `config.xml` drawn by a component Shopware does not allow apps (the plugin's own administration component, or one of Shopware's outside the short list) | Shopware refuses an app that names one. `sw-switch-field` and its kind become the input field that equals them; a component that picks an entity of the shop becomes `sw-entity-single-select`; a component whose fields hold a plain value becomes an input field of that value's type, and one with a label and no default a text field, so the merchant types what the component let them pick; a component without a label (an info box, a test button), one with elements of its own, or one whose default is a list leaves the page. A card with nothing left goes, and a page with no card is not written. The card is `partial` and the plan names every field. The PHP still reads all of them: the host answers a setting the shop never stored with the default of the plugin's own `config.xml`, read with Shopware's `ConfigReader`. |
| `<componentName>` inside an `<input-field>`, a comment between the cards of `config.xml` | Both end an installation: the first is a component by another spelling, the second makes Shopware's reader fail with a `TypeError`. The field keeps its type, the comment goes. |
| A definition that lists `id`, `created_at` or `updated_at` as fields of its own, or one column twice | Shopware adds those three columns to every custom entity, and the installation ends in the database with "column already exists". They are left to Shopware; a column is declared once. |
| A subscriber on `state_enter.order_transaction.state.paid` | The webhook, and `order:read`: Shopware demands it for every state event of an order. A state machine of another extension (`state_enter.order_return...`) has no such event, and the handler is reported instead of declared. |
| `"description": {"de_DE": ...}` in `composer.json` | `lang="de-DE"`; a key that is no language code is left out. |
| `path('plugin.route', {...})` in a template | `path('frontend.script_endpoint', ({...})\|merge({'hook': ...}))`: the one route an app can add to. A script in `Resources/scripts/storefront-<hook>/` stands in for the controller. It names the route, the PHP method it was, and answers 501 until it is written. |

## App backend

```bash
python3 -m zx backend path/to/Extension.zip -o zx-out
cd zx-out/<Name>.backend && python3 selftest.py
APP_SECRET=... APP_URL=https://my-backend.example python3 server.py
```

For every URL an app declares, TRANSCEND writes one function into `handlers.py` and a server that speaks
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
backend is reachable at; TRANSCEND then also writes the app with every backend URL moved there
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
| `shop` | A service of Shopware that no remote class stands in for: a relay that runs the method in the shop, for the app ([Services of the shop](#services-of-the-shop)). |
| `trap` | A generated subclass whose every method raises `Unlinked` and names itself. The service is built; the call fails, where it is made. Left for what is neither Shopware's nor answerable (the kernel, a raw connection without `ZX_DATABASE_URL`). |

| Shopware service | Remote variant |
|---|---|
| `EntityRepository`, `<entity>.repository` | Admin API search and sync. Criteria are converted by Shopware's own converter; rows become the plugin's entity classes again. |
| `SalesChannelRepository` | Store API, as the customer of the request. |
| `EntityWriterInterface` | The same sync API. |
| `CartService` | Store API cart routes, with the customer's context token. |
| `SystemConfigService` | `/api/_action/system-config`. A setting of the plugin the shop holds no value for is answered with the default of the plugin's `config.xml`. |
| `StateMachineRegistry` | `/api/_action/state-machine/...`; with it Shopware's `OrderTransactionStateHandler` is a `copy`. |
| `RouterInterface` | The plugin's storefront routes as script URLs, Shopware's routes from the symbol table, API routes at the host. |
| `Environment` (Twig) | Notes template and variables; the shop renders. |
| `DefinitionInstanceRegistry`, entity definitions | The plugin's definitions and Shopware's 220, compiled. An entity declared with attributes gets its definition, its mapping and its translation from Shopware's `AttributeEntityCompiler`, and the services `<entity>.definition` and `<entity>.repository`. |
| `cache.app`, `cache.object`, any `cache.*` pool, a pool the plugin sets up under `framework.cache.pools`, `CacheInterface`, `TagAwareCacheInterface` | `Remote\Cache`: a tag-aware pool on the host's disk, one per name and shop. What a plugin keeps between two requests (a WebAuthn challenge, a geocoding result) is there for the second. |
| `lock.factory`, `LockFactory` | Locks between the processes of this host (`flock`), not between host and shop. |
| `Doctrine\DBAL\Connection` | With `ZX_DATABASE_URL`: the host's own MySQL, which mirrors the tables a statement names (below). Without: a trap. |
| `MailSender` (`AbstractMailSender`) | The shop's mail API (`_action/mail-template/send`), with the message's subject and bodies as they are. A decorator of the plugin wraps it (below). |
| `<bundle>.filesystem.private`, `.temp` | A directory per shop under `ZX_FILES` (default `var/files`), as a Flysystem filesystem. |
| `TranslatorInterface` | The plugin's own snippets, in the language of the call's sales channel context, else en-GB; a key the plugin does not bring is returned as the key, for the shop to translate where it shows it. |
| A service of Shopware that another part of Shopware decorates (`RequestTransformerInterface`, which the storefront decorates) | Not copied: the shop runs it, as the app (`ShopServices`). A copy would be the undecorated one. |
| `EventDispatcherInterface`, `MessageBusInterface`, logger, cache, clock, HTTP client, validator, request stack | Local. |
| `http_kernel` | The plugin's routes run in the host; any other path goes to the shop's Admin API as the app. |
| `services_resetter` | Resets the host's own request state. |
| `shopware.filesystem.*`, `FilesystemOperator` | A local Flysystem per name in the host's `var/files/`. |

The rest of what a container needs comes from the plugin and from Shopware's files: a service made by a
factory takes what the factory gives it; an argument named in `bind` and an alias to a service of the
shop get an answer like any other; a service of the shop asked for by its id
(`shopware.api.authorization_server`) is a relay of the class Shopware's own service files give it; the
plugin's compiler passes run on the host's container, so a pass that builds services from tags (a chain
per payment method) builds them here, and one that reaches for a service only the shop has is noted and
skipped. A bundle configured in an XML service file (`<monolog:config>`) is found by its XML namespace.
A class swept up by a resource glob that nothing reachable asks for (a DTO, a message) is no service
and is not reported, as Symfony drops it.

Two things `link` says in plain words instead of a stack trace: a class the plugin needs that this
Shopware does not have (`Shopware 6.7.16.2, which this host runs with, has no
...\AsynchronousPaymentHandlerInterface: the plugin is written for another version`), and a class PHP
refuses to declare at all (a method signature that no longer fits its parent). A shop of that version
could not load such a plugin either.

A plugin's tables are custom entities in the shop, with other property names than the plugin's
definition gives (`customEntityFroshShareBasketLineItemsId` for `shareBasketId`). `SchemaLink` reads
the shop's entity schema and maps criteria, payloads and rows in both directions. Three things the
shop cannot do for a custom entity the host does itself: it applies a definition's `getDefaults()` to
new rows; it makes joins over a value that is not an id (line items to products by product number)
with a second search; and it writes a plugin's mapping table through the many-to-many Shopware made.
A fourth it does because a custom entity must not point at itself (the shop does not start with such
an association): the key is kept as a plain field (`source_mail_id`), and the host joins on it.

Writes made in the host are announced to the plugin as Shopware's writer announces them:
`PreWriteValidationEvent` with the insert, update and delete commands, and `EntityDeleteEvent` with
its success and error callbacks. A subscriber that refuses a write (an archive that must not be
changed from the Admin API) refuses it here, and one that removes a file when its row is deleted
removes it. Writes of the administration in the frame run in the scope `crud`, as in the shop.

**The bridge.** An app has one synchronous, signed call from a storefront request to its server that
carries the customer's cart and context: the context gateway. Every storefront route of the plugin
becomes a script endpoint, and a request to it takes this way:

```
browser  POST /gateway/context {route, query, form, ticket}     ticket: 32 hex digits, made in the browser
shop     POST <host>/gateway/context                            signed; with cart and sales channel context
host     runs the plugin's controller; writes its answer into the ticket (a custom entity) by Admin API
browser  GET  /storefront/script/zx-finish-<app>?ticket=...     a script reads the ticket once and deletes it
shop     renders the view, redirects, or answers JSON
```

The last hook carries the app's name. A shop runs the scripts of every app for a hook, and with one
name for all, the script of a second hosted app looked for the ticket of the first in its own entity
and answered that there was none. A plugin without storefront routes gets no bridge at all.

A script in `base.html.twig` patches `fetch` and `XMLHttpRequest` for these URLs, so Shopware's own
storefront JavaScript (`form-ajax-submit`) and a plugin's work without change. A link or a form post
to a route gets a page that waits and then takes the same way. `renderStorefront()` is answered in
the shop, with the plugin's template as the app carries it; `redirectToRoute()`, `forwardToRoute()`
and `addFlash()` arrive as a redirect and as messages. The plugin's entities travel to the template as
JSON. Shopware's entities travel as references, and the script loads them in the shop with the
associations the plugin had asked for, because Shopware's templates hand them to Twig filters that
take objects only. `_loginRequired` redirects to the login page and back.

**Permissions.** An app must be granted every entity it reads. TRANSCEND finds the association paths in the
plugin's code (`addAssociation('lineItems.product.cover.media')`, in PHP and in the criteria of its
administration), walks them through the plugin's definitions and Shopware's (`associations` in the
symbol table) and writes the read rights into the manifest, with the mapping entities and what the
runtime itself needs. What it misses, the shop's
answer names, and `--grant` adds.

**SQL.** A cloud shop gives no SQL to anyone. But a plugin's SQL does not have to run in the shop; it
has to run on the tables it names, with what is in them now. With `ZX_DATABASE_URL` the host has a
MySQL of its own, one database per app and shop, and `Doctrine\DBAL\Connection` is a connection to it
(`Remote/Replica.php`). Before a statement runs, the names in the place of a table are read from its
text, and each table that is an entity is brought up to date through the Admin API: every row the
first time, after that the rows created or changed since, and the whole table again when the shop
has fewer rows than the copy. Then the statement runs as the plugin wrote it.

- The plugin's migrations run on each database, from the namespace and path its plugin class
  names, each once (`zx_migration`, also those an update brings), with foreign keys unchecked, and
  make its tables as they do in a shop. Rows a migration writes into tables of Shopware are made in
  the shop when it ends (`MigrationReplay.php`); one that changes the schema of such a table fails
  and is noted. A table of the plugin's own is empty while its migrations run, as in a new shop:
  they replay its history, and a step that converts the rows of an older version (`UPDATE ... SET
  sender = JSON_OBJECT(sender, '')`) must not meet the shop's rows, which are of today's version.
  Those come into the copy after the last step. A table of Shopware is made by Shopware's
  `SchemaBuilder` from its definition, every column nullable: a variant's row leaves empty what it
  inherits.
- The session is set up as Shopware sets it up (UTC, `utf8mb4_unicode_ci`, no `ONLY_FULL_GROUP_BY`).
- Inside a bus hook, what the plugin writes to its own tables is one transaction per round: kept
  when the round answers, rolled back when it stops to ask the shop or fails. The next round runs
  the plugin's code from the start, and the order it mirrors is not written twice. The mirror's own
  work (creating a table, copying rows) runs on a second session, so that MySQL's implicit commit at
  a `CREATE TABLE` does not commit the plugin's round. All tables a statement names are asked for
  in the same round.
- A statement that writes to the table of an entity of the plugin is written through. It is not
  read: it may join, select into, or update on a condition only MySQL can weigh. The table is copied
  before it runs, the statement runs on the host's copy as it is, and a join of before and after
  gives the rows that are gone, the rows that are new, and the columns that differ in the rows that
  stayed. Those go to the shop through the sync API, and nothing else does. Inside a transaction of
  the plugin they are collected and go when the outermost one commits; a rollback drops them. If the
  shop refuses, the copy is taken anew before it is read again. As with SQL in a shop, no event is
  dispatched for these rows. The entity must have a single `id`.
- Outside a migration, a statement that writes to a table of Shopware is refused with its text: the
  rows are the shop's, and the way to them is a repository. A table only the plugin knows lives in
  the host and is read and written there.
- MySQL ends an open transaction, silently, at a statement that makes a database or a table. The
  host makes both on demand, so it enters the database before a transaction of the plugin begins;
  the tables are the second session's work (above). For the two sessions to work side by side, the
  plugin's session reads committed rows (with MySQL's default, a transaction would not see what the
  mirror adds after its first read, and fails on a table made after it), and the foreign keys of
  the plugin's tables to mirrored tables are dropped after its migrations: a transaction that read
  the plugin's table holds a lock on the name of every table its keys point at, and the mirror
  waited for it without end. The second session waits 15 s for a lock at most.
- `php runtime/bin/zx sql <shop> "<statement>" [...]` runs statements on this connection, several of
  them in one transaction.
- The tables the SQL names are found in the plugin's PHP when the app is written, and the app is
  given the right to read them (`product_translation`, for a join over product names).

**Privileges.** The host's context is the app, as the shop knows it: `GET
/api/_action/zx-bus/whoami` gives its integration and the privileges of its role, kept per shop for
ten minutes; a privilege of Shopware that is missing asks the shop again, at most once a minute, so an
app update that grants more counts at once (the closed-source plugin's order mail worker answered 403
for ten minutes after its `scheduled_task:read` arrived, now 200). A privilege of Shopware (an entity of Shopware, `api_*`, `system*`) is allowed where the
role has it. A privilege of the plugin's own (`commerce_operations:read`) is the plugin's to give:
it runs for the merchant who installed it, and the shop has no role that could hold it.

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

Three things an administration in a frame does on its own, and what the host does about each. It
opens on its dashboard, which asks the shop for today's orders with rights the app does not have: the
host opens it on the module's own route, taken from the menu entry, the settings item or the first
route of the module. It reports its own errors to `log-entry`, which an app may not write: answered
with nothing. And it logs a person out whose last activity, kept in the browser's storage, is older
than half an hour, which is every visit after the first: the page sets the time before it starts.

**JavaScript.** Neither kind is translated; both are built with Shopware's own build.
`tools/build_plugin_js.sh <shopware-root> <plugin-dir>` runs it in a Shopware project with Node, on a
copy and with a `plugins.json` that lists only the plugin, so the plugin is installed nowhere. It
writes what the build writes for an installed plugin: the administration bundle, which the host
serves, and the storefront file, which the app carries and the shop's theme compiler takes in.
`zx host` says when a plugin has sources and no built files (`ZX_HOST_ADMIN_NOT_BUILT`,
`ZX_HOST_STOREFRONT_NOT_BUILT`). A plugin from the store has both built.

**Mails.** A plugin that archives, changes or counts mails decorates Shopware's `MailSender` or
listens to the events around a mail. In an app neither is called: the shop sends with its own sender,
and the webhook `mail.sent` carries no contents (they are hidden from webhooks). Where the shop has
the bus (below), the decorator and the listeners are hooks like any other, called as the shop sends,
and the host's sender inside the decorator hands the mail on to the shop's own. Where it has none,
which is every cloud shop, there is still a way that needs nothing in the shop. Shopware writes
every mail into its own log (`log_entry`): the data before rendering, the rendered subject, both
bodies, the recipients, the event that caused it. The host reads the log and plays the end of
Shopware's mail service again with the plugin's classes (`Mails.php`):

```
shop     sends the mail; webhook mail.sent -> host            the host answers, then works
host     reads the log entries since the last time             mail.before.send, mail.after.create.message, mail.sent
host     FlowSendMailActionEvent                               flow found by event and mail template; order and customer from the data
host     MailBeforeSentEvent
host     MailSender::send()                                    the plugin's decorator; the sender inside sends nothing: the mail has left
host     SentMessageEvent, MailSentEvent
```

The webhook is answered before the work starts, because the shop writes its log after its request
has ended and waits for the webhook inside it. `zx tasks` and `zx mails <shop>` replay what a webhook
missed. A mail the plugin sends itself (a resend) goes through the shop's mail API; it carries a mark
that the replay finds in the log, so it is not played a second time. `zx host` adds the webhook, the
right to read the log and flows, and `api_send_email` when the plugin's PHP names these classes.

**Besides requests.** `php runtime/bin/zx tasks` runs the plugin's scheduled tasks that are due,
`zx run <shop> <command>` one of its console commands against a shop, `zx map <shop>` shows the
entity mapping, `zx api <shop> METHOD path` makes one Admin API call as the app, `zx call <shop>
METHOD path [json]` one call of an Admin API route of the plugin, `zx mails <shop>` replays the
shop's mails, `zx sql <shop> "<statement>"` runs SQL as the plugin's code would. Webhooks for written and deleted
entities are dispatched to the plugin's subscribers as `EntityWrittenEvent`.

## Logic graph and synchronous bus

The PHP host answers what Shopware sends an app: webhooks, action buttons, the context gateway.
A plugin also works *inside* a request: a cart processor changes the cart while Shopware calculates
it, a listener adds to a page while it is loaded, a decorator replaces a service of the shop. For
that, TRANSCEND knows what each entry point of the plugin does, and Shopware gets a bus that calls the host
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
budget and the configuration domains and entities it reads. A stand-in is generated into the shop's
cache under the plugin's own class name, so that a registry that keys by class (tax providers) or a
rule stored as a serialized payload finds it; where the plugin is installed natively, its own class
wins and no stand-in is made.

| Kind | Where in the shop | The plugin gets | It may change |
|---|---|---|---|
| `cart.process` | a cart processor at the plugin's priority (and its collector) | original cart, cart to calculate, context, behavior, data when it reads it | line items, errors, extensions, data |
| `cart.collect` | a cart collector at the plugin's priority, for one that is no processor | data, original cart, context, behavior | data, extensions and line items of the original cart |
| `event.sync` | a listener at the plugin's priority, for any event dispatched in the request | the event object | what the event carries (entities, page, criteria) |
| `service.decorate` | a generated proxy that decorates the service, `getDecorated()` included | the method's arguments; its inner service answers through the shop | the arguments, the return value |
| `service.tagged` | a stand-in of the plugin's class, with its tags, where the shop collects that tag | the method's arguments | the arguments, the return value |
| `rule.match` | a rule condition of the plugin's name in the rule registry | the condition's values, the rule scope | nothing; it answers true or false |
| `twig.call` | a Twig extension with the plugin's filters, functions and tests | the call's arguments | nothing; it returns a value |
| `route.call` | a route at the plugin's path in the shop's router | the request with its body, the context | nothing in the shop's objects; it returns a response (a page to render, JSON, a redirect) and writes through the API as the app |

### Where an entry point runs

Not every sync entry point belongs on the bus. The logic graph places each one, and says why:

| Entry point | Placed | Because |
|---|---|---|
| A decorator of a service of Shopware | bus, `service.decorate` | the shop calls that service in its own requests |
| A decorator of a service of the plugin | host | only the plugin calls it; Symfony decorates it there as in a shop |
| A listener on `kernel.*` whose first statements return unless the request is a route or path of the plugin (`if ($request->attributes->get('_route') !== 'api.clone') return;`) | host | the analyzer reads those guards (`guards`: main request, route, path, path prefix); the plugin's routes are served by the host, so the listener runs around them there |
| The same, with a route or path of the shop | bus, `event.sync` with `when` | the shop checks `when` before it calls: the host is asked only for the requests the listener acts on, not for every request of the shop |
| A listener on `kernel.*` without a guard that sets requests apart | host, with `KERNEL_LISTENER_HOST_ONLY` | calling a host on every request of the shop costs every request a round trip; in the host it acts on the plugin's own routes |
| A listener on `console.*` or Messenger worker events | host | these happen around the plugin's commands and jobs, which run in the host |
| An event whose name the code does not give (a constant of another class, a computed string) | not served, with a finding | Event constants of Symfony and Shopware (`KernelEvents::REQUEST`, `ConsoleEvents::COMMAND`, `BusinessEventCollectorEvent::NAME`) are resolved |
| A route of the plugin (any scope) | bus, `route.call` | the shop checks scope, ACL and CSRF as for its own routes; the host has the controller |
| A rule condition, a Twig extension | bus, `rule.match`, `twig.call` | the shop evaluates rules and renders templates in its own requests |
| A service of the plugin with a tag the shop collects | bus, `service.tagged` | the shop calls it from its registries (`shopware.tax.provider`, `flow.action`, `document.renderer`, `shopware.cart.validator`, ...); tags the host's container collects itself (commands, subscribers, message handlers) stay in the host |

### Services of the shop

A plugin is built with services of Shopware that no API mirrors: the cart calculator, the document
generator, the mail service, number ranges, the sales channel context factory. In the host each of
them is a relay (answer `shop`). A call becomes `{service, method, args}`:

- **Inside a bus call** it is a need of kind `service`; the shop answers it in-process, as a
  sub-request to `POST /api/_action/zx-bus/service` with the app's integration.
- **Outside one** (an Admin API route, a job) the host makes the same call to the shop as the app.

The shop runs a service only when (1) the app's registration names it in `services` (the logic
graph lists the Shopware services the plugin's `services.xml` injects, and the merchant sees the
list), (2) `ServicePolicy` does not refuse it (nothing of Doctrine, the container, the kernel,
Flysystem, Messenger, caches, plugins and apps, users and integrations, ACL, the store, updates,
repositories, the DAL writer, API controllers, system configuration; of the cache only
`CacheInvalidator::invalidate`, by tags), and (3) the app holds the privilege some services need
(`api_proxy_switch-customer` for a sales channel context, `api_send_email` for mail,
`system:clear:cache` for invalidating). `zx host` declares that privilege for each service it names.
A method that does not exist, or one outside a service's narrowed list, is refused with its name.
What the host answers itself is not named (the cart service, the state machine, the DAL writer, the
mailer, the app payload helper), nor a class an autowired namespace registers that is built with data
(an event, a struct). Arguments are rebuilt as data (`ShopPolicy`: structs, value classes and cart errors
of Shopware only), every `Context` argument is replaced by the app's own, so the DAL's write ACL
applies to whatever the service writes, and the answer is the return value plus the changes to the
arguments, as operations on the trees the host sent.

**Wire.** `zx/buskit/ZxBus/src/Wire/` is one format for both sides; the host loads the same files.
A tree carries any object graph with all its properties, private ones of parent classes included:
the same object at two places stays one object, enums, dates, entity definitions, requests, bytes
and non-finite floats keep their type, services and handles (anything the container builds, or
with a destructor) cross as a name only. The host rebuilds the objects with the plugin's classes,
runs the plugin's own code on them and sends back what changed: operations that set or remove a
value at a path, where a value that was already there is referred to, not copied. The shop builds
only data: structs, and value classes of Shopware that are no struct (`StockDataCollection`, a
stock decorator's return value) if they are concrete, hold no handle, have no destructor and are no
service of its container; an object of a class only the plugin has arrives as a stand-in that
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

**Protocol.** One call is a conversation of up to sixteen rounds on `POST /bus/call`, signed with the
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
0. Besides discounts, credits and promotions, a hook may add, change and remove line items only of
the types its plugin brings (`types` in its registration: the `TYPE` of its own `LineItem` classes and
its constants named for a line item type), never marked as goods. A hook of an app that is not
installed or not active is skipped.

**Failure.** A hook that cannot be asked, times out or is refused acts as if the plugin were not
installed: pages, listings and the Store API go on. A fail-closed hook (one that writes money) also
pauses ordering: until it succeeds again (or for 120 s), every cart carries a blocking error, so
that no order is placed on what the app would have changed. Reading never breaks because a host is
down. A host that did not answer (refused, unreachable, over the budget) is not asked for 5 s: with
both hosts stopped, 3 of 130 hook calls tried to connect, product pages took less time than with the
hosts running.

**Registration.** `zx host` puts the hooks and the shop services into the app (`Resources/zx-bus.json`). When the app is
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
| The closed-source plugin with `ZxCartRule` and `ZxShowcase` on one shop: orders through the Store API | placed; 17 hooks of the three apps called, none failed; p50 about 9 ms per call, order persister 4 rounds, about 160 ms |
| ProductCompare, HtmlMinify, ShareBasket, AltchaCaptcha as apps on the same shop | see [Tested on plugins it was not built for](#tested-on-plugins-it-was-not-built-for) |
| Twelve apps on one shop, each request with none, nine and all of them | [Many apps on one shop](#many-apps-on-one-shop-what-it-costs) (`tools/bus_latency.py`) |
| Wire, guard, invariants and the service policy without a shop | 84 cases, `php zx/buskit/tests/bus.php <shopware>/vendor/autoload.php` |

## Commands

| Command | Does |
|---|---|
| `zx recompile <package> [-o dir] [--backend url]` | Decompile, prove the round trip, project, check against Shopware, write bundle, Lean document, packages, backend, contract and report. |
| `zx lean <package\|file.zx> [-o dir]` | Write `<name>.leanui.json` and `<name>.lean`. |
| `zx audit <package...> [-o dir] [--kernel] [-v]` | Review packages: findings at high, medium and low, what each extension does, its settings, the review statements. Writes `<name>.audit.json`, `<name>.leanui.json` and `<name>.lean`. `--kernel` lets a local Lean 4 check each document. Exit code 1 on a high finding. |
| `zx carts --shop url --key key [-n 30] [--seed 1] [--host-header h] [--kernel] [-o dir]` | Generated carts against a running shop, checked against six cart rules. Writes `carts.json` and `ShopCarts.lean`. Exit code 1 on a violation. |
| `zx studio [--port 8740] [--work dir] [--open]` | The workbench on this machine: library and upload, every stage of the pipeline, Lean kernel check, simulation, install into the lab shop, load profiles, ports, agents. |
| `zx studio --export dir [--only name] [--group group] [--bus-log file]` | The workbench as a read-only static site: every stage of the chosen extensions computed, extensions with findings at high or medium left out. |
| `zx studio <dir> [-o review.html] [--redact]` | The results of `zx audit` and `zx carts` as one page. `--redact` leaves out extensions with findings at high or medium. |
| `zx apply <file.zx> <document> [-o dir]` | Apply an edited document; write bundle, packages and the re-exported document. |
| `zx decompile <package> [-o file.zx]` | Package to bundle. |
| `zx compile <file.zx> -o out.zip [--target origin\|cloud\|veyndo]` | Bundle to package. |
| `zx lint <package\|file.zx>` | Check the app (for a plugin: the app it becomes) against Shopware's schemas and install rules. Exit code 1 on an error. |
| `zx backend <package\|file.zx> [-o dir] [--backend url] [--dev-secret s] [--force]` | Write the app backend: server, handler stubs, self-test. With `--backend`, also the app pointed at it. |
| `zx host <plugin> [-o dir] --url url [--admin-url url] [--dev-secret s] [--grant entity:op]` | Write the PHP host (the plugin's code and the runtime), the app with the bridge to it and, where the PHP analyzer is installed, `<Name>.logic.json` and `<Name>.bus.json`. `--admin-url` is the address a browser reaches the host at, where that is not `--url`. Exit code 2 for an app, or for a Shopware version without a context gateway. |
| `zx woo <extension> [-o dir]` | Write the Shopware plugin that carries a WooCommerce extension, and say where each of its hooks goes, which options it has, how much of it can run in the shop, and which WordPress functions the runtime lacks (stubbed). `zx host`, `zx logic` and `zx lean` read an extension directly. |
| `zx magento <module> [-o dir] [--app]` | Write the Shopware plugin that carries a Magento 2 module, and say where each of its collectors, observers and plugins goes, what is not carried and why, which classes the runtime lacks, which vendor packages it names. With `--app`, or when none of its code has a place in the shop, the app of its settings. `zx host`, `zx logic` and `zx lean` read a module directly. |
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
| `zx/woo.py`, `zx/wpreach.py`, `zx/wpkit/` | WooCommerce extension to the bridge plugin; what of it can run in the shop (reach analysis); the headless WordPress and WooCommerce the extension runs on in the host (`Wp.php` hooks, options and activation, `functions.php`, `wordpress.php`, `classes.php` with `WC_Cart`, `WC_Order`, `WC_Product`, `WC_Customer`, `WC_Session`, gateways), its tests |
| `zx/magento.py`, `zx/mgkit/` | Magento 2 module to the bridge plugin (what its XML says, where each part goes, the bridge's classes) or the app of its settings; the runtime the module runs on in the host (`Mg.php` boot, config and requests, `di.php` the object manager, `framework.php` Magento's framework classes, `sales.php` quote, totals, payment, shipping and order, `shop.php` the shop's cart and order as Magento's request), its tests |
| `zx/hostkit/` | The runtime of a host, in PHP: `Linker.php`, `Shopware.php`, `Trap.php`, `Remote/` (repository, cart, configuration, router, state machine, `AppPayload.php` for the app payload helper: the shop's URL and id, nothing signed, `Replica.php` for SQL, `MigrationReplay.php` for a migration's rows in tables of Shopware, `Mailer.php`, `Files.php`, `Kernel.php`, `Resetter.php`), `Http/` (gateway call, template variables, `BusCall.php`, `RouteRun.php` for a route of the shop, `Admin.php` and `admin.html` for the administration), `ShopServices.php` and `Relay.php` (services of the shop), `AppSource.php` (the app's privileges), `Mails.php` (replay of the shop's mails), `Shops.php` (app protocol) |
| `zx/logic.py`, `zx/analyzer/` | Logic graph: PHP syntax facts (php-parser), entry points, reads and writes, bus hooks, trace comparison |
| `zx/hostkit/src/Http/BusCall.php`, `PartStore.php`, `BusChannel.php`, `Relay.php`, `Ghosts.php`, `Worker.php` | Bus side of the host: runs a hook of any kind, keeps the trees the shop sent where all workers and nodes find them, answers reads from what the shop sent, the decorated service through the shop, lazy objects for parts not sent yet, persistent worker |
| `zx/buskit/ZxBus/` | Shopware plugin: `Bus`, `Wire/` (shared with the host; `Lazy` for the parts sent later), `Guard`, hooks per kind (`Hooks/`: cart, event, decorator, `TaggedHook`, `RuleHook` with `BusRule`, `TwigHook` gathered in `TwigHooks`, `StandInWriter` for stand-ins under the plugin's class names and its interfaces), `Routing/` (the plugin's routes in the shop's router), `Admin/AdminBundles` (the plugin's built administration), `CartInvariants`, `DegradedValidator`, `AppLifecycle` (hooks carried by apps), `Schema` (columns and indexes an app's migration adds), `ShopServices` and `ServicePolicy` with `Api/ServiceController` (services of the shop for apps, `whoami`, `schema`), `zx:bus:register`, `zx:bus:stats`, `zx:bus:selftest` |
| `tools/cart_scenarios.py`, `tools/page_compare.py` | Compare carts, Store API answers and storefront pages of a shop with an earlier capture |
| `zx/tracekit/ZxTrace/` | Shopware plugin for test shops: records what a plugin's handlers read and write |
| `tools/cart_scenarios.py` | Runs cart scenarios against the Store API and compares two runs |
| `tools/build_plugin_js.sh` | Builds a plugin's administration and storefront JavaScript with Shopware's own build |
| `tools/bus_latency.py` | Times a shop's pages, Store API reads and carts, and counts the bus calls each makes |
| `zx/shopware/` | Shopware's XML schemas and symbol table, one folder per Shopware version; schema check |
| `tools/shopware_symbols.py` | Rebuilds `zx/shopware/` from a Shopware checkout |
| `zx/audit.py`, `zx/carts.py`, `zx/studioapp.py` | Review: rules, input tracking, Lean statements; generated carts; the static review page |
| `zx/workbench.py`, `zx/studio_ui/` | TRANSCEND Studio, the workbench: server, pipeline stages, communication map, simulation, profiles |
| `zx/platforms.py`, `zx/surfaces.py` | Source platforms (Shopware plugin and app, WooCommerce, Magento 2) and the neutral model of their surfaces, rendered for Shopware and Veyndo |
| `zx/deploy.py`, `zx/agents.py` | The lab: install into the shop, apps on and off, the bus log; optional agents that check findings and obligations |
| `zx/validate.py`, `zx/report.py`, `zx/cli.py` | Findings, reports, command line |

A new declarative capability is one schema entry in `zx/schemas.py`:

```python
"webhooks": {"webhook": Entry("app.webhook", "remote", Spec(attrs=["name", "url", "event"]))}
```

## Verification

```bash
python3 -m unittest discover -s tests
```

230 tests; some run only where Lean 4, PHP with the analyzer's packages, or `xmllint` are installed.
They cover byte-identical round trips, editing, adding and deleting nodes, PHP role and value extraction,
the service container readers, the cloud projection, the Lean document in both spellings, every edit
`apply` supports, the Shopware view and its way back into `config.xml`, `manifest.xml` and
`entities.xml`, the Veyndo conversion with its rules, the WooCommerce and Magento 2 bridges (a Magento
fixture module run by `zx/mgkit` on sample carts and orders), and the Studio workbench. Property tests send 400 random manifests,
1,800 random documents across the other nine schemas, and 1,600 random PHP files through the
pipeline, and 500 random strings through the Lean string codec.

**Coverage of the app system.** One test walks Shopware's schema files, in each of the three versions,
and fails for any element or attribute that no TRANSCEND `Spec` names (about 140 elements and 44 attributes
per version; a second test removes two names and expects exactly those two to be reported). `SwagCompleteApp` uses every
capability kind TRANSCEND defines, round-trips with nothing kept outside its schema, is valid against all
eight schemas, and passes through the Studio view, the Veyndo conversion, the Lean document and the
backend generator. 27 deliberate mistakes, one per rule, are made in that app one at a time;
each has to produce exactly one finding, and the app still has to round-trip.

**Shopware's own test apps.** The 113 fixture apps in Shopware's test suite round-trip byte for
byte, with no fragment node. All 226 schema-valid XML files among Shopware's fixtures (160 manifests,
18 entity files, 13 `admin-ui`, 13 `config`, 9 `flow`, 7 `custom-fields`, 5 `cms`, 1 `mcp`) lift with
nothing left untyped. The findings TRANSCEND raises on those apps are the cases Shopware's tests set up to be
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

This corpus also found two mistakes in TRANSCEND's own table, now corrected: entity names Shopware builds
from another constant (`product_feature_set_translation`) and entities defined outside the core
bundle (`notification` in 6.6) were missing, which produced false `UNKNOWN_ENTITY` warnings. As a
cross-check, every class in the 6.7.17.0 checkout that extends an entity definition base class now
has its name in the table, except the abstract and dynamic ones.

**App backend.** The generated self-tests pass for the three fixtures (67, 40 and 24 checks). A
separate test starts the generated server and performs registration, confirmation, a webhook, an
action button, an MCP tool call, an iframe request and a re-registration with signatures it computes
itself, including the refusals: wrong signature, unconfirmed shop, another shop's id.

**Published plugins.** Before the wide corpus above, seven open-source plugins were cloned and run through the pipeline, read-only:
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

**A wide corpus.** To find what seven plugins do not show, 354 public repositories with an
open-source licence were cloned, and every Shopware extension in them was sent through every stage,
each in a process of its own with a time limit: 206 plugins (25,103 files) and 46 apps (2,684 files),
the earlier corpora among them. Nothing was picked for being easy. The plugins range from a single
subscriber to Mollie, PAYONE, PayPal, Adyen and the migration assistant.

| Stage | Plugins (206) | Apps (46) |
|---|---|---|
| Read, modelled and written back byte for byte, model complete | 206 | 46 |
| Share of the bytes understood (mean) | 97.4 % | 91.3 % |
| Lean document: unique ids, an unedited document changes nothing | 206 | 46 |
| Cloud app valid against Shopware's schemas | 206 (first run 205) | 43 |
| Cloud app without an error of TRANSCEND's own rules | 205 (first run 163) | 40 |
| Veyndo package, backend with passing self-test, PHP host | 206 | 46 (no host) |

No stage crashed or ran out of time on any extension. The findings that are left are the sources' own:
a theme that reads PHP constants of PayPal and of Customized Products, which it expects to be
installed; a `theme.json` that lists a file the package does not have; a manifest with an element
Shopware's schema does not know; a `config.xml` whose root is `<stores>`; a `services.xml` that is not
well-formed. Two are TRANSCEND's and open: the Veyndo conversion of a plugin whose mapping entity is referenced
from both sides reports two reference errors, and a cached route decorator that repeats its inner
route's attribute is reported as a route defined twice.

The 206 plugins have 198 distinct names, so 198 hosts were generated. Each was linked in a container
with Shopware 6.7.16.2 and PHP 8.2 (`zx link`):

| | First run | Now |
|---|---|---|
| Hosts whose container links | 177 | 179 |
| Services of the plugins linked | 3,182 of 3,347 | 3,537 of 3,614 |
| Hosts with every service linked | 139 | 153 |
| Slowest link | 1 s | 0.9 s |

The 19 that do not link are plugins this Shopware cannot load either, for a reason outside TRANSCEND: 14 are
written for another version (a class that does not implement a method `EntityExtension` has since made
abstract, a command whose `execute()` has no return type, a typed class constant that needs PHP 8.3,
a function Symfony 7 removed), two need Composer packages that were not installed in the test
container, one extends services of another plugin that was not there, and two have a defect of their
own (a YAML file naming a constant its class does not have, a service file that is not XML). `link`
says which, in a sentence. Of the 77 services not linked (72 unlinked, 5 behind a trap), most wait for a package of the plugin's
`composer.json` (the PayPal and Adyen SDKs), a service of a Shopware edition the container does not
have, or Shopware's Elasticsearch internals.

Every host that links was then installed in the shop for real, one after the other
(`app:install --activate`, which validates the app and registers it with the host that is serving),
checked and removed again. Seven of the 179 share their name with an app the shop already had and were
left out, and one is a skeleton whose name is still the placeholder `REPO-NAME`:

| | First pass | Last pass |
|---|---|---|
| Installed and activated | 154 of 171 | 170 of 171 |
| Registered with its host; the host calls the shop's Admin API as the app | 154 | 170 |
| Storefront answers 200 with the app active | 154 | 170 |
| A parameterless GET storefront route of the plugin, called through the shop | 18: 13× 200, 3× 204, 2× 501 | 23: 21× 200, 1× 204, 1× 500 |
| Uninstalled; storefront answers 200 afterwards | 171 | 171 |

The last pass ran on the code as committed. In it one app met a host whose server was not listening
yet and installed on the second try. The one that does not install carries an SVG file with script attributes, which Shopware's media
validation refuses for a plugin's theme as well. The one route that answers 500 includes a template of
a second plugin of its vendor, which was not there. Installing proves that Shopware accepts the app,
that the handshake with the host works, and, for the 23, that a request reaches the plugin's
controller and comes back as a page. It does not prove that each plugin does all it did before:
only FroshPlatformShareBasket and FroshPlatformMailArchive (below) were driven through their
whole behaviour, and both were run again on the runtime as it is now.

What the run found, and what is in TRANSCEND since (each with a test):

| Found in | What | Now |
|---|---|---|
| 39 plugins, refused by the shop | A field of `config.xml` drawn by a component apps may not use | Mapped to a field of Shopware where one equals it, otherwise taken off the page; the host answers its default ([Cloud projection](#cloud-projection)) |
| 1 plugin, refused | `<componentName>` inside an `<input-field>` | Left out; the field keeps its type |
| 3 plugins, installation ended with a `TypeError` | A comment above `<config>` or between its cards | Left out of the app's file |
| 2 plugins, installation ended in the database | A definition that lists `created_at` itself, a column declared twice | Left to Shopware; declared once |
| 1 plugin, refused | Webhooks on order states without `order:read` | The privilege is declared with the webhook |
| 1 plugin, refused | A webhook on the state machine of another extension | Reported for the handler, not declared |
| 1 plugin, refused | Administration texts below `global` | Shopware's own first-level keys are left out |
| 39 storefront routes, answered by a 501 stand-in | A route scope written as `StorefrontRouteScope::ID` | Read as `storefront`; the route runs in the host |
| 3 plugins | A template constant inherited from a parent class, joined from strings, or a number | Followed to its value |
| 2 plugins and five packages of a tutorial repository | Entities declared with attributes | Read, projected to custom entities, linked in the host |
| 1 plugin | `de_DE` as a language in `composer.json` | `de-DE` |
| 10 hosts | Cache pools asked for by id, `TagAwareCacheInterface`, pools of `framework.cache.pools` | A pool on the host's disk per name and shop |
| 3 hosts | `<monolog:config>` in an XML service file | The bundle is found by its XML namespace |
| 62 services of one plugin, and others | Services a compiler pass of the plugin builds, services made by a factory, bound arguments, aliases, the plugin class as a service, shop services asked for by id | Answered |
| many | DTOs and messages swept up by a resource glob, counted as services that cannot be built | Not reported unless something reachable asks for them |
| 19 hosts | A PHP fatal at class load, or "is a package missing?" for a class Shopware removed | One sentence that names the Shopware and PHP version and what is missing |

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
also corrected TRANSCEND in the other direction: it grants an app the privileges on its own custom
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

**PHP host, a second plugin.** FroshPlatformMailArchive 3.9.3 archives every mail a shop sends: it
decorates Shopware's mail sender, listens to the events around a mail, keeps the message as a file,
shows the archive in the administration, sends a mail again, and deletes old ones with SQL. None of
that has a place in an app. Its code ran unchanged in the host, next to ShareBasket's app in the
same shop, with its one Composer dependency (`zbateson/mail-mime-parser`) installed in the host.

| Part of the plugin | In the shop |
|---|---|
| Decorator of `MailSender`, subscribers to `FlowSendMailActionEvent`, `MailBeforeSentEvent`, `SentMessageEvent` | A customer registered in the storefront and the shop sent "Your sign-up with Storefront". About a second later the archive had the mail: subject, sender, recipient, both bodies, state `sent`, the sales channel, the customer, the flow "Customer account registered" and the mail template. Five registrations, five rows; none twice. |
| `EmlFileManager` on `frosh_platform_mail_archive.filesystem.private` | The message is in the host's directory for the shop as `mails/01/a2/5a/<id>.eml.gz`, with the plugin's `X-Frosh-Message-ID` header. |
| Administration module (list and detail page, Vue) | "Mail Archive" is under Extensions in the shop's administration. The list shows date, state, subject and recipient; the detail page the metadata with links to customer, flow and template, the HTML and the plain preview, and the resend history. Seen and clicked in a browser, without an error notification. |
| `GET preview-image-sources`, `POST fetch-eml-headers`, `POST content` | The controller runs in the host: the shop's domains from the Admin API, the headers parsed from the file, the message as the download. |
| `POST resend-mail` | Clicked in the plugin's dialog. The mail went out through the shop's mail API, the original is `resent`, the new one is archived with `sourceMailId` and listed in the history of both. The replay left it alone. |
| `MailArchiveWriteProtectionSubscriber` | `PATCH` and a sync upsert on the entity through the host's Admin API are answered 403 with the plugin's own sentence. |
| `MailArchiveDeleteSubscriber` | A delete through the Admin API removed the row in the shop and the file in the host. |
| Scheduled task `frosh.mail_archive.cleanup` | With `deleteMessageAfterDays` at 30 and one row dated back 60 days, `zx tasks` ran the handler: its `SELECT` on the host's copy, the files removed, its `DELETE FROM frosh_mail_archive WHERE id IN (...)` on the copy, and one row deleted in the shop. The newer rows stayed. |

SQL that writes was then tried by hand with `zx sql` on the same table: an `UPDATE` of two columns
changed those two in the shop and no other; an `INSERT` and an `UPDATE` of the new row in one
transaction arrived as one row with the last values when it committed; a transaction whose second
statement failed left the shop as it was; `UPDATE product ...` was refused.

What the shop showed on the way, each now in the runtime or the generator: the webhook arrives
before the log entry it points at; a custom entity strips every tag from a text unless it is told
`allow-html`; an association of a custom entity to itself is not possible, but its key is; the
administration in a frame logs itself out, opens the dashboard and reports its errors; the criteria
of a Vue page need read rights like those of PHP; MySQL does not take the bytes of a version id as
the default of a column, ends a transaction at a `CREATE TABLE`, and locks the tables a foreign key
points at; two hosted apps answered each other's tickets; and a second run of `zx host` left the
scripts of the first in the app's folder. One came from joining two changes: migrations that are
read (so that their rows for tables of Shopware reach the shop) and SQL on the plugin's own table
that is written through. An old migration then converted the sender of the seven archived mails a
second time and wrote that to the shop. Migrations now never meet the shop's rows of the plugin's
own tables.

The other five plugins were linked, not run. Without a database for the host, and with one:

| Plugin | Services | Linked | With a trap | Unlinked | With `ZX_DATABASE_URL` | Routes found |
|---|---|---|---|---|---|---|
| FroshPlatformShareBasket | 13 | 12 | 1 | 0 | 13 / 0 / 0 | 4 storefront, 1 api |
| FroshPlatformMailArchive | 36 | 35 | 1 | 0 | 36 / 0 / 0 | 5 api |
| FroshPlatformTemplateMail | 13 | 10 | 2 | 1 | 11 / 1 / 1 | |
| FroshTools | 167 | 87 | 72 | 8 | 151 / 8 / 8 | 63 api |
| SwagLanguagePack | 16 | 7 | 9 | 0 | 15 / 1 / 0 | |
| SwagMigrationAssistant | 655 | 628 | 26 | 1 | 641 / 13 / 1 | 32 api |
| SwagPayPal | 307 | 258 | 24 | 25 | 264 / 18 / 25 | 14 storefront, 36 api, 12 store-api |
| | 1 207 | 1 037 | 135 | 35 | 1 131 / 41 / 35 | |

Linked means that the object can be built with every constructor argument answered by the plugin, a
remote class or a copy. It does not say that a method works: a service linked to the host's database
still fails where its SQL writes to a table of Shopware, or reads one that is no entity. Each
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

- **Magento 2: the runtime covers what 29 modules call, not Magento.** Cart price rules with their
  actions and a tax rate per tax class are carried; Magento's tax engine with its rules and zones,
  an input in the shop's checkout for a module's field, stock for a gift, invoices, admin pages,
  templates, cron, the web API and the module's own tables are not
  ([details](#magento-2-modules-in-the-same-format)). Of 29 modules 16 run code; the others are
  apps of their settings. In the lab the 14 bridges of the first run were switched on together for
  the tests and switched off afterwards (the host container's memory).
- **One schema, two platforms beside Shopware.** The port is built so that a third platform is an
  adapter and a runtime ([the port](#one-schema-for-every-platform-the-port)); no third one was
  written, so that claim is the design's, not a measurement.
- **The studio's agent button was built against the documented interfaces, not run here**: every
  run costs tokens, so it runs only when someone clicks it. Its JSON contract and its prompt are tested.
- **Load profiles measure the lab** on a laptop that runs other work too: they compare runs on the
  same machine (with and without an app), they are no capacity figures.

- **Lean is looked up** in `$ZX_LEAN`, `PATH`, `~/.elan/bin`, `./.lean/*/bin` and
  `~/.elan/toolchains/*/bin`; a binary that does not answer `--version` (elan's shim without a
  default toolchain) is skipped. Without one, the tests check the Python evaluation of each theorem.
- **A lazy part is a subclass.** Plugin code that compares `get_class($object)` with a class name,
  or a class that is final, readonly or has a destructor, sees the difference: such objects are
  sent whole. The first call of a hook learns its places, so it takes a round more.
- **A decorator that changes its arguments before calling its inner service** still costs a round;
  only one that begins with the call, arguments unchanged, gets the result with the first round.
- **A route runs without rounds.** Its controller writes and then reads, so the host asks the shop
  directly through the Admin and Store API as the app while it runs; a route costs those calls, not
  in-process answers. A storefront page the controller renders is rendered by the shop; a template
  of the plugin that reads a variable the shop does not know fails there.
- **A read that depends on the cart** (a search for the products in it) is asked each time: learning
  sends along a read only when the same read was asked twice.
- **Once the inner service ran, what it did stands**, also if the plugin fails afterwards; what the
  plugin changed before calling it has passed the guard.
- **Isolation between hosts** is one container per app, its workers forked from one linked
  process, and the app's own secret on every message; there is no per-host limit on CPU or memory
  in the runtime itself. On several shop
  nodes the bus state must be a shared pool; that setup was not run, only one node. Several nodes
  of one host (shared `ZX_VAR` and `ZX_PARTS`) were not run either: the measurements are four
  workers of one container per host. The Redis part store is not tested.
- **Business events reach a host as webhooks, and only `checkout.order.placed` is rebuilt** as its
  event object (the order read again through the Admin API). A subscriber of another business event
  (`state_enter.*`, `customer.register`, ...) is placed as reached by its webhook, but the host only
  logs that it arrived; entity events (`*.written`, `*.deleted`) and mails are rebuilt.
- **The review is a reading, not a proof of safety.** It follows input through assignments and
  calls, not through values kept in properties and read elsewhere, nor through objects built at a
  call and read field by field; a statement that holds says the rules found nothing, not that there
  is nothing. Rules for CSRF in storefront forms, mass assignment and SSRF through HTTP clients other
  than PHP's file functions are not there yet. The carts check sums and stability, not that a fee is
  the one the extension's settings ask for.
- **WooCommerce: three extensions from wordpress.org and one written for the test.** What the
  runtime does not carry is listed in [WooCommerce extensions](#woocommerce-extensions-in-the-same-format).
- **Lean documents of published plugins were checked with a local Lean 4.35.** The host documents
  of the nine open-source plugins, the two fixtures and the closed-source plugin, and the cheat above;
  the results in [What Lean is for](#what-lean-is-for) are its. The browser's Lean in the Studio
  type-checked the two documents opened there.
- **The latest additions have not been through a Lean kernel or the public Studio.** The theorem
  `webhooks_exist_in_shopware`, the tables `zxOffered` and `zxShopware`, and the view nodes for
  documents, MCP, administration pages and declarations are covered by the tests here only.
- **One Studio edit was made by hand in the public Studio**, a field label (see
  [the Shopware view](#the-shopware-view-in-leanui-studio)); the document `zx apply` read was taken from
  the Studio's saved state, compared node by node with the loaded one (one node changed). Adding and
  removing fields, entities and parameters were tested by changing the exported document the way the
  Studio does, not by clicking. A document that `zx host` writes is for reading and checking; edits go
  through the bundle's document (`zx lean`, `zx apply`).
- **Veyndo's own compiler was not run.** It needs a Rust toolchain. `validate` mirrors its rules from
  the source; a manifest that passes here can still be refused there. No package was installed in a
  Veyndo shop.
- **Veyndo targets without output:** payment providers, commerce hooks (prices, shipping, tax, cart
  rules), storefront markup and scheduled tasks. The plan names them; nothing is generated.
- **PHP is shown, not edited.** The service graph of a plugin is a view. Its logic moves to a backend
  or service by hand or by an agent; no theorem says that ported code does what the PHP did.
- **LeanUI's pinned Lean version (4.14)** was not tested separately; the kernel check used 4.37.
- **What the PHP host does not do.** Listed, with the reason for each:
  - *SQL that writes to a table of Shopware.* `UPDATE product ...` is refused with its text. Only
    a table of an entity of the plugin is written through, and only one with a single `id`: not a
    mapping table, not `ALTER` or `TRUNCATE`. Each such statement copies the table once to compare,
    which is the price for not reading the statement. The shop takes the rows through its data
    layer, so it sets `updated_at` and sanitizes HTML where SQL would not. A mapping table is mirrored
    through the entity that owns the many-to-many (`acl_user_role` through `user.aclRoles`, for the
    closed-source plugin's role matrix), read-only; a table of Shopware that is no entity
    (`messenger_messages`, `information_schema` of the shop): SQL on those finds an empty table or none. A table over 100 000 rows is refused rather than copied.
    The copy is as old as the last statement that named the table, and costs two calls to the shop
    per table and statement.
  - *The administration acts as the app, not as the person.* Whoever may open the module in the
    shop works in it with the app's rights; the rights of their own role are not applied. A route
    of the plugin that checks a privilege of Shopware is checked against the app's role; one that
    checks a privilege of the plugin's own is allowed, because no role of the shop can hold it.
  - *The plugin's own entities in its administration* are answered by the host for search, ids,
    save and delete. Not for the rest of the Admin API: no versions, no clone, no aggregated
    search route, and an association of an entity of Shopware to one of the plugin is not there.
    Shopware's JSON:API encoder could not be used: it reads every association from the entity
    object, and ShareBasket's entity class declares one without a default.
  - *Overrides of Shopware's administration* are loaded into the shop's own administration
    (its built bundle); this was checked in `/api/_info/config`, not clicked through in a browser.
  - *The inner administration* is Shopware's whole administration (over 1 MB of JavaScript to start)
    for one module, and must be of the shop's version; only one module was run in it.
  - *The JavaScript build* needs a Shopware project with Node next to TRANSCEND. TRANSCEND does not run it itself.
  - *Events inside a request and decorators of the shop's services* are carried by the bus
    ([Logic graph and synchronous bus](#logic-graph-and-synchronous-bus)), not by the host alone.
    Where the shop has no bus (a cloud shop takes no plugin, and the bus is one), neither is called,
    with one exception, and that only after the fact:
  - *Mails without the bus are replayed, not intercepted.* The plugin's code runs when the mail has
    left, so it can record a mail but not change or stop it. The message is rebuilt from the log:
    subject, bodies, addresses; not the attachments, not the bytes that went out. A mail the shop
    keeps out of its log (password recovery, by `shopware.logger.exclude_events`) is not seen, nor
    one that failed to send. The flow is found by event and mail template, which is ambiguous when
    two flows send the same template on the same event. A resend goes through a JSON API and loses
    binary attachments. With the bus the decorator is called as the shop sends, and the replay only
    notes the mail; that pairing was written, not run: this shop had no bus.
  - *Files* of a private filesystem are on the host's disk, one directory per shop. They are not in
    the shop's storage and are not backed up with it.
  - *Payment handlers* were run with `pay` (a synchronous payment); `finalize` after a redirect,
    `refund` and `recurring` take the same path and were not run.
  - *Template variables.* A plugin's object arrives as its JSON, so a template that calls a method
    on it fails. A Shopware entity is loaded again in the shop; what the plugin changed on the
    object is lost. An `EntitySearchResult` arrives as its JSON, not as a list.
  - *The bridge* needs JavaScript in the browser and Shopware 6.7.1. A link to a route shows a page
    that waits first, so a crawler sees no content there. A ticket is not bound to the session;
    it is 128 random bits, read once.
  - *One request costs* two extra round trips and a handful of API calls. Sessions, tokens and
    registrations are files of one host process.
  - *Only ShareBasket and MailArchive were run.* For the other five plugins the object graph
    builds; nothing of them was called. The runtime's PHP has no tests of its own here (no PHP on this machine); the tests
    cover the generator, and the runtime was exercised in the container.
- **The closed-source plugin was compared with itself installed on orders and stock**, not on
  everything: three orders, the stock of their products, the cart's extensions and its storefront
  routes. Its stock rules were seen true only on the app; the installed plugin was not given the same
  state. Its POS flows, its administration screens and the look of its documents and mails were not
  compared.
- **Of the twelve Frosh plugins, four ran in the shop.** FroshTools, MailArchive, TemplateMail,
  ThumbnailProcessor and FlowBuilderInsights were read and built, not called. RobotsTxt does not
  admit the shop's version (6.7.16) and was not installed. HtmlMinify works in the host's production
  mode, so the shop's pages are minified where the plugin installed in a development shop does not
  minify; that difference was not compared away. Altcha was checked through the registration form
  only, not the contact or newsletter forms. HtmlMinify and ProductCompare change the shop's pages
  (minified HTML, a compare button), the closed-source plugin's portal page included; the page,
  cart and order comparisons were run with those two deactivated and were equal (8 of 8, 9 of 9,
  93 of 93).
- **Of the nineteen plugins of the second round, two ran in the shop.** Mollie, PayPal, Adyen,
  OpenBlogware and the others were read and their apps and hosts built; none of their payment flows,
  blog pages or routes was called. The surcharge plugin was checked on carts with both fees, not on
  an order. Its labels, set with Shopware's translator, are now translated in the host from the
  plugin's own snippets; a key that is not the plugin's (Shopware's own snippets) still crosses as
  the key and is translated by the shop only where it shows it (a flash message).
- **Of the nineteen plugins of the third round, three ran in the shop**, compared on carts,
  delivery dates and storefront responses, not on orders. The access protection was checked with
  IP addresses only. Its login checks an administration user's password hash with SQL on the shop's
  `user` table; the host answers SQL on a table of Shopware from a copy made through the Admin API,
  which does not return password hashes, so a login is not expected to pass. No credentials were tried.
- **An administration shipped as source only is not built by `zx host`.** Share basket, Altcha and
  product compare ship theirs so; `tools/build_plugin_js.sh` builds it with Shopware's own build, and
  the host documents keep it open until then.
- **An entity extension of a core entity is not carried yet.** A field a plugin adds to `product`,
  `customer` or `sales_channel` in PHP (share basket three, product compare one) is not in the shop's
  definition; reads of it through the shop's API do not return it. The host documents keep them open.
- **A subscriber whose event name is computed at runtime** (one in the closed-source plugin) gets no
  hook: the logic graph cannot tell which event it listens to.
- **A cart is as fast as the shop calculates it often.** Every cart hook is called in every pass of
  Shopware's cart calculation (up to eight per request); a pass with the same input is answered
  from memory, a changed one is asked again. With twelve apps, adding a product to a cart took
  0.72 s against 0.10 s without apps, in a development shop (see
  [Many apps on one shop](#many-apps-on-one-shop-what-it-costs)). Cart hooks of one app that follow
  each other are one call per pass (`cart.bundle`), but no app here has two such neighbours, so that
  was tested in the bus's tests, not measured in the shop.
- **A stand-in is not the plugin's class.** It has the plugin's name, Shopware's type and the
  plugin's interfaces (written into the shop as interfaces of the same name, with the signatures the
  code gives), not the plugin's parent classes or traits: Shopware code that checks for a class of the
  plugin with `instanceof` sees only the stand-in's own class. A method that the shop calls
  statically and that returns no literal fails in the shop. An interface method that returns a
  scalar and gets no answer returns its empty value.
- **A kernel listener without a guard runs in the host only.** What it would do on the shop's own
  requests (a header on every response) does not happen there; the finding
  `KERNEL_LISTENER_HOST_ONLY` names each one. A guard that is not among the first statements of
  the method is not read.
- **A migration's rows and added columns in tables of Shopware are carried; nothing else of its
  schema.** `INSERT`, `INSERT IGNORE`, `REPLACE` and `UPDATE ... WHERE` with equal conditions become
  Admin API writes as the app (a translation row joins its entity). `ALTER TABLE` that adds a
  column, an index or a foreign key to a table of the shop goes to `POST /api/_action/zx-bus/schema`
  (only for an active app of the bus; one statement, no comments, nothing that drops, changes or
  renames). `INSERT ... SELECT`, writes to mapping tables, `DROP`, `MODIFY` and `RENAME` are refused
  with their text, and that migration is tried again on the next start. A migration that fails is
  tried again too, so a right the app gets later counts. A column added this way is in the shop's
  database, not in its DAL: the plugin's entity extension for it runs in the host, so the shop's
  API and templates do not show the field.
- **A plugin that catches every `Throwable`** also catches the host's `Pending` (the signal that a
  round has to ask the shop first). The round is still asked again with the answer, so the result
  is right, but the plugin's own handler runs once: the closed-source plugin logs "invoice mail address not
  applied" in that first round.
- **Services of the shop are named, not inferred per call.** Only services the plugin's
  `services.xml` injects are listed; a service it pulls from the container at runtime is not. A
  value class of Shopware is recognized by its shape (concrete, no handle, no destructor, no
  service of the container), not from a list.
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
