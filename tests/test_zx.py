"""Run with:  python3 -m unittest discover -s tests -v"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import copy  # noqa: E402

from zx import lean, liftxml, phpscan, schemas, studio, veyndo  # noqa: E402
from zx.apply import apply  # noqa: E402
from zx.cloud import project, summarise  # noqa: E402
from zx.compile import compile_graph  # noqa: E402
from zx.decompile import decompile  # noqa: E402
from zx.report import conflicts, html_report, stats  # noqa: E402
from zx.patch import apply_ops, config_ops  # noqa: E402
from zx.source import bundle_bytes, load, load_bundle, zip_bytes  # noqa: E402
from zx.verify import roundtrip  # noqa: E402
from zx.xmlcodec import X, canon_tree, serialize  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")
APP = os.path.join(FIX, "SwagExampleApp")
PLUGIN = os.path.join(FIX, "SwagExamplePlugin")


def graph(path):
    name, files, root = load(path)
    return decompile(files, name, root), files


class RoundTrip(unittest.TestCase):
    def check(self, files, name="x", lifted=None):
        proof, g = roundtrip(files, name)
        self.assertTrue(proof["identical"], proof)
        self.assertTrue(proof["modelComplete"], proof)
        self.assertEqual(sorted(g.files), sorted(files), "every source file has a file entry")
        if lifted is not None:
            self.assertEqual(proof["lifted"], lifted)
        return proof, g

    def test_app_is_byte_identical(self):
        name, files, _ = load(APP)
        _, g = self.check(files, name, lifted=5)
        self.assertEqual(g.meta["origin"], "shopware-app")
        self.assertEqual(g.meta["name"], "SwagExampleApp")
        self.assertEqual(g.meta["version"], "1.4.0")

    def test_plugin_is_byte_identical(self):
        name, files, _ = load(PLUGIN)
        _, g = self.check(files, name, lifted=3)
        self.assertEqual(g.meta["origin"], "shopware-plugin")
        self.assertEqual(g.meta["name"], "SwagExamplePlugin")

    def test_zip_with_top_level_folder(self):
        _, files, _ = load(PLUGIN)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "upload.zip")
            with open(path, "wb") as fh:
                fh.write(zip_bytes(files, "SwagExamplePlugin"))
            name, loaded, root = load(path)
        self.assertEqual((name, root), ("SwagExamplePlugin", "SwagExamplePlugin"))
        self.assertEqual(loaded, files)

    def test_bundle_is_deterministic(self):
        _, files, _ = load(APP)
        self.assertEqual(bundle_bytes(decompile(files, "a")), bundle_bytes(decompile(files, "a")))

    def test_comments_survive_when_nothing_changed(self):
        g, files = graph(APP)
        self.assertIn(b"This comment must survive", compile_graph(g)["manifest.xml"])


class Model(unittest.TestCase):
    """The lifted model is what drives the output, not the carried bytes."""

    def test_edit_add_and_delete(self):
        g, files = graph(APP)
        hook = g.nodes["app.webhook:product-written"]
        hook.config["url"] = "https://new.example.com/hook"
        added = g.add("app.webhook", "remote", "stock", {"name": "stock", "url": "https://new.example.com/stock",
                                                         "event": "product.deleted"})
        added.files.append("manifest.xml")
        del g.nodes["app.webhook:order-placed"]
        out = compile_graph(g)["manifest.xml"].decode()
        self.assertIn('url="https://new.example.com/hook"', out)
        self.assertIn('name="stock"', out)
        self.assertNotIn("order-placed", out)
        self.assertNotIn("This comment must survive", out, "an edited file is regenerated")
        self.assertIn("<future-section", out, "unknown sections are kept")
        # everything else is untouched
        for path, data in files.items():
            if path != "manifest.xml":
                self.assertEqual(compile_graph(g)[path], data)

    def test_new_section_lands_in_schema_order(self):
        g, _ = graph(PLUGIN)
        app, _, _ = project(g)
        tags = [c[0] for c in canon_tree(compile_graph(app)["manifest.xml"])[4]]
        order = schemas.MANIFEST.order
        self.assertEqual(tags, sorted(tags, key=order.index))

    def test_typed_config_is_readable(self):
        g, _ = graph(APP)
        meta = g.first("app.meta").config
        self.assertEqual(meta["label"], {"default": "Example app", "de-DE": "Beispiel-App"})
        pay = g.first("app.payment-method").config
        self.assertEqual(pay["pay-url"], "https://pay.example.com/pay")
        self.assertEqual(g.first("app.permissions").config["read"], ["product", "order"])

    def test_effects_and_validation(self):
        g, _ = graph(APP)
        self.assertIn("event:subscribe:product.written", g.nodes["app.webhook:product-written"].effects)
        self.assertIn("dal:read:custom_entity_blog",
                      g.nodes["app.script:product-page-loaded/add-data.twig"].effects)
        tpl = g.by_kind("storefront.template")[0]
        self.assertIn("twig:block:@Storefront/storefront/page/product-detail/index.html.twig"
                      "#page_product_detail_headline", tpl.effects)
        codes = [d["code"] for d in g.diagnostics]
        self.assertIn("WEBHOOK_PERMISSION", codes)   # customer.written without read on customer
        self.assertIn("SECRET_IN_MANIFEST", codes)
        self.assertIn("customer", " ".join(g.surface()["event"]))


class Extending(unittest.TestCase):
    def test_a_new_capability_is_one_schema_entry(self):
        from zx.ir import Graph
        from zx.liftxml import Entry, FileSchema
        from zx.xmlcodec import Spec
        schema = FileSchema("demo", "manifest", "app.fragment", each={
            "future-section": {"thing": Entry("app.thing", "declarative", Spec(attrs=["id"], text="value"))}})
        with open(os.path.join(APP, "manifest.xml"), "rb") as fh:
            data = fh.read()
        g = Graph()
        entry = liftxml.lift(g, "manifest.xml", data, schema)
        thing = g.first("app.thing")
        self.assertEqual(thing.config, {"id": "1", "value": "not known to any schema"})
        thing.config["value"] = "now typed and editable"
        self.assertIn(b'<thing id="1">now typed and editable</thing>', liftxml.emit(g, "manifest.xml", entry, schema))


class Php(unittest.TestCase):
    def setUp(self):
        self.g, _ = graph(PLUGIN)
        self.ns = "php:Swag\\ExamplePlugin\\"

    def test_roles(self):
        kinds = dict((n.id[len(self.ns):], n.kind) for n in self.g.nodes.values() if n.id.startswith(self.ns))
        self.assertEqual(kinds["SwagExamplePlugin"], "php.plugin-class")
        self.assertEqual(kinds["Subscriber\\OrderSubscriber"], "php.subscriber")
        self.assertEqual(kinds["Core\\Content\\Bundle\\BundleDefinition"], "php.entity-definition")
        self.assertEqual(kinds["Core\\Content\\Bundle\\BundleEntity"], "php.entity")
        self.assertEqual(kinds["Core\\Content\\Bundle\\BundleCollection"], "php.collection")
        self.assertEqual(kinds["Migration\\Migration1700000000CreateBundle"], "php.migration")
        self.assertEqual(kinds["Storefront\\Controller\\BundleController"], "php.controller")
        self.assertEqual(kinds["Service\\PriceDecorator"], "php.decorator")
        self.assertEqual(kinds["ScheduledTask\\SyncTask"], "php.scheduled-task")
        self.assertEqual(kinds["ScheduledTask\\SyncTaskHandler"], "php.task-handler")
        self.assertEqual(kinds["Service\\ErpClient"], "php.service")

    def test_subscribed_events(self):
        events = self.g.nodes[self.ns + "Subscriber\\OrderSubscriber"].config["events"]
        got = [(e["event"], e["method"], e["priority"]) for e in events]
        self.assertEqual(got, [
            ("checkout.order.placed", "onOrderPlaced", 100),
            ("product.written", "onProductWritten", 0),
            ("product.loaded", "onProductLoaded", 10),
            ("product.loaded", "enrich", 0),
            ("class:Shopware\\Storefront\\Page\\Product\\ProductPageLoadedEvent", "onProductPage", 0),
            ("swag_bundle.synced", "onSynced", 0),
            ("customer.deleted", "onCustomerDeleted", 0),
        ])

    def test_routes_entity_migration_task(self):
        n = self.g.nodes
        routes = n[self.ns + "Storefront\\Controller\\BundleController"].config["routes"]
        self.assertEqual([(r["path"], r["methods"], r["scope"]) for r in routes],
                         [("/bundle/{id}", ["GET"], ["storefront"]),
                          ("/bundle/{id}/delete", ["POST"], ["storefront"])])
        ent = n[self.ns + "Core\\Content\\Bundle\\BundleDefinition"].config["entity"]
        self.assertEqual(ent["name"], "swag_bundle")
        self.assertEqual([f["type"] for f in ent["fields"]],
                         ["IdField", "StringField", "FloatField", "BoolField", "FkField", "ManyToOneAssociationField"])
        self.assertEqual(ent["fields"][1]["flags"], ["Required", "ApiAware"])
        mig = n[self.ns + "Migration\\Migration1700000000CreateBundle"].config["migration"]
        self.assertEqual(mig, {"timestamp": 1700000000, "tables": ["create swag_bundle"]})
        self.assertEqual(n[self.ns + "ScheduledTask\\SyncTask"].config["task"],
                         {"name": "swag_example.sync", "interval": 3600})

    def test_effects(self):
        n = self.g.nodes
        erp = n[self.ns + "Service\\ErpClient"].effects
        for e in ("net:out:*", "net:out:erp.example.com", "config:read", "config:write"):
            self.assertIn(e, erp)
        sub = n[self.ns + "Subscriber\\OrderSubscriber"].effects
        self.assertIn("dal:read:swag_bundle", sub)
        self.assertIn("dal:write:product", sub)
        self.assertNotIn("dal:read:bundle", sub, "explicit service arguments win over variable names")
        self.assertIn("service:decorate:Shopware\\Core\\Content\\Product\\SalesChannel\\Price\\ProductPriceCalculator",
                      n[self.ns + "Service\\PriceDecorator"].effects)
        self.assertIn("di:dynamic", n[self.ns + "SwagExamplePlugin"].effects)
        admin = self.g.first("admin.bundle")
        self.assertEqual(admin.tier, "native")
        self.assertIn("admin:override:sw-product-detail-base", admin.effects)

    def test_tokenizer_edge_cases(self):
        src = r'''<html><?php
        namespace A\B;
        use X\{Y, Z as W};
        use function strlen;
        #[Attr(name: 'n', list: ['a' => 1, 'b' => [2, 3]])]
        final class C extends Y implements W, \Q\R {
            const A = 'it\'s', B = 2;
            /** @Route("/doc/{id}", name="doc.route", methods={"GET", "POST"}) */
            public function doc() { $x = "a {$b} } \" c"; $h = <<<EOT
              } not a brace 'x'
              EOT; return fn() => new class { function inner() {} }; }
            # comment with } brace
            abstract protected function later(?int $a = null, string ...$rest): ?array;
        }
        ?> trailing <?= $x ?>'''
        f = phpscan.scan(src)
        self.assertEqual(f.namespace, "A\\B")
        self.assertEqual(f.uses, {"Y": "X\\Y", "W": "X\\Z"})
        c = f.classes[0]
        self.assertEqual((c.name, c.extends, c.implements), ("C", ["X\\Y"], ["X\\Z", "Q\\R"]))
        self.assertEqual(sorted(c.methods), ["doc", "later"])
        self.assertEqual(c.consts["A"], "it's")
        self.assertEqual(c.attrs[0][1].get("list").get("b").values(), [2, 3])
        self.assertEqual(phpscan.routes_of(c)[0]["methods"], ["GET", "POST"])
        self.assertEqual(c.methods["later"].params, [("int", "$a"), ("string", "$rest")])


class Totality(unittest.TestCase):
    """No input may make the decompiler fail, hang or lose a byte."""

    ATOMS = ["<?php", "?>", "<?=", "namespace", "use", "class", "interface", "trait", "enum", "function", "const",
             "new", "return", "extends", "implements", "abstract", "static", "public", "as", "array", "fn", "match",
             "A", "B\\C", "\\D\\E", "self", "Foo", "getSubscribedEvents", "defineFields", "StringField", "Route",
             "$a", "$this", "'s'", '"d {$x}"', "'un", '"un', "<<<EOT\n x\nEOT", "<<<'N'\n", "<<<", "1", "0x1F",
             "1.5e3", "{", "}", "(", ")", "[", "]", "#[", ";", ",", "=>", "::", "->", "?->", "=", ":", "...", ".",
             "&", "|", "-", "//c\n", "#c\n", "/* c */", '/** @Route("/x", name="n") */', "/*", "`", "\n", " ",
             "\\", "$", "@", "\x00", "\u00e4"]

    def test_scanner_terminates_on_random_php(self):
        import signal

        class Hang(BaseException):      # not an Exception: nothing may swallow it
            pass

        def alarm(*_):
            raise Hang()

        rnd = random.Random(99)
        comp = json.dumps({"type": "shopware-platform-plugin", "extra": {"shopware-plugin-class": "A\\P"},
                           "autoload": {"psr-4": {"A\\": "src/"}}}).encode()
        old = signal.signal(signal.SIGALRM, alarm)
        try:
            for i in range(400):
                files = {"composer.json": comp}
                for j in range(4):
                    body = " ".join(rnd.choice(self.ATOMS) for _ in range(rnd.randint(1, 150)))
                    files["src/F%d.php" % j] = ("<?php " + body).encode("utf-8")
                signal.setitimer(signal.ITIMER_REAL, 10.0)
                try:
                    proof, g = roundtrip(files, "fuzz")
                except Hang:
                    self.fail("decompiler did not terminate on:\n%r" % files)
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                self.assertTrue(proof["identical"])
                self.assertEqual([d for d in g.diagnostics if d["code"] == "SCAN_FAILED"], [])
        finally:
            signal.signal(signal.SIGALRM, old)

    def test_unreadable_const_does_not_hang(self):
        f = phpscan.scan("<?php class A { const B\\C 's' = 5; const OK = 1; function f() {} }")
        self.assertEqual(f.classes[0].consts.get("OK"), 1)
        self.assertIn("f", f.classes[0].methods)

    def test_broken_and_unknown_content(self):
        files = {
            "manifest.xml": b"<manifest><meta><name>Broken</name></meta><webhooks><webhook",
            "Resources/entities.xml": b"<entities><entity name='ce_x'>text<fields/>tail</entity></entities>",
            "Resources/flow.xml": b"<wrong-root/>",
            "Resources/config/config.xml": b"\xff\xfe not xml at all",
            "Resources/scripts/cart/x.twig": b"{% if %}{{ unterminated",
            "Resources/snippet/de-DE.json": b"{ not json",
            "weird name (1) \xc3\xa4.bin": bytes(range(256)),
            "empty": b"",
        }
        proof, g = roundtrip(files, "Broken")
        self.assertTrue(proof["identical"], proof)
        self.assertEqual(proof["lifted"], 0)
        self.assertEqual([d["code"] for d in g.diagnostics].count("LIFT_FALLBACK"), 4)

    def test_broken_php_and_composer(self):
        files = {
            "composer.json": json.dumps({"type": "shopware-platform-plugin",
                                         "extra": {"shopware-plugin-class": "A\\B"},
                                         "autoload": {"psr-4": {"A\\": ""}}}).encode(),
            "B.php": b"<?php namespace A; class B extends \\Shopware\\Core\\Framework\\Plugin {",
            "C.php": b"<?php class { function ( [[[ 'unterminated",
            "D.php": b"no php here",
            "E.php": b"<?php\n" + b"[" * 5000,
            "Resources/config/services.xml": b"<container><services><service/></services></container>",
        }
        proof, g = roundtrip(files, "P")
        self.assertTrue(proof["identical"], proof)
        self.assertEqual(g.nodes["php:A\\B"].kind, "php.plugin-class")

    def test_not_an_extension(self):
        proof, g = roundtrip({"a.txt": b"hello", "b/c.dat": b"\x00\x01"}, "misc")
        self.assertTrue(proof["identical"])
        self.assertEqual(g.meta["origin"], "unknown")
        self.assertLess(stats(g)["understood"], 1.0)

    def test_random_manifests(self):
        """Random XML through the manifest schema: either the model reproduces
        the document, or the file falls back to carried. Never a difference."""
        rnd = random.Random(20261207)
        known = ["meta", "setup", "admin", "permissions", "webhooks", "custom-fields", "cookies", "payments",
                 "name", "label", "webhook", "module", "read", "create", "cookie", "group", "payment-method",
                 "identifier", "pay-url", "action-button", "custom-field-set", "fields", "entries", "zzz", "x-y"]
        attrs = ["name", "url", "event", "lang", "source", "action", "odd", "xsi:t"]

        def tree(depth):
            x = X(rnd.choice(known))
            for a in rnd.sample(attrs, rnd.randint(0, 3)):
                x.attrs[a] = rnd.choice(["", "v", "a b", "<&\">", "ä中", "default", "de-DE"])
            if depth > 0 and rnd.random() < 0.75:
                x.children = [tree(depth - 1) for _ in range(rnd.randint(0, 5))]
            if not x.children and rnd.random() < 0.6:
                x.text = rnd.choice(["t", " padded ", "x\ny", "&amp;", "0", "ü"])
            return x

        lifted = fallback = 0
        for _ in range(400):
            root = X("manifest", children=[tree(4) for _ in range(rnd.randint(0, 8))])
            data = serialize(root, {"xsi": schemas.XSI})
            proof, g = roundtrip({"manifest.xml": data}, "Fuzz")
            self.assertTrue(proof["identical"])
            self.assertTrue(proof["modelComplete"])
            if g.files["manifest.xml"]["mode"] == "lifted":
                lifted += 1
                regen = liftxml.emit(g, "manifest.xml", g.files["manifest.xml"], schemas.MANIFEST)
                self.assertEqual(canon_tree(regen), canon_tree(data))
            else:
                fallback += 1
        self.assertEqual((lifted, fallback), (400, 0))

    def test_random_documents_in_every_schema(self):
        """The same property for each file format, including a default namespace."""
        from zx.decompile import _make_service
        from zx.ir import Graph
        from zx.xmlcodec import XmlUnsupported
        rnd = random.Random(7)
        cases = [(schemas.ENTITIES, {}, None), (schemas.FLOW, {}, None), (schemas.CMS, {}, None),
                 (schemas.CONFIG, {}, None), (schemas.FLOW_LEGACY, {}, None),
                 (schemas.SERVICES, {"": "http://symfony.com/schema/dic/services"}, _make_service)]
        for schema, ns, make in cases:
            tags = [schema.root, "odd", "name", "label", "title"]
            for section, members in schema.each.items():
                tags += [section] + list(members)
            tags += list(schema.one) + list(schema.items)
            for entry in schema.by_kind.values():
                tags += list(entry[2].spec.fields)

            def tree(depth):
                x = X(rnd.choice(tags))
                for a in rnd.sample(["id", "name", "type", "class", "lang", "decorates", "odd"], rnd.randint(0, 3)):
                    x.attrs[a] = rnd.choice(["", "v", "A\\B", "default", "de-DE", "<&>"])
                if depth > 0 and rnd.random() < 0.8:
                    x.children = [tree(depth - 1) for _ in range(rnd.randint(0, 5))]
                if not x.children and rnd.random() < 0.6:
                    x.text = rnd.choice(["t", " p ", "0", "\u00fc", "%param%"])
                return x

            lifted = 0
            for _ in range(200):
                data = serialize(X(schema.root, children=[tree(4) for _ in range(rnd.randint(0, 6))]), ns)
                g = Graph()
                try:
                    entry = liftxml.lift(g, "f.xml", data, schema, make)
                except XmlUnsupported:
                    self.assertEqual(g.nodes, {}, "a failed lift leaves nothing behind")
                    continue
                lifted += 1
                self.assertEqual(canon_tree(liftxml.emit(g, "f.xml", entry, schema)), canon_tree(data))
            self.assertEqual(lifted, 200, schema.name)


class Cloud(unittest.TestCase):
    def setUp(self):
        self.g, _ = graph(PLUGIN)
        self.app, self.plan, self.contract = project(self.g, "https://b.example.com")
        self.out = compile_graph(self.app)
        self.verdict = dict((p["node"].split("\\")[-1], p["verdict"]) for p in self.plan)

    def test_projection_is_a_liftable_app(self):
        proof, g = roundtrip(self.out, "projected")
        self.assertTrue(proof["identical"] and proof["modelComplete"])
        self.assertEqual(g.meta["origin"], "shopware-app")
        self.assertEqual(proof["lifted"], 3)   # manifest, entities, config
        self.assertEqual([d for d in g.diagnostics if d["level"] == "error"], [])

    def test_manifest_content(self):
        hooks = dict((n.config["event"], n.config["url"]) for n in self.app.by_kind("app.webhook"))
        self.assertEqual(sorted(hooks), ["app.deleted", "app.installed", "checkout.order.placed",
                                         "customer.deleted", "product.written"])
        self.assertEqual(hooks["product.written"], "https://b.example.com/webhook/product-written")
        perms = self.app.first("app.permissions").config
        self.assertIn("product", perms["read"])
        self.assertIn("customer", perms["read"])
        self.assertIn("custom_entity_swag_bundle", perms["delete"])
        self.assertNotIn("app", perms["read"])
        ent = self.app.first("app.custom-entity").config
        self.assertEqual(ent["name"], "custom_entity_swag_bundle")
        self.assertEqual(ent["fields"]["string"], {"@name": "name", "@required": "true", "@store-api-aware": "true"})
        self.assertEqual(ent["fields"]["many-to-one"]["@reference"], "product")

    def test_verdicts(self):
        v = self.verdict
        self.assertEqual(v["BundleDefinition"], "partial")
        self.assertEqual(v["OrderSubscriber"], "blocked")       # product.loaded has no async equivalent
        self.assertEqual(v["PriceDecorator"], "blocked")
        self.assertEqual(v["BundleController"], "manual")
        self.assertEqual(v["ErpClient"], "remote")
        self.assertEqual(v["Migration1700000000CreateBundle"], "auto")
        self.assertEqual(v["admin.bundle:administration"], "blocked")
        self.assertEqual(v["residual:legacy"], "manual")
        s = summarise(self.plan)
        self.assertFalse(s["cloudReady"])
        self.assertEqual(sum(s["counts"].values()), len(self.g.nodes), "every capability has a verdict")

    def test_contract_names_the_original_handlers(self):
        placed = [w for w in self.contract["webhooks"] if w["event"] == "checkout.order.placed"][0]
        self.assertEqual(placed["handlers"][0]["method"], "onOrderPlaced")
        self.assertEqual(self.contract["jobs"][0]["interval"], 3600)

    def test_an_app_projects_to_itself(self):
        g, _ = graph(APP)
        app, plan, _ = project(g)
        self.assertIs(app, g)
        self.assertTrue(summarise(plan)["cloudReady"])


class Tools(unittest.TestCase):
    def test_conflicts(self):
        a, _ = graph(PLUGIN)
        b, _ = graph(PLUGIN)
        found = conflicts(a, b)
        what = set((c["severity"], c["what"]) for c in found)
        self.assertIn(("hard", "route"), what)
        self.assertIn(("hard", "entity"), what)
        self.assertIn(("order", "decorated service"), what)
        self.assertIn(("order", "template block"), what)
        self.assertEqual(conflicts(a, graph(APP)[0]), [])

    def test_report_and_cli(self):
        g, files = graph(PLUGIN)
        proof, _ = roundtrip(files, "p")
        app, plan, contract = project(g)
        page = html_report(g, proof, plan, contract).decode()
        self.assertIn("OrderSubscriber", page)
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "zx", "recompile", PLUGIN, "-o", tmp],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            made = sorted(os.listdir(tmp))
            for suffix in (".zx", ".roundtrip.zip", ".cloud-app.zip", ".backend-contract.json", ".report.html"):
                self.assertIn("SwagExamplePlugin" + suffix, made)
            # .zx -> package again, from the stored bundle only
            out = os.path.join(tmp, "again")
            r = subprocess.run([sys.executable, "-m", "zx", "compile",
                                os.path.join(tmp, "SwagExamplePlugin.zx"), "-o", out],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            _, again, _ = load(out)
            self.assertEqual(again, files)


class RouteMethods(unittest.TestCase):
    def test_methods_given_as_constants(self):
        src = """<?php
