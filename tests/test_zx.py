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

from zx import lean, liftxml, phpscan, schemas  # noqa: E402
from zx.apply import apply  # noqa: E402
from zx.cloud import project, summarise  # noqa: E402
from zx.compile import compile_graph  # noqa: E402
from zx.decompile import decompile  # noqa: E402
from zx.report import conflicts, html_report, stats  # noqa: E402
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
             "lean_theorem": (("deps",), ("proof", "proved"))}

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


if __name__ == "__main__":
    unittest.main()