namespace Acme;
use Symfony\\Component\\HttpFoundation\\Request;
use Symfony\\Component\\Routing\\Attribute\\Route;
class CartRoute {
    #[Route('/api/cart/{token}', name: 'api.cart.put', methods: [Request::METHOD_PUT, 'PATCH'])]
    public function update() {}
}
"""
        cls = phpscan.scan(src).classes[0]
        self.assertEqual([r["methods"] for r in phpscan.routes_of(cls)], [["PUT", "PATCH"]])


class DependencyInjection(unittest.TestCase):
    def test_php_configurator(self):
        f = phpscan.scan("""<?php
namespace Symfony\\Component\\DependencyInjection\\Loader\\Configurator;
use Acme\\Plugin\\Service\\Mailer;
use Acme\\Plugin\\Service\\PriceDecorator;
use Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator;
return static function (ContainerConfigurator $container): void {
    $parameters = $container->parameters();
    $parameters->set('acme.mode', 'live');
    $services = $container->services();
    $services->set(Mailer::class)->args([service('product.repository'), service(PriceDecorator::class)])
        ->tag('kernel.event_subscriber');
    $services->set(PriceDecorator::class)->decorate(QuantityPriceCalculator::class)->args([service('.inner')]);
};
""")
        found = dict((s["id"], s) for s in phpscan.di_services(f))
        self.assertEqual(sorted(found), ["Acme\\Plugin\\Service\\Mailer", "Acme\\Plugin\\Service\\PriceDecorator"])
        mailer = found["Acme\\Plugin\\Service\\Mailer"]
        self.assertEqual(mailer["tags"], ["kernel.event_subscriber"])
        self.assertEqual(mailer["refs"], ["product.repository", "Acme\\Plugin\\Service\\PriceDecorator"])
        self.assertEqual(found["Acme\\Plugin\\Service\\PriceDecorator"]["decorates"],
                         "Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator")

    def test_yaml(self):
        found = phpscan.di_yaml_services("""parameters:
    acme.mode: live
services:
    _defaults:
        autowire: true
    Acme\\Plugin\\Service\\PriceDecorator:
        decorates: Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator
        arguments: ['@.inner', '@product.repository']
        tags:
            - { name: kernel.event_subscriber }
""")
        ids = dict((s["id"], s) for s in found)
        self.assertIn("Acme\\Plugin\\Service\\PriceDecorator", ids)
        self.assertEqual(ids["Acme\\Plugin\\Service\\PriceDecorator"]["decorates"],
                         "Shopware\\Core\\Checkout\\Cart\\Price\\QuantityPriceCalculator")
        self.assertNotIn("_defaults", ids)


class LeanBridge(unittest.TestCase):
    """ZX graph -> LeanUI SpecGraph and Lean 4 -> edited -> ZX graph -> package."""
    PORTS = {"lean_type": (("deps",), ("type",)), "lean_def": (("deps", "in"), ("fn", "out")),
             "lean_theorem": (("deps",), ("proof", "proved")),
             # LeanUI view, view-model and domain nodes (packages/core/src/graph/ports.ts)
             "container": (("parent", "style"), ("children",)), "card": (("parent", "style"), ("children",)),
             "text": (("text", "parent", "style", "res"), ()), "badge": (("text", "parent", "style", "res"), ()),
             "input": (("value", "parent"), ()), "select": (("value", "parent"), ()),
             "textarea": (("value", "parent"), ()), "toggle": (("checked", "parent"), ()),
             "button": (("disabled", "parent", "style", "res"), ("onClick",)),
             "table": (("rows", "parent"), ("onAction",)), "state": (("mutate",), ("val",)),
             "collection": (("mutate",), ("items", "count")),
             "service_class": (("contract", "members", "inject", "data"), ("service", "result")),
             "service_contract": (("members", "models"), ("contract",)),
             "domain_entity": (("members", "deps", "res"), ("model", "schema"))}

    def export(self, path):
        g, files = graph(path)
        doc, m = lean.specgraph(g)
        return g, files, doc, m, lean.lean_source(doc)

    def open_goals(self, doc):
        return sorted(o["name"] for o in lean.obligations(doc) if not o["proved"])

    def test_document_is_a_leanui_specgraph(self):
        for path in (APP, PLUGIN):
            _, _, doc, _, _ = self.export(path)
            self.assertEqual(sorted(doc), ["edges", "nodes", "title"])
            ids = [n["id"] for n in doc["nodes"]]
            self.assertEqual(len(ids), len(set(ids)))
            by_id = dict((n["id"], n) for n in doc["nodes"])
            for n in doc["nodes"]:
                for key in ("id", "category", "kind", "name", "x", "y"):
                    self.assertIn(key, n)
                self.assertRegex(n["name"] if n["kind"] != "group" else "g", r"^[A-Za-z_][A-Za-z0-9_]*$")
            for e in doc["edges"]:
                a, b = by_id[e["fromNode"]], by_id[e["toNode"]]
                self.assertIn(e["fromPort"], self.PORTS[a["kind"]][1])
                self.assertIn(e["toPort"], self.PORTS[b["kind"]][0])
            json.dumps(doc)

    def test_both_spellings_read_back_the_same(self):
        for path, source, target in ((APP, 34, 34), (PLUGIN, 25, 16)):
            g, _, doc, m, text = self.export(path)
            a, b = lean.read(doc), lean.read(text)
            self.assertEqual(a, b)
            self.assertEqual((len(a["source"]), len(a["target"])), (source, target))
            self.assertEqual(sorted(c["ref"] for c in a["caps"].values() if c["def"] in a["source"]), sorted(g.nodes))
            for c in m["source"]:
                self.assertEqual(a["caps"][c["def"]]["props"], [tuple(p) for p in c["props"]])

    def test_obligations(self):
        _, _, doc, _, _ = self.export(PLUGIN)
        self.assertEqual(self.open_goals(doc), ["everything_is_understood", "migration_is_complete"])
        g, _, doc, _, _ = self.export(APP)
        self.assertIn("data_access_is_granted", self.open_goals(doc))     # the validator finds the same gap
        self.assertIn("WEBHOOK_PERMISSION", [d["code"] for d in g.diagnostics])

    def test_unedited_document_changes_nothing(self):
        for path in (APP, PLUGIN):
            g, files, doc, _, text = self.export(path)
            for document in (doc, text):
                result = apply(g, document)
                self.assertEqual(result["log"], [])
                self.assertEqual(compile_graph(g), files)

    def test_edit_props_closes_an_obligation(self):
        g, _, doc, m, text = self.export(APP)
        reads = [p for p in next(c for c in m["source"] if c["kind"] == "app.permissions")["props"]
                 if p[0].startswith("read.")]
        last = '("%s", "%s")' % reads[-1]
        edited = text.replace(last, last + ',\n      ("read.%d", "customer")' % len(reads), 1)
        self.assertNotEqual(edited, text)
        result = apply(g, edited)
        self.assertEqual([entry[0] for entry in result["log"]], ["set"])
        self.assertIn(b"<read>customer</read>", compile_graph(g)["manifest.xml"])
        self.assertNotIn("data_access_is_granted", self.open_goals(result["document"]))

    def test_add_and_remove_capabilities(self):
        g, files, doc, m, text = self.export(APP)
        cookie = next(c for c in m["source"] if c["kind"] == "app.cookie")
        hook = """
def cap_webhook_stock : ZxCap :=
  { key := 99, ref := "app.webhook:stock-changed", kind := "app.webhook", tier := .tRemote, verdict := .vAuto,
    props := [("name", "stock-changed"), ("url", "https://backend.example/hook/stock"),  -- a comment
              ("event", "product.written")],
    events := [], needs := [], grants := [] }

"""
        edited = text.replace("def zxSource : List ZxCap :=\n  [\n", hook + "def zxSource : List ZxCap :=\n  [\n    cap_webhook_stock,\n")
        edited = edited.replace(cookie["def"] + ",", "", 1)
        result = apply(g, edited)
        self.assertEqual(sorted(entry[0] for entry in result["log"]), ["added", "removed"])
        manifest = compile_graph(g)["manifest.xml"].decode()
        self.assertIn('<webhook name="stock-changed" url="https://backend.example/hook/stock" event="product.written"/>',
                      manifest)
        self.assertNotIn(cookie["props"][0][1], manifest)
        again = decompile(compile_graph(g), "again")                 # the edited package is a valid app again
        self.assertIn("stock-changed", [n.config.get("name") for n in again.by_kind("app.webhook")])
        self.assertEqual(len(again.by_kind("app.cookie")), len(decompile(files, "x").by_kind("app.cookie")) - 1)

    def test_a_verdict_without_the_work_reopens_an_obligation(self):
        g, _, doc, _, text = self.export(PLUGIN)
        claim = text.replace('kind := "php.subscriber",\n    tier := ZxTier.tNative,\n    verdict := ZxVerdict.vBlocked',
                             'kind := "php.subscriber",\n    tier := ZxTier.tNative,\n    verdict := ZxVerdict.vAuto')
        self.assertNotEqual(claim, text)
        result = apply(g, claim)
        self.assertEqual([entry[0] for entry in result["log"]], ["verdict"])
        self.assertIn("no_event_is_lost", self.open_goals(result["document"]))

    def test_work_on_the_target_is_kept_in_the_bundle(self):
        g, files, doc, _, text = self.export(PLUGIN)
        script = """
def app_script_bundle : ZxCap :=
  { key := 90, ref := "app.script:storefront-bundle/bundle.twig", kind := "app.script", tier := ZxTier.tSandbox,
    verdict := ZxVerdict.vAuto,
    props := [("file", "storefront-bundle/bundle.twig"), ("source", "{% set x = \\"a\\\\b\\" %}\\n")],
    events := [], needs := [], grants := [] }

"""
        edited = text.replace("def zxTarget : List ZxCap :=\n  [\n", script + "def zxTarget : List ZxCap :=\n  [\n    app_script_bundle,\n")
        edited = edited.replace('kind := "php.controller",\n    tier := ZxTier.tNative,\n    verdict := ZxVerdict.vManual',
                                'kind := "php.controller",\n    tier := ZxTier.tNative,\n    verdict := ZxVerdict.vAuto')
        apply(g, edited)
        self.assertEqual(compile_graph(g), files)                    # the plugin itself is untouched
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.zx")
            with open(path, "wb") as fh:
                fh.write(bundle_bytes(g))
            stored = load_bundle(path)
        app, plan, _ = project(stored)
        self.assertEqual(compile_graph(app)["Resources/scripts/storefront-bundle/bundle.twig"], b'{% set x = "a\\b" %}\n')
        self.assertEqual([p["verdict"] for p in plan if p["kind"] == "php.controller"], ["auto"])
        doc2, _ = lean.specgraph(stored, plan, app)
        self.assertEqual(apply(stored, doc2)["log"], [])             # and the next export is stable

    def test_props_derived_from_code_are_read_only(self):
        g, files, doc, m, text = self.export(PLUGIN)
        cap = next(c for c in m["source"] if c["kind"] == "php.migration")
        self.assertFalse(cap["editable"])
        edited = text.replace('("%s", "%s")' % (cap["props"][0][0], cap["props"][0][1].replace("\\", "\\\\")),
                              '("%s", "changed")' % cap["props"][0][0], 1)
        self.assertNotEqual(edited, text)
        result = apply(g, edited)
        self.assertEqual([entry[0] for entry in result["log"]], ["skipped"])
        self.assertEqual(compile_graph(g), files)

    def test_lean_text(self):
        self.assertEqual(lean.ident("opaque"), "opaque_")
        self.assertEqual(lean.ident("9 lives-left"), "_9_lives_left")
        self.assertEqual(lean.parse_term('{ a := [("x", "y"), ("z", "\\"q\\"")], t := ZxTier.tRemote, n := 3 } -- c'),
                         {"a": [("x", "y"), ("z", '"q"')], "t": ("name", "ZxTier.tRemote"), "n": 3})
        with self.assertRaises(lean.LeanSyntax):
            lean.read("def zxSource : List ZxCap :=\n  [\n\ndef broken : ZxCap :=\n  { ref := }\n")
        rnd = random.Random(7)
        alphabet = 'ab\\"\'\n\t\r {}[](),:=-/äß€\x00\x1f\x7f'
        for _ in range(500):
            value = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 24)))
            self.assertEqual(lean.parse_term(lean.lstr(value)), value)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = lambda *args: subprocess.run([sys.executable, "-m", "zx"] + list(args), cwd=ROOT,
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(run("recompile", PLUGIN, "-o", tmp).returncode, 0)
            base = os.path.join(tmp, "SwagExamplePlugin")
            for suffix in (".leanui.json", ".lean"):
                self.assertTrue(os.path.exists(base + suffix))
            out = os.path.join(tmp, "applied")
            r = run("apply", base + ".zx", base + ".lean", "-o", out)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            self.assertIn("no changes", r.stdout.decode())
            with open(base + ".roundtrip.zip", "rb") as a, open(os.path.join(out, "SwagExamplePlugin.zip"), "rb") as b:
                self.assertEqual(a.read(), b.read())


class ShopwareView(unittest.TestCase):
    """The Shopware part of the document: LeanUI view nodes, edited in the Studio, read back into the package."""

    def export(self, path):
        g, files = graph(path)
        doc, m = lean.specgraph(g)
        return g, files, copy.deepcopy(doc), m

    @staticmethod
    def node(doc, name):
        return next(n for n in doc["nodes"] if n["name"] == name)

    @staticmethod
    def add(doc, parent, node):
        node = dict(node, id="studio_%d" % len(doc["nodes"]), name="new%d" % len(doc["nodes"]), x=0, y=0)
        doc["nodes"].append(node)
        doc["edges"].append({"id": "s%d" % len(doc["edges"]), "fromNode": parent["id"], "fromPort": "children",
                             "toNode": node["id"], "toPort": "parent"})

    def test_what_the_studio_checks(self):
        for path in (APP, PLUGIN):
            _, _, doc, m = self.export(path)
            by_id = dict((n["id"], n) for n in doc["nodes"])
            names = [n["name"] for n in doc["nodes"] if n["kind"] in ("state", "collection")]
            self.assertEqual(len(names), len(set(names)))                          # LEAN002
            for n in doc["nodes"]:
                if n["kind"] in ("input", "textarea", "select", "toggle", "button", "badge"):
                    self.assertTrue(n["label"].strip(), n)                         # A11Y002
                if n["kind"] == "state":                                           # INIT001
                    self.assertRegex(n["initValue"], {"Int": r"^-?\d+$", "Bool": r"^(true|false)$"}.get(n["leanType"], r"(?s).*"))
                if n["kind"] == "domain_entity":                                   # DOM001
                    self.assertTrue(any(f.get("primaryKey") for f in n["fields"]))
                if n["kind"] == "service_class":                                   # DI002
                    classes = [x["className"] for x in doc["nodes"] if x["kind"] == "service_class"]
                    self.assertTrue(set(n["constructorDeps"]) <= set(classes))
            for nid in m["view"]:
                self.assertIn(nid, by_id)
            kids = set(e["toNode"] for e in doc["edges"] if e["toPort"] == "parent")
            roots = [n for n in doc["nodes"] if n["category"] == "view" and n["id"] not in kids]
            self.assertEqual([n["name"] for n in roots], ["shopware"])             # one tree, so one preview

    def test_every_shopware_element_has_a_view(self):
        _, _, doc, m = self.export(APP)
        shown = set(b["ref"].split(":")[0] for b in m["view"].values())
        self.assertTrue({"app.meta", "config.card", "app.custom-field-set", "app.action-button", "app.admin-module",
                         "app.main-module", "app.cms-block", "app.payment-method", "app.tax-provider", "app.cookie",
                         "app.cookie-group", "app.flow-action", "app.rule-condition", "app.custom-entity"} <= shown)
        kinds = set(n["kind"] for n in doc["nodes"])
        self.assertTrue({"container", "card", "text", "badge", "input", "select", "toggle", "button", "table",
                         "state", "collection", "domain_entity"} <= kinds)

    def test_form_edits_reach_the_package(self):
        g, _, doc, _ = self.export(APP)
        self.node(doc, "cfg_basic_apiKey")["label"] = "API secret"
        self.node(doc, "cfg_basic_apiKey_value")["initValue"] = "abc"
        self.node(doc, "cfg_basic_mode")["options"] = ["Test", "Live", "Sandbox"]
        self.node(doc, "config_basic")["title"] = "Basics"
        self.add(doc, self.node(doc, "config_basic"), {"category": "view", "kind": "toggle", "label": "Send e-mails"})
        self.node(doc, "cf_swag_example_set_swag_code")["label"] = "Article code"
        self.add(doc, self.node(doc, "fields_swag_example_set"),
                 {"category": "view", "kind": "textarea", "label": "Care notes", "placeholder": "", "rows": 3})
        doc["nodes"].remove(self.node(doc, "cf_swag_example_set_swag_stock"))
        self.node(doc, "app_title")["staticText"] = "Example app 2"
        self.node(doc, "button_syncProduct")["label"] = "Sync now"
        result = apply(g, doc)
        self.assertFalse([entry for entry in result["log"] if entry[0] == "skipped"])
        out = compile_graph(g)
        config = out["Resources/config/config.xml"].decode()
        for text in ("<title>Basics</title>", "<label>API secret</label>", "<defaultValue>abc</defaultValue>",
                     '<input-field type="bool">', "<name>sendEMails</name>", "<label>Send e-mails</label>"):
            self.assertIn(text, config)
        self.assertLess(config.index("<id>test</id>"), config.index("<id>live</id>"))     # moved, values kept
        self.assertIn("<id>sandbox</id>", config)
        manifest = out["manifest.xml"].decode()
        for text in ("<label>Article code</label>", '<text-area name="swag_example_set_care_notes">',
                     "<label>Example app 2</label>", "<label>Sync now</label>"):
            self.assertIn(text, manifest)
        self.assertNotIn("swag_stock", manifest)
        again = decompile(out, "again")
        self.assertEqual(len(again.by_kind("config.card")), 1)
        self.assertEqual(apply(g, result["document"])["log"], [])                      # the next export is stable

    def test_entity_edits_reach_the_package(self):
        g, _, doc, _ = self.export(APP)
        entity = self.node(doc, "custom_entity_blog")
        entity["fields"] = [f for f in entity["fields"] if f["name"] != "position"]
        next(f for f in entity["fields"] if f["name"] == "content")["required"] = True
        next(f for f in entity["fields"] if f["name"] == "published")["type"] = "String"
        entity["fields"] += [{"name": "subtitle", "type": "String"}, {"name": "views", "type": "Int", "required": True},
                             {"name": "category", "type": "String",
                              "foreignKey": {"targetSource": "category", "targetField": "id"}}]
        apply(g, doc)
        xml = compile_graph(g)["Resources/entities.xml"].decode()
        blog = xml[:xml.index("custom_entity_blog_comment")]
        for text in ('<string name="subtitle" store-api-aware="true"/>',
                     '<int name="views" store-api-aware="true" required="true"/>',
                     '<many-to-one name="category" reference="category" on-delete="set-null" store-api-aware="true"/>',
                     '<string name="published"'):
            self.assertIn(text, blog)
        self.assertIn('required="true"', blog[blog.index('name="content"'):blog.index('name="content"') + 120])
        self.assertNotIn('name="position"', blog)
        self.assertIn('<many-to-many name="products"', blog)                    # untouched fields keep their type
        self.assertFalse([d for d in decompile(compile_graph(g), "again").diagnostics
                          if d["level"] == "error" and d["code"] != "WEBHOOK_PERMISSION"])

    def test_view_edits_of_a_plugin_go_to_the_target(self):
        g, files, doc, _ = self.export(PLUGIN)
        self.node(doc, "cfg_erp_erpUrl")["label"] = "ERP base URL"
        self.node(doc, "custom_entity_swag_bundle")["fields"].append({"name": "valid_until", "type": "String"})
        result = apply(g, doc)
        self.assertEqual(compile_graph(g), files)                                # the plugin itself is untouched
        app = compile_graph(result["app"])
        self.assertIn(b"<label>ERP base URL</label>", app["Resources/config/config.xml"])
        self.assertIn(b'<string name="valid_until"', app["Resources/entities.xml"])
        self.assertEqual(apply(g, result["document"])["log"], [])
        manifest, _ = veyndo.convert(g)                                          # and the Veyndo package follows
        self.assertIn("valid_until", [f["name"] for f in manifest["entities"][0]["fields"]])

    def test_script_source_is_an_editable_prop(self):
        g, _, doc, m = self.export(APP)
        text = lean.lean_source(doc)
        cap = next(c for c in m["source"] if c["ref"] == "app.script:cart/discount.twig")
        self.assertFalse(cap["editable"])
        old = dict(cap["props"])["source"]
        new = old + "{% set found = services.repository.search('product', {}) %}\n"
        edited = text.replace(lean.lstr(old), lean.lstr(new))
        self.assertNotEqual(edited, text)
        result = apply(g, edited)
        self.assertEqual([entry[0] for entry in result["log"]], ["source"])
        self.assertEqual(compile_graph(g)["Resources/scripts/cart/discount.twig"].decode(), new)
        node = g.nodes["app.script:cart/discount.twig"]                          # the file was read again
        self.assertIn("dal:read:product", node.effects)
        self.assertEqual(node.config["services"], ["cart", "repository"])
        self.assertEqual(apply(g, result["document"])["log"], [])

    def test_plugin_logic_is_a_dependency_graph(self):
        _, _, doc, _ = self.export(PLUGIN)
        services = dict((n["className"], n) for n in doc["nodes"] if n["kind"] == "service_class")
        self.assertEqual(services["OrderSubscriber"]["constructorDeps"], ["ErpClient"])
        self.assertIn("on_checkout_order_placed", [m["name"] for m in services["OrderSubscriber"]["methods"]])
        self.assertEqual(services["PriceDecorator"]["implementsContract"], "ProductPriceCalculator")
        self.assertIn("ProductPriceCalculator", [n["interfaceName"] for n in doc["nodes"] if n["kind"] == "service_contract"])

    def test_config_ops(self):
        old = {"a": {"b": "1", "gone": "x"}, "list": [{"n": "1"}, {"n": "2"}], "same": ["x"], "num": 5}
        new = {"a": {"b": "2", "c": {"d": "e"}}, "list": [{"n": "2"}], "same": ["x"], "num": "5"}
        g, _ = graph(APP)
        node = g.add("test.node", "inert", "t", copy.deepcopy(old))
        ops = config_ops(node.id, old, new)
        self.assertEqual(sorted(op["path"] for op in ops), ["a.b", "a.c", "a.gone", "list", "num"])
        apply_ops(g, json.loads(json.dumps(ops)))
        self.assertEqual(node.config, new)
        self.assertEqual(config_ops(node.id, new, new), [])


class VeyndoTarget(unittest.TestCase):
    """A Shopware extension as a Veyndo app package."""

    def convert(self, path):
        g, _ = graph(path)
        manifest, steps = veyndo.convert(g)
        return g, manifest, steps

    def test_packages_pass_the_rules(self):
        for path in (APP, PLUGIN):
            g, manifest, steps = self.convert(path)
            self.assertEqual(veyndo.validate(manifest), [])
            json.dumps(manifest)
            app, _, _ = project(g)
            self.assertTrue(set(app.nodes) <= set(s["node"] for s in steps))       # one step per capability
            for s in steps:
                self.assertIn(s["verdict"], ("auto", "partial", "remote", "manual", "blocked", "dropped"))
                self.assertTrue(s["why"])

    def test_an_app_becomes_a_veyndo_app(self):
        _, m, steps = self.convert(APP)
        self.assertEqual((m["id"], m["version"], m["coreApi"], m["runtime"]), ("swag_example_app", "1.4.0", "1", "service"))
        self.assertEqual(m["name"], {"en": "Example app", "de": "Beispiel-App"})
        entities = dict((e["name"], e) for e in m["entities"])
        self.assertEqual(sorted(entities), ["blog", "blog_comment", "swag_example_set_order", "swag_example_set_product"])
        blog = dict((f["name"], f) for f in entities["blog"]["fields"])
        self.assertEqual((blog["title"]["kind"], blog["title"]["translatable"], blog["title"]["required"]),
                         ("string", True, True))
        self.assertEqual((blog["content"]["kind"], blog["position"]["kind"], blog["published"]["kind"]),
                         ("richtext", "integer", "boolean"))
        self.assertEqual(dict((f["name"], f) for f in entities["blog_comment"]["fields"])["blog"]["references"], "blog")
        ext = entities["swag_example_set_product"]
        self.assertEqual(ext["extends"], {"version": 1, "object": "product", "field": "native_id"})
        size = dict((f["name"], f) for f in ext["fields"])["swag_size"]
        self.assertEqual([c["value"] for c in size["choices"]], ["s", "l"])
        actions = dict((a["name"], a) for a in m["actions"])
        self.assertEqual((actions["list_blog"]["handler"], actions["save_blog"]["handler"]), ("list", "save"))
        self.assertEqual(actions["save_swag_example_set_product"]["requiredPermissions"], ["catalog.write"])
        self.assertEqual((actions["sync_product"]["handler"], actions["slackmessage"]["handler"]), ("service", "emit"))
        self.assertEqual(sorted(m["events"]), ["app.swag_example_app.slackmessage",
                                               "app.swag_example_app.swag_blog_published", "customer.updated",
                                               "order.placed", "product.created", "product.updated"])
        for p in ("data.read", "data.write", "admin.slot", "storefront.slot", "service.call", "events.publish",
                  "events:self", "events:order.placed", "products.read"):
            self.assertIn(p, m["permissions"])
        places = dict((s["id"], (s["location"], s["uiPath"])) for s in m["surfaces"])
        self.assertEqual(places["blog"], ("admin.navigation", "native/blog"))
        self.assertEqual(places["swag_example_set_product"], ("admin.product.tab", "native/swag_example_set_product"))
        self.assertEqual(places["swag_image_text_reversed"], ("storefront.block", "native/swag_image_text_reversed"))
        self.assertEqual(places["main"], ("admin.navigation", "ui"))
        self.assertEqual([s["key"] for s in m["settings"]], ["api_key", "mode", "default_category"])
        verdict = dict((s["node"], s["verdict"]) for s in steps)
        self.assertEqual(verdict["app.custom-entity:custom_entity_blog_comment"], "auto")
        self.assertEqual(verdict["app.payment-method:examplePay"], "manual")
        self.assertEqual(verdict["app.script:cart/discount.twig"], "manual")
        self.assertEqual(verdict["app.cookie:swag-example"], "dropped")

    def test_a_plugin_becomes_a_veyndo_app(self):
        _, m, steps = self.convert(PLUGIN)
        self.assertEqual(m["runtime"], "service")
        bundle = m["entities"][0]
        self.assertEqual(bundle["name"], "swag_bundle")
        product = dict((f["name"], f) for f in bundle["fields"])["product"]
        self.assertEqual((product["coreReference"], product["indexed"], product["required"]), ("product", True, True))
        self.assertEqual([(s["key"], s["kind"]) for s in m["settings"]], [("erp_url", "string"), ("erp_token", "secret")])
        self.assertEqual(m["events"], ["order.placed", "product.created", "product.updated"])
        verdict = dict((s["node"].split("\\")[-1], s["verdict"]) for s in steps)
        self.assertEqual(verdict["app.webhook:customer-deleted"], "manual")        # Veyndo has no such event
        self.assertEqual(verdict["PriceDecorator"], "blocked")                    # PHP stays what the projection said
        self.assertEqual(verdict["ErpClient"], "remote")

    def test_the_rules_reject_broken_manifests(self):
        _, good, _ = self.convert(APP)
        self.assertEqual(veyndo.validate(good), [])

        def broken(change):
            m = copy.deepcopy(good)
            change(m)
            return veyndo.validate(m)

        self.assertTrue(broken(lambda m: m.update(id="Swag-App")))
        self.assertTrue(broken(lambda m: m.update(version="1.0")))
        self.assertTrue(broken(lambda m: m.update(extra=True)))
        self.assertTrue(broken(lambda m: m.update(runtime="declarative")))          # events and service actions
        self.assertTrue(broken(lambda m: m["permissions"].remove("admin.slot")))
        self.assertTrue(broken(lambda m: m["permissions"].remove("events:order.placed")))
        self.assertTrue(broken(lambda m: m["permissions"].append("root")))
        self.assertTrue(broken(lambda m: m["entities"][0]["fields"].append({"name": "id", "kind": "string"})))
        self.assertTrue(broken(lambda m: m["entities"][0]["fields"][0].update(kind="text")))
        self.assertTrue(broken(lambda m: m["entities"][0].update(fields=[])))
        self.assertTrue(broken(lambda m: m["actions"][0].update(public=True)))      # a private entity
        self.assertTrue(broken(lambda m: m["actions"][0]["inputSchema"].update(additionalProperties=True)))
        self.assertTrue(broken(lambda m: m["surfaces"][0].update(uiPath="native/nowhere")))
        self.assertTrue(broken(lambda m: m["surfaces"][0].update(location="admin.dashboard")))
        self.assertTrue(broken(lambda m: m["surfaces"][0].update(actions=[])))      # the view's actions must be carried
        self.assertTrue(broken(lambda m: m["views"][0]["blocks"][1].pop("writeAction")))
        self.assertTrue(broken(lambda m: m["settings"][0].update(kind="password")))
        ext = next(i for i, e in enumerate(good["entities"]) if e.get("extends"))
        self.assertTrue(broken(lambda m: m["entities"][ext]["fields"][0].pop("unique")))

    def test_limits_are_kept(self):
        g, _ = graph(APP)
        entities = g.first("app.custom-entity")
        for i in range(20):
            n = g.add("app.custom-entity", "declarative", "custom_entity_more_%d" % i, {
                "name": "custom_entity_more_%d" % i,
                "fields": {"string": [{"@name": "field_%d" % k} for k in range(20)]}})
            n.files = list(entities.files)
        manifest, steps = veyndo.convert(g)
        self.assertEqual(veyndo.validate(manifest), [])
        self.assertLessEqual(len(manifest["entities"]), 12)
        self.assertLessEqual(len(manifest["actions"]), 24)
        self.assertTrue(all(len(e["fields"]) <= 16 for e in manifest["entities"]))
        self.assertIn("blocked", [s["verdict"] for s in steps])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = lambda *args: subprocess.run([sys.executable, "-m", "zx"] + list(args), cwd=ROOT,
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            r = run("veyndo", PLUGIN, "-o", tmp)
            self.assertEqual(r.returncode, 0, r.stderr.decode())
            with open(os.path.join(tmp, "SwagExamplePlugin.veyndo", "manifest.json")) as fh:
                self.assertEqual(veyndo.validate(json.load(fh)), [])
            with open(os.path.join(tmp, "SwagExamplePlugin.veyndo-plan.json")) as fh:
                self.assertEqual(json.load(fh)["ruleViolations"], [])
            self.assertEqual(run("decompile", APP, "-o", os.path.join(tmp, "a.zx")).returncode, 0)
            self.assertEqual(run("compile", os.path.join(tmp, "a.zx"), "--target", "veyndo", "-o",
                                 os.path.join(tmp, "pkg")).returncode, 0)
            self.assertTrue(os.path.exists(os.path.join(tmp, "pkg", "manifest.json")))


class Kernel(unittest.TestCase):
    """Runs only where a Lean 4 binary is installed (see lean.kernel)."""

    @unittest.skipUnless(lean.kernel(), "no Lean 4 on this machine")
    def test_lean_accepts_the_documents(self):
        for path, open_goals in ((APP, 3), (PLUGIN, 2)):
            g, _ = graph(path)
            result = lean.kernel_check(lean.lean_source(lean.specgraph(g)[0]))
            self.assertTrue(result["ok"], result["errors"])
            self.assertEqual(result["open"], open_goals)

    @unittest.skipUnless(lean.kernel(), "no Lean 4 on this machine")
    def test_lean_rejects_a_false_claim(self):
        g, _ = graph(PLUGIN)
        text = lean.lean_source(lean.specgraph(g)[0])
        start = text.index("theorem migration_is_complete")
        cheat = text[:start] + text[start:].replace("sorry", lean.DECIDE, 1)
        self.assertFalse(lean.kernel_check(cheat)["ok"])

    @unittest.skipIf(lean.kernel(), "Lean 4 is installed")
    def test_without_lean_the_check_says_so(self):
        self.assertIsNone(lean.kernel_check("def x := 1"))
        r = subprocess.run([sys.executable, "-m", "zx", "check", APP], cwd=ROOT, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 3)
        self.assertIn(b"No Lean 4 found", r.stderr)


if __name__ == "__main__":
    unittest.main()
