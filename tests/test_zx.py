"""Run with:  python3 -m unittest discover -s tests -v"""
import contextlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import copy  # noqa: E402

from zx import backend, lean, liftxml, logic, phpscan, schemas, studio, veyndo  # noqa: E402
from zx import host as hostgen  # noqa: E402
from zx import shopware as sw  # noqa: E402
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
COMPLETE = os.path.join(FIX, "SwagCompleteApp")      # every declaration the app system offers
CARTRULE = os.path.join(FIX, "ZxCartRule")             # one cart processor that gives money off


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
        self.assertIn("twig:block:@Storefront/storefront/page/content/product-detail.html.twig"
                      "#cms_breadcrumb", tpl.effects)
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
                 (schemas.CUSTOM_FIELDS, {}, None), (schemas.ADMIN_UI, {}, None), (schemas.MCP, {}, None),
                 (schemas.SERVICES, {"": "http://symfony.com/schema/dic/services"}, _make_service)]
        for schema, ns, make in cases:
            tags = [schema.root, "odd", "name", "label", "title"]
            for section, members in schema.each.items():
                tags += [section] + list(members)
            tags += list(schema.one) + list(schema.items) + list(schema.heads or {})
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
        for path, source, target in ((APP, 34, 34), (PLUGIN, 25, 17)):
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


XS = "{http://www.w3.org/2001/XMLSchema}"
XSD_FILES = (("manifest", schemas.MANIFEST), ("custom-fields", schemas.CUSTOM_FIELDS), ("entities", schemas.ENTITIES),
             ("admin-ui", schemas.ADMIN_UI), ("flow", schemas.FLOW), ("cms", schemas.CMS), ("mcp", schemas.MCP),
             ("config", schemas.CONFIG))


class Xsd(object):
    """Just enough XML Schema to list what a Shopware schema allows inside an element."""

    def __init__(self, name):
        import xml.etree.ElementTree as ET
        root = ET.parse(sw.xsd(name)).getroot()
        self.types = dict((t.get("name"), t) for t in root if t.tag == XS + "complexType")
        self.groups = dict((t.get("name"), t) for t in root if t.tag == XS + "group")
        self.tops = dict((e.get("name"), e) for e in root if e.tag == XS + "element")

    def type_of(self, el):
        return self.types.get(el.get("type").split(":")[-1]) if el.get("type") else el.find(XS + "complexType")

    def content(self, node):
        """-> ([(child name, element)], [attribute names])"""
        kids, attrs = [], []

        def walk(n):
            for c in n:
                if c.tag == XS + "element":
                    kids.append((c.get("name") or c.get("ref"), c))
                elif c.tag == XS + "attribute":
                    attrs.append(c.get("name"))
                elif c.tag == XS + "group" and c.get("ref"):
                    walk(self.groups[c.get("ref").split(":")[-1]])
                elif c.tag in (XS + "sequence", XS + "choice", XS + "all", XS + "complexContent",
                               XS + "simpleContent", XS + "extension"):
                    base = (c.get("base") or "").split(":")[-1]
                    if c.tag == XS + "extension" and base in self.types:
                        walk(self.types[base])
                    walk(c)
        if node is not None:
            walk(node)
        return kids, attrs

    def gaps(self, spec, el, path, seen=()):
        """What the schema allows in `el` that the Spec has no name for."""
        from zx.xmlcodec import FlagSpec
        node = self.type_of(el)
        if node is None or isinstance(spec, FlagSpec) or id(node) in seen:
            return []
        kids, attrs = self.content(node)
        known = set(a for a, _ in spec.attrs)
        out = ["%s/@%s" % (path, a) for a in attrs if a not in known]
        for name, child in kids:
            if name not in spec.fields:
                out.append("%s/%s" % (path, name))
                continue
            typ, sub = spec.fields[name]
            if typ in ("o", "n"):
                out += self.gaps(sub, child, path + "/" + name, seen + (id(node),))
            elif typ in ("s", "l", "i"):
                ckids, cattrs = self.content(self.type_of(child))
                if ckids or [a for a in cattrs if not (typ == "i" and a == "lang")]:
                    out.append("%s/%s is structured but typed as text" % (path, name))
        return out

    def uncovered(self, schema):
        out = []
        for cname, c in self.content(self.type_of(self.tops[schema.root]))[0]:
            entry = schema.one.get(cname) or schema.items.get(cname)
            if entry is not None:
                out += self.gaps(entry.spec, c, cname)
            elif cname in schema.each or cname in (schema.heads or {}):
                members, head = schema.each.get(cname, {}), (schema.heads or {}).get(cname)
                for mname, m in self.content(self.type_of(c))[0]:
                    if mname in members:
                        out += self.gaps(members[mname].spec, m, cname + "/" + mname)
                    elif head is None or mname not in head.spec.fields:
                        out.append("%s/%s" % (cname, mname))
            else:
                out.append(cname)
        return out


def keys_in(value):
    """Every dictionary key in a configuration, at any depth."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            for x in keys_in(v):
                yield x
    elif isinstance(value, list):
        for v in value:
            for x in keys_in(v):
                yield x


def changed(path, edits, extra=None):
    """The fixture at `path` with text replaced in some files. -> graph"""
    name, files, root = load(path)
    files = dict(files)
    for file, old, new in edits:
        text = files[file].decode("utf-8")
        assert old in text, old
        files[file] = text.replace(old, new).encode("utf-8")
    files.update(extra or {})
    return decompile(files, name, root)


class ShopwareKnowledge(unittest.TestCase):
    """What ZX knows about Shopware comes from Shopware: its schemas and a table read from its source."""

    def tearDown(self):
        sw.use(None)

    def test_every_element_of_the_shopware_schemas_is_typed(self):
        """In every Shopware version held here, so an element a newer version dropped stays readable."""
        for version in sw.available():
            sw.use(version)
            held = sw.symbols()["schemas"]
            self.assertTrue({"manifest", "entities", "flow", "cms", "config"} <= set(held), version)
            for name, schema in XSD_FILES:
                if name in held:
                    self.assertEqual(Xsd(name).uncovered(schema), [], "%s in %s" % (name, version))

    def test_versions(self):
        names = sw.available()
        self.assertIn("trunk", names)
        releases = [n for n in names if n[0].isdigit()]
        self.assertGreaterEqual(len(releases), 2)
        self.assertEqual(names[-1], "trunk")                            # development versions come last
        self.assertEqual(sw.current(), releases[-1])                    # a shop runs a release, so that is the default
        self.assertEqual(sw.use("6.6"), next(n for n in reversed(releases) if n.startswith("6.6.")))
        self.assertEqual(sw.version(), "shopware/shopware@v" + sw.current())
        self.assertEqual(sw.use("trunk"), "trunk")
        self.assertRegex(sw.version(), r"^shopware/shopware@[0-9a-f]{10}$")
        self.assertEqual(sw.use(None), releases[-1])
        with self.assertRaises(ValueError):
            sw.use("5.9")
        self.assertEqual(sw.current(), releases[-1])                    # a refused version changes nothing

    def test_versions_differ_where_shopware_does(self):
        sw.use("6.6")
        old = sw.symbols()
        self.assertIsNone(sw.xsd("mcp"))
        self.assertIsNone(sw.xsd("custom-fields"))
        self.assertFalse(sw.script_hook("document-generation"))
        self.assertIsNone(sw.hookable("media.uploaded"))
        self.assertIn("notification", old["entities"])                  # defined in the Administration bundle there
        self.assertIsNotNone(sw.blocks_of("@Storefront/storefront/page/product-detail/buy-widget.html.twig"))
        sw.use("6.7")
        self.assertTrue(sw.xsd("mcp").endswith("mcp.xsd"))
        self.assertTrue(sw.script_hook("document-generation"))
        self.assertEqual(sw.hookable("media.uploaded"), ["media:read"])
        self.assertIsNone(sw.blocks_of("@Storefront/storefront/page/product-detail/buy-widget.html.twig"))
        self.assertEqual(len(sw.symbols()["hookableEntities"]), len(old["hookableEntities"]))

    def test_entity_names_built_from_other_constants(self):
        for name in ("product_feature_set_translation", "import_export_profile_translation",
                     "app_administration_snippet", "theme", "product_category"):
            self.assertIn(name, sw.symbols()["entities"])

    def test_the_coverage_check_notices_a_gap(self):
        meta, hook = schemas.MANIFEST.one["meta"].spec, schemas.MANIFEST.each["webhooks"]["webhook"].spec
        field, attr = meta.fields.pop("privacy"), hook.attrs.pop()
        try:
            self.assertEqual(Xsd("manifest").uncovered(schemas.MANIFEST),
                             ["meta/privacy", "webhooks/webhook/@" + attr[0]])
        finally:
            meta.fields["privacy"] = field
            hook.attrs.append(attr)

    def test_symbols(self):
        sym = sw.symbols()
        self.assertGreater(len(sym["entities"]), 200)
        self.assertIn("product", sym["hookableEntities"])
        self.assertRegex(sw.version(), r"^shopware/shopware@v\d+\.\d+\.\d+\.\d+$")      # the newest release held
        self.assertEqual(sw.hookable("product.written"), ["product:read"])
        self.assertEqual(sw.hookable("checkout.order.placed"), ["order:read"])
        self.assertEqual(sw.hookable("app.deleted"), [])
        # what a shop said when it refused an app: every state event of an order needs order:read, and the
        # state machine of another extension has no event at all
        self.assertEqual(sw.hookable("state_enter.order_transaction.state.paid"), ["order:read"])
        self.assertIsNone(sw.hookable("state_enter.order_return.state.in_progress"))
        self.assertIsNone(sw.hookable("tax.written"))                  # an entity, but not one Shopware sends
        self.assertIsNone(sw.hookable("made.up"))
        self.assertTrue(sw.script_hook("cart") and sw.script_hook("store-api-anything") and sw.script_hook("include"))
        self.assertFalse(sw.script_hook("made-up-hook"))

    def test_privileges_as_shopware_computes_them(self):
        got = sw.granted({"crud": ["product"], "read": ["order"], "create": ["note"], "permission": ["system_config:read"]})
        self.assertEqual(sorted(got), sorted([
            "product:read", "product:create", "product:update", "product:delete", "order:read",
            "note:create", "note:read", "system_config:read"]))
        self.assertEqual(sw.granted(None), [])

    def test_twig_blocks_include_inherited_ones(self):
        base = "@Storefront/storefront/base.html.twig"
        self.assertIn("base_main_inner", sw.blocks_of(base))
        child, parent = next((c, p) for c, p in sw.symbols()["templateExtends"].items()
                             if sw.symbols()["templates"].get(p))
        self.assertTrue(set(sw.symbols()["templates"][parent]) <= sw.blocks_of(child))
        self.assertIsNone(sw.blocks_of("@Storefront/storefront/gone.html.twig"))


class CompleteApp(unittest.TestCase):
    """One app that uses every declaration of the app system, through every part of ZX."""

    @classmethod
    def setUpClass(cls):
        name, cls.files, _ = load(COMPLETE)
        cls.proof, cls.g = roundtrip(cls.files, name)

    def test_round_trip_is_identical_and_fully_typed(self):
        self.assertTrue(self.proof["identical"] and self.proof["modelComplete"], self.proof)
        self.assertEqual(self.proof["lifted"], 8)                      # all eight XML formats
        self.assertEqual([n.id for n in self.g.nodes.values() if n.kind.endswith(".fragment")], [])
        for n in self.g.nodes.values():
            untyped = set(keys_in(n.config)) & {"_more", "_attrs"}
            self.assertFalse(untyped, "%s keeps %s outside its schema" % (n.id, untyped))
        self.assertEqual([(d["level"], d["code"]) for d in self.g.diagnostics], NOTES)

    def test_it_uses_everything(self):
        kinds = set(n.kind for n in self.g.nodes.values())
        for schema in (schemas.MANIFEST, schemas.CUSTOM_FIELDS, schemas.ENTITIES, schemas.ADMIN_UI, schemas.FLOW,
                       schemas.CMS, schemas.MCP, schemas.CONFIG):
            unused = [k for k in schema.by_kind if not k.endswith(".fragment") and k not in kinds]
            self.assertEqual(unused, [], schema.name)
        hooks = set(n.config["hook"] for n in self.g.by_kind("app.script"))
        self.assertTrue({"cart", "product-page-loaded", "rule-conditions", "include"} <= hooks)

    @unittest.skipUnless(sw.xmllint(), "no xmllint on this machine")
    def test_shopware_schemas_accept_it(self):
        result = sw.check_xsd(self.files)
        self.assertEqual(sorted(r["schema"] for r in result),
                         ["admin-ui", "cms", "config", "custom-fields", "entities", "flow", "manifest", "mcp"])
        self.assertEqual([r for r in result if r["errors"]], [])

    @unittest.skipUnless(sw.xmllint(), "no xmllint on this machine")
    def test_shopware_schemas_reject_a_mistake(self):
        files = dict(self.files)
        files["manifest.xml"] = files["manifest.xml"].replace(b"<setup>", b"<setup><nonsense/>")
        bad = [r for r in sw.check_xsd(files) if r["errors"]]
        self.assertEqual([r["file"] for r in bad], ["manifest.xml"])
        self.assertIn("nonsense", bad[0]["errors"][0])
        self.assertTrue(bad[0]["errors"][0].startswith("manifest.xml:"))   # names the file, not a temp path

    @unittest.skipUnless(sw.xmllint(), "no xmllint on this machine")
    def test_the_flawed_example_is_found_out(self):
        """SwagExampleApp is wrong on purpose in three places; Shopware's rules name each of them."""
        g, files = graph(APP)
        bad = [r for r in sw.check_xsd(files) if r["errors"]]
        self.assertEqual([r["file"] for r in bad], ["manifest.xml"])
        self.assertEqual(len(bad[0]["errors"]), 1)
        self.assertIn("future-section", bad[0]["errors"][0])                # a section Shopware does not know
        codes = sorted(d["code"] for d in g.diagnostics if d["level"] != "info")
        self.assertEqual(codes, ["SECRET_IN_MANIFEST", "WEBHOOK_PERMISSION"])

    def test_the_report_shows_the_shopware_check(self):
        g, files = graph(APP)
        checked = {"version": sw.version(), "xsd": sw.check_xsd(files), "findings": g.diagnostics}
        page = html_report(g, shopware=checked, endpoints=backend.endpoints(g)).decode("utf-8")
        self.assertIn("Checked against Shopware", page)
        self.assertIn("WEBHOOK_PERMISSION", page)
        self.assertIn("Generated app backend", page)
        page = html_report(g, shopware=dict(checked, xsd=None)).decode("utf-8")
        self.assertIn("not checked", page)

    def test_an_older_shopware_is_told_apart(self):
        """The same app against Shopware 6.6: what that version does not have is named."""
        try:
            sw.use("6.6")
            name, files, root = load(COMPLETE)
            g = decompile(files, name, root)
            codes = sorted(d["code"] for d in g.diagnostics if d["level"] == "warning")
            self.assertEqual(codes, ["FILE_NOT_READ", "FILE_NOT_READ", "UNKNOWN_REQUIREMENT", "UNKNOWN_SCRIPT_HOOK"])
            self.assertEqual(sw.unread(files), ["Resources/config/custom-fields.xml", "Resources/mcp.xml"])
            if sw.xmllint():
                result = sw.check_xsd(files)
                self.assertEqual(len(result), 6)
                self.assertEqual([r["file"] for r in result if r["errors"]],
                                 ["Resources/config/config.xml", "manifest.xml"])
                found = " ".join(e for r in result for e in r["errors"])
                for element in ("tab", "seo-url", "crud", "documents"):
                    self.assertIn("'%s'" % element, found)
        finally:
            sw.use(None)
        g, _ = graph(COMPLETE)
        self.assertEqual(findings(g), [])                               # the default version is back

    def test_cli_takes_the_shopware_version(self):
        def run(*args):
            return subprocess.run([sys.executable, "-m", "zx"] + list(args), cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        ok = run("lint", COMPLETE, "--shopware", "trunk")
        self.assertEqual(ok.returncode, 0)
        self.assertRegex(ok.stdout.decode("utf-8"), r"shopware/shopware@[0-9a-f]{10}")
        old = run("--shopware", "6.6", "lint", COMPLETE)                # before or after the command
        self.assertEqual(old.returncode, 1 if sw.xmllint() else 0)
        self.assertIn(b"FILE_NOT_READ", old.stdout)
        self.assertIn(b"v6.6.", old.stdout)
        bad = run("lint", COMPLETE, "--shopware", "5.9")
        self.assertEqual(bad.returncode, 2)
        self.assertIn(b"Available:", bad.stderr)
        env = dict(os.environ, ZX_SHOPWARE="6.6")
        via_env = subprocess.run([sys.executable, "-m", "zx", "lint", COMPLETE], cwd=ROOT, env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertIn(b"v6.6.", via_env.stdout)

    def test_without_xmllint_the_check_says_so(self):
        saved = os.environ.get("ZX_XMLLINT")
        os.environ["ZX_XMLLINT"] = os.path.join(FIX, "no-such-binary")
        try:
            self.assertIsNone(sw.check_xsd(self.files))
        finally:
            if saved is None:
                del os.environ["ZX_XMLLINT"]
            else:
                os.environ["ZX_XMLLINT"] = saved

    def test_every_capability_has_a_place_in_the_studio(self):
        for path in (COMPLETE, APP, PLUGIN):
            g, _ = graph(path)
            doc, m = lean.specgraph(g)
            kinds = set(n.kind for n in project(g)[0].nodes.values())
            self.assertEqual(sorted(kinds - set(m["shown"]) - set(studio.NOT_SHOWN)), [], path)
        doc, m = lean.specgraph(self.g)
        names = set(n["name"] for n in doc["nodes"])
        self.assertTrue({"document_swag_brand_certificate", "mcp_tool_find_brand", "mcp_prompt_brand_voice",
                         "mcp_resource_brand_stats", "pages_custom_entity_brand", "requires_public_access",
                         "seo_brand_list", "seo_brand_detail"} <= names, sorted(names))

    def test_labels_of_new_elements_are_editable(self):
        doc, m = lean.specgraph(self.g)
        doc = copy.deepcopy(doc)
        card = next(n for n in doc["nodes"] if n["name"] == "document_swag_brand_certificate")
        self.assertEqual(card["title"], "Brand certificate")
        card["title"] = "Certificate of origin"
        tool = next(n for n in doc["nodes"] if n["name"] == "mcp_tool_find_brand")
        tool["title"] = "Brand search"
        g = graph(COMPLETE)[0]
        apply(g, doc)
        out = compile_graph(g)
        self.assertIn(b"<label>Certificate of origin</label>", out["manifest.xml"])
        self.assertIn(b'<label lang="de-DE">Markenzertifikat</label>', out["manifest.xml"])
        self.assertIn(b"<label>Brand search</label>", out["Resources/mcp.xml"])
        self.assertEqual(sorted(p for p in out if out[p] != self.files.get(p)), ["Resources/mcp.xml", "manifest.xml"])

    def test_lean_states_that_the_webhooks_exist(self):
        m = lean.model(self.g)
        self.assertEqual(m["hooked"], m["offered"])
        self.assertTrue(lean.check(m)["webhooks_exist_in_shopware"])
        text = lean.lean_source(lean.specgraph(self.g)[0])
        self.assertIn("theorem webhooks_exist_in_shopware", text)
        self.assertIn(sw.version(), text)
        bad = changed(COMPLETE, [("manifest.xml", 'event="product.written"', 'event="tax.written"')])
        self.assertFalse(lean.check(lean.model(bad))["webhooks_exist_in_shopware"])

    def test_veyndo(self):
        manifest, steps = veyndo.convert(self.g)
        self.assertEqual(veyndo.validate(manifest), [])
        self.assertTrue(set(self.g.nodes) <= set(s["node"] for s in steps))
        tool = next(a for a in manifest["actions"] if a.get("mcp"))
        self.assertEqual((tool["name"], tool["handler"], tool["public"]), ("find_brand", "service", False))
        self.assertEqual(tool["inputSchema"], {"type": "object", "additionalProperties": False, "required": ["name"],
                                               "properties": {"name": {"type": "string"}, "limit": {"type": "integer"}}})
        verdict = dict((s["kind"], s["verdict"]) for s in steps)
        self.assertEqual((verdict["app.mcp-tool"], verdict["app.document-type"], verdict["app.requirements"]),
                         ("remote", "manual", "dropped"))


class ShopwareRules(unittest.TestCase):
    """What Shopware refuses at installation, ZX reports before: one deliberate mistake per rule."""

    M, C, A, T = ("manifest.xml", "Resources/config/config.xml", "Resources/config/admin-ui.xml",
                  "Resources/views/storefront/page/content/brands.html.twig")
    S = "Resources/scripts/"
    E = "Resources/entities.xml"
    LAST = '<many-to-many name="products" reference="product" store-api-aware="true"/>'
    CASES = {
        "NOT_HOOKABLE": ("error", (M, 'event="product.written"', 'event="tax.written"')),
        "WEBHOOK_PERMISSION": ("error", (M, 'event="state_enter.order_transaction.state.paid"', 'event="category.written"')),
        "MCP_PERMISSION": ("error", ("Resources/mcp.xml", "<privilege>product:read</privilege>",
                                     "<privilege>customer:delete</privilege>")),
        "CONFIG_COMPONENT": ("error", (C, 'component name="sw-entity-single-select"',
                                       'component name="sw-product-stream-select"')),
        "MISSING_TRANSLATION": ("error", (M, '<description lang="de-DE">', '<description lang="fr-FR">')),
        "ADMIN_UI_ENTITY": ("error", (A, 'entity name="custom_entity_brand"', 'entity name="custom_entity_other"')),
        "ADMIN_UI_REFERENCE": ("error", (A, '<field ref="story"/>', '<field ref="histoire"/>')),
        "UNKNOWN_EVENT": ("warning", (M, 'event="checkout.order.placed"', 'event="checkout.order.imagined"')),
        "UNKNOWN_ENTITY": ("warning", (M, "<read>customer</read>", "<read>customr</read>")),
        "UNKNOWN_REQUIREMENT": ("warning", (M, "<public-access/>", "<warp-drive/>")),
        "UNKNOWN_AWARE": ("warning", ("Resources/flow.xml", "<aware>orderAware</aware>", "<aware>moonAware</aware>")),
        "UNKNOWN_TEMPLATE": ("warning", (T, "@Storefront/storefront/base.html.twig",
                                         "@Storefront/storefront/gone.html.twig")),
        "UNKNOWN_TWIG_BLOCK": ("warning", (T, "block base_main_inner", "block base_main_outer_space")),
        # Found by installing the app in a Shopware 6.7 shop; no schema says any of this.
        "SEO_URL_VARIABLE": ("error", (M, "customEntityBrand.translated.name", "custom_entity_brand.name")),
        "SEO_URL_WITHOUT_SCRIPT": ("warning", (M, 'name="brand-list" hook="brand"', 'name="brand-list" hook="brands"')),
        "SCRIPT_STORE_CUSTOM_ENTITY": ("error", (S + "storefront-brand/list.twig", "services.repository.search(",
                                                 "services.store.search(")),
        "SCRIPT_PERMISSION": ("error", (S + "product-page-loaded/brand.twig", "search('custom_entity_brand'",
                                        "search('category'")),
        "SCRIPT_WITHOUT_RESPONSE": ("error", (S + "store-api-brands/list.twig", "block response", "block answer")),
        "THEME_FILE_MISSING": ("error", ("Resources/theme.json", "scss/overrides.scss", "scss/gone.scss")),
        "THEME_LABELS_DEPRECATED": ("info", ("Resources/theme.json", '"type": "color",',
                                             '"label": {"en-GB": "Brand accent"}, "type": "color",')),
        # Custom entities: Shopware's own validator, and what passes it and takes the shop down.
        "CUSTOM_ENTITY_NAME": ("error", (E, '<many-to-one name="logo"', '<many-to-one name="logo-image"')),
        "CUSTOM_ENTITY_LABEL": ("error", (E, 'label-property="name"', 'label-property="founded"')),
        "CUSTOM_ENTITY_REFERENCE": ("error", (E, 'reference="media"', 'reference="medium"')),
        "CUSTOM_ENTITY_CASCADE": ("error", (E, LAST, LAST + '<one-to-many name="orders" reference="order" '
                                            'store-api-aware="false" on-delete="cascade"/>')),
        "CUSTOM_ENTITY_CYCLE": ("error", (E, LAST, LAST + '<many-to-one name="parent" reference="custom_entity_brand" '
                                          'store-api-aware="true" on-delete="set-null"/>')),
        # Templates lean on PHP in two ways an app cannot follow.
        "TEMPLATE_PHP_CONSTANT": ("error", (T, "{{ brand.name }}", "{{ brand[constant('Acme\\\\Brand::LABEL')] }}")),
        "TEMPLATE_UNKNOWN_ROUTE": ("error", (T, "path('frontend.script_endpoint', { hook: 'brand-detail',",
                                             "path('frontend.brand.detail', {")),
    }

    def test_one_mistake_one_finding(self):
        for code, (level, edit) in sorted(self.CASES.items()):
            g = changed(COMPLETE, [edit])
            self.assertEqual([(d["level"], d["code"]) for d in findings(g)], [(level, code)], code)

    def test_a_wrong_app_still_round_trips(self):
        for code, (level, edit) in sorted(self.CASES.items()):
            name, files, _ = load(COMPLETE)
            files = dict(files)
            files[edit[0]] = files[edit[0]].decode("utf-8").replace(edit[1], edit[2]).encode("utf-8")
            proof, _ = roundtrip(files, name)
            self.assertTrue(proof["identical"] and proof["modelComplete"], code)

    def test_an_mcp_tool_inside_the_shop_needs_no_backend(self):
        edits = [("manifest.xml", "<registrationUrl>https://brands.example.com/register</registrationUrl>", "")]
        g = changed(COMPLETE, edits)
        self.assertIn("REMOTE_WITHOUT_SETUP", [d["code"] for d in g.diagnostics])
        name, files, root = load(COMPLETE)
        only_mcp = {"manifest.xml": b"""<?xml version="1.0" encoding="UTF-8"?>
<manifest><meta><name>InShop</name><label>In shop</label><author>a</author><copyright>c</copyright>
<version>1.0.0</version><license>MIT</license></meta></manifest>""",
                    "Resources/mcp.xml": b"""<?xml version="1.0" encoding="UTF-8"?>
<mcp><mcp-tools><mcp-tool name="t" url="/api/script/t"><label>T</label><description>d</description>
</mcp-tool></mcp-tools></mcp>"""}
        g = decompile(only_mcp, "InShop")
        self.assertEqual([d["code"] for d in g.diagnostics], [])
        only_mcp["Resources/mcp.xml"] = only_mcp["Resources/mcp.xml"].replace(b'"/api/script/t"', b'"https://x.example/t"')
        g = decompile(only_mcp, "InShop")
        self.assertEqual([d["code"] for d in g.diagnostics], ["REMOTE_WITHOUT_SETUP"])

    def test_unknown_script_hook(self):
        g = changed(COMPLETE, [], {"Resources/scripts/made-up-hook/x.twig": b"{% set x = 1 %}"})
        self.assertEqual([d["code"] for d in findings(g)], ["UNKNOWN_SCRIPT_HOOK"])

    def test_what_the_shop_says_is_in_the_message(self):
        """The findings a running shop taught quote the error that shop gives."""
        for code, phrase in (("SEO_URL_VARIABLE", "'customEntityBrand'"), ("SCRIPT_PERMISSION", "category:read"),
                             ("SCRIPT_STORE_CUSTOM_ENTITY", "does not exist"), ("SEO_URL_WITHOUT_SCRIPT", "204"),
                             ("SCRIPT_WITHOUT_RESPONSE", "Required function"), ("THEME_FILE_MISSING", "gone.scss"),
                             ("CUSTOM_ENTITY_CYCLE", "segmentation fault"), ("CUSTOM_ENTITY_REFERENCE", "not found"),
                             ("CUSTOM_ENTITY_CASCADE", "order"), ("CUSTOM_ENTITY_LABEL", "'founded'"),
                             ("TEMPLATE_PHP_CONSTANT", "is undefined"),
                             ("TEMPLATE_UNKNOWN_ROUTE", "Unable to generate a URL")):
            g = changed(COMPLETE, [self.CASES[code][1]])
            self.assertIn(phrase, findings(g)[0]["message"], code)

    def entities(self, *more):
        """The complete app with further custom entities; each is (name, [(field name, kind, reference)])."""
        text = "".join(
            '<entity name="%s"><fields><string name="name" store-api-aware="true"/>%s</fields></entity>' % (
                name, "".join('<%s name="%s" reference="%s" store-api-aware="true"%s/>' % (
                    kind, field, ref, ' on-delete="set-null"' if kind != "many-to-many" else "")
                    for field, kind, ref in fields)) for name, fields in more)
        return changed(COMPLETE, [(self.E, "</entities>", text + "</entities>")])

    def test_a_circle_of_custom_entities_is_found_at_any_length(self):
        """One direction is fine; the way back, however long, is what crashes the shop."""
        a, b, c = "custom_entity_a", "custom_entity_b", "custom_entity_c"
        one_way = self.entities((a, [("b", "many-to-one", b)]), (b, [("c", "many-to-one", c)]), (c, []))
        self.assertEqual(findings(one_way), [])
        both = self.entities((a, [("b", "many-to-one", b)]), (b, [("many", "one-to-many", a)]))
        three = self.entities((a, [("b", "many-to-one", b)]), (b, [("c", "many-to-many", c)]),
                              (c, [("a", "one-to-one", a)]))
        for g, circle in ((both, "%s -> %s -> %s" % (a, b, a)), (three, "%s -> %s -> %s -> %s" % (a, b, c, a))):
            self.assertEqual([d["code"] for d in findings(g)], ["CUSTOM_ENTITY_CYCLE"])
            self.assertIn(circle, findings(g)[0]["message"])

    def test_a_reference_to_another_apps_entity_is_a_warning(self):
        """It may exist in the shop; a table of Shopware's that does not exist cannot."""
        g = self.entities(("custom_entity_a", [("other", "many-to-one", "custom_entity_of_another_app")]))
        self.assertEqual([(d["level"], d["code"]) for d in findings(g)], [("warning", "CUSTOM_ENTITY_REFERENCE")])

    def test_templates_may_use_what_shopware_has(self):
        """Shopware's own constants and routes exist in every shop; only the extension's own are gone."""
        g = changed(COMPLETE, [(self.T, "{{ brand.name }}",
                                "{{ brand.name }}{{ constant('Shopware\\\\Core\\\\Defaults::LANGUAGE_SYSTEM') }}"
                                "<a href=\"{{ path('frontend.home.page') }}\" style=\"background: url('logo.png')\">"
                                "{# path('frontend.brand.gone') #}</a>")])
        self.assertEqual(findings(g), [])
        template = next(n for n in g.by_kind("storefront.template") if n.config["template"].endswith("brands.html.twig"))
        self.assertEqual(template.config["links"], ["frontend.script_endpoint", "frontend.home.page"])

    def test_an_app_may_use_its_own_entities_without_asking(self):
        """A shop grants an app read, create, update and delete on the custom entities it defines."""
        g = changed(COMPLETE, [("manifest.xml", "<crud>custom_entity_brand</crud>", "")])
        self.assertEqual(findings(g), [])
        other = changed(COMPLETE, [("manifest.xml", "<crud>custom_entity_brand</crud>", ""),
                                   self.CASES["SCRIPT_PERMISSION"][1]])
        self.assertEqual([d["code"] for d in findings(other)], ["SCRIPT_PERMISSION"])      # category is the shop's

    def test_a_template_that_asks_first_is_warned_not_refused(self):
        """Themes link to other extensions under a condition ({% if b2bSuite %}). That can be right, so it is a
        warning; `constant(...) is defined` is Twig's own question and no finding at all."""
        def found(twig):
            g = changed(COMPLETE, [(self.T, "{{ brand.name }}", "{{ brand.name }}" + twig)])
            return [(d["level"], d["code"]) for d in findings(g)]
        self.assertEqual(found("{% if b2bSuite %}{{ path('frontend.b2b.account') }}{% else %}-{% endif %}"),
                         [("warning", "TEMPLATE_UNKNOWN_ROUTE")])
        self.assertEqual(found("{% if b2bSuite %}{% endif %}{{ path('frontend.b2b.account') }}"),
                         [("error", "TEMPLATE_UNKNOWN_ROUTE")])
        self.assertEqual(found("{% if a %}{% if b %}{% endif %}{{ brand[constant('Acme\\\\Pay::KEY')] }}{% endif %}"),
                         [("warning", "TEMPLATE_PHP_CONSTANT")])
        self.assertEqual(found("{% if brand[constant('Acme\\\\Pay::KEY')] %}x{% endif %}"),
                         [("error", "TEMPLATE_PHP_CONSTANT")])             # the question itself reads it
        self.assertEqual(found("{% if constant('Acme\\\\Pay::KEY') is defined %}x{% endif %}"), [])
        self.assertEqual(found("{% if b2bSuite %}{{ path('frontend.b2b.account') }}{% endif %}"
                               "{{ path('frontend.b2b.account') }}"), [("error", "TEMPLATE_UNKNOWN_ROUTE")])

    def test_shopware_routes_are_read_from_its_source(self):
        try:
            for version in ("6.6", "6.7", "trunk"):
                sw.use(version)
                routes = sw.symbols()["routes"]
                for name in ("frontend.script_endpoint", "frontend.detail.page", "frontend.checkout.cart.page"):
                    self.assertIn(name, routes, version)       # the second is named by a class constant
                self.assertNotIn("frontend.frosh.share-basket.save", routes)
        finally:
            sw.use(None)

    def test_theme_labels_are_fine_where_shopware_still_reads_them(self):
        edit = self.CASES["THEME_LABELS_DEPRECATED"][1]
        try:
            sw.use("6.6")
            g = changed(COMPLETE, [edit])
            self.assertNotIn("THEME_LABELS_DEPRECATED", [d["code"] for d in g.diagnostics])
        finally:
            sw.use(None)
        self.assertEqual([sw.use(v) and sw.symbols()["themeSnippets"] for v in ("6.6", "6.7", "trunk")],
                         [False, True, True])
        sw.use(None)

    def test_administration_snippets_are_translations_not_code(self):
        g, files = graph(COMPLETE)
        admin = [n for n in g.nodes.values() if n.kind == "i18n.snippets" and n.config.get("scope") == "administration"]
        self.assertEqual(sorted(n.config["locale"] for n in admin), ["de-DE", "en-GB"])
        self.assertEqual([n.tier for n in admin], ["declarative", "declarative"])
        self.assertEqual([n.id for n in g.nodes.values() if n.kind == "admin.bundle"], [])
        self.assertEqual([n.id for n in g.nodes.values() if n.tier == "native"], [])

    def test_findings_name_the_rule(self):
        g = changed(COMPLETE, [self.CASES["WEBHOOK_PERMISSION"][1]])
        self.assertIn("category:read", findings(g)[0]["message"])
        g = changed(COMPLETE, [self.CASES["NOT_HOOKABLE"][1]])
        self.assertIn("product", findings(g)[0]["message"])             # lists what Shopware does send

    def test_cli_lint(self):
        def run(*args):
            return subprocess.run([sys.executable, "-m", "zx"] + list(args), cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        ok = run("lint", COMPLETE)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(run("lint", PLUGIN).returncode, 0)
        with tempfile.TemporaryDirectory() as tmp:
            name, files, _ = load(COMPLETE)
            for path, data in files.items():
                if path == "manifest.xml":
                    data = data.replace(b"<crud>order</crud>", b"")
                full = os.path.join(tmp, name, path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(data)
            bad = run("lint", os.path.join(tmp, name))
            self.assertEqual(bad.returncode, 1)
            self.assertIn(b"WEBHOOK_PERMISSION", bad.stdout)


class ConfigTabs(unittest.TestCase):
    """config.xml: cards inside tabs are capabilities of their own; the tab keeps its title."""

    def setUp(self):
        self.g, self.files = graph(COMPLETE)
        self.path = "Resources/config/config.xml"

    def test_tabs_and_cards(self):
        tabs = [n.config["name"] for n in self.g.by_kind("config.tab")]
        cards = [n.config["name"] for n in self.g.by_kind("config.card")]
        self.assertEqual((tabs, cards), (["general", "display"], ["service", "storefront"]))
        self.assertEqual(self.g.by_kind("config.tab")[0].config["title"], {"default": "General", "de-DE": "Allgemein"})

    def test_a_card_added_to_the_model_is_written(self):
        card = self.g.add("config.card", "declarative", "extra", {"title": {"default": "Extra"}, "name": "extra"})
        card.files.append(self.path)
        out = compile_graph(self.g)[self.path]
        self.assertIn(b"<title>Extra</title>", out)
        g2 = decompile(dict(self.files, **{self.path: out}), "SwagCompleteApp")
        self.assertEqual(len(g2.by_kind("config.card")), 3)
        self.assertEqual(g2.files[self.path]["mode"], "lifted")

    def test_titles_between_cards_keep_their_place(self):
        data = (b'<?xml version="1.0" encoding="UTF-8"?>\n<config><tab><card><title>A</title></card>'
                b'<title>T</title><card><title>B</title></card><name>t</name></tab><card><title>C</title></card></config>')
        proof, g = roundtrip({"manifest.xml": self.files["manifest.xml"], self.path: data}, "SwagCompleteApp")
        self.assertTrue(proof["identical"] and proof["modelComplete"])
        self.assertEqual(g.files[self.path]["mode"], "lifted")
        self.assertEqual(len(g.by_kind("config.card")), 3)
        regen = liftxml.emit(g, self.path, g.files[self.path], schemas.CONFIG)
        self.assertEqual(canon_tree(regen), canon_tree(data))


class PluginAsShopwareApp(unittest.TestCase):
    """The app a plugin is translated to has to be one Shopware installs."""

    def setUp(self):
        self.g, self.files = graph(PLUGIN)
        self.app, self.plan, self.contract = project(self.g, "https://b.example.com")
        self.out = compile_graph(self.app)

    @unittest.skipUnless(sw.xmllint(), "no xmllint on this machine")
    def test_shopware_schemas_accept_the_projection(self):
        result = sw.check_xsd(self.out)
        self.assertTrue(result)
        self.assertEqual([r for r in result if r["errors"]], [])

    def test_no_rule_is_broken(self):
        self.assertEqual([d for d in self.app.diagnostics if d["level"] == "error"], [])

    def test_what_the_schemas_demand_is_written(self):
        entities = self.out["Resources/entities.xml"].decode("utf-8")
        self.assertIn('store-api-aware="true"', entities)
        self.assertIn('store-api-aware="false"', entities)
        self.assertNotIn("::", entities)
        if self.app.by_kind("app.admin-module"):
            self.assertIn(' parent="', self.out["manifest.xml"].decode("utf-8"))

    def test_webhooks_come_with_their_privileges(self):
        perms = self.app.first("app.permissions").config
        for hook in self.app.by_kind("app.webhook"):
            for priv in sw.hookable(hook.config["event"]):
                self.assertIn(priv, sw.granted(perms))

    def test_field_names_given_as_constants(self):
        path = "src/Core/Content/Bundle/BundleDefinition.php"
        text = self.files[path].decode("utf-8")
        text = text.replace("new BoolField('active', 'active')", "new BoolField(self::FLAG, 'active')")
        text = text.replace("new ManyToOneAssociationField('product',",
                            "new ManyToOneAssociationField(ProductDefinition::ENTITY_NAME,")
        text = text.replace("public const ENTITY_NAME = 'swag_bundle';",
                            "public const ENTITY_NAME = 'swag_bundle';\n    public const FLAG = 'is_active';")
        g = decompile(dict(self.files, **{path: text.encode("utf-8")}), "SwagExamplePlugin")
        names = [f.get("storage") for f in g.by_kind("php.entity-definition")[0].config["entity"]["fields"]]
        self.assertIn("is_active", names)
        self.assertIn("product", names)
        self.assertEqual([n for n in names if n and "::" in n], [])

    def test_a_name_that_cannot_be_read_is_not_written(self):
        path = "src/Core/Content/Bundle/BundleDefinition.php"
        text = self.files[path].decode("utf-8").replace("new BoolField('active', 'active')",
                                                         "new BoolField(Unknown\\Thing::NAME, 'active')")
        g = decompile(dict(self.files, **{path: text.encode("utf-8")}), "SwagExamplePlugin")
        app, plan, _ = project(g)
        entities = compile_graph(app)["Resources/entities.xml"].decode("utf-8")
        self.assertNotIn("::", entities)
        step = next(p for p in plan if p["kind"] == "php.entity-definition")
        self.assertEqual(step["verdict"], "partial")
        self.assertIn("name not readable", step["why"])

    TEMPLATE = "Resources/views/storefront/component/buy-widget/buy-widget.html.twig"
    DEFINITION = "src/Core/Content/Bundle/BundleDefinition.php"

    def changed_plugin(self, path, old, new, extra=None):
        text = self.files[path].decode("utf-8")
        self.assertIn(old, text)
        files = dict(self.files, **{path: text.replace(old, new).encode("utf-8")})
        files.update(extra or {})
        g = decompile(files, "SwagExamplePlugin")
        app, plan, _ = project(g, "https://b.example.com")
        return app, plan, compile_graph(app)

    def test_a_php_constant_in_a_template_becomes_its_value(self):
        """An app has no PHP classes; the template of the plugin reads one. Its value is known, so it is written."""
        self.assertIn("constant('Swag\\\\ExamplePlugin", self.files["src/" + self.TEMPLATE].decode("utf-8"))
        text = self.out[self.TEMPLATE].decode("utf-8")
        self.assertIn("data-entity=\"{{ 'swag_bundle' }}\"", text)
        self.assertNotIn("constant(", text)
        step = next(p for p in self.plan if p["kind"] == "storefront.template")
        self.assertEqual(step["verdict"], "partial")
        self.assertIn("1 PHP constant(s) replaced by their values", step["why"])

    def test_a_constant_that_cannot_be_read_is_said(self):
        app, plan, out = self.changed_plugin("src/" + self.TEMPLATE, "Core\\\\Content\\\\Bundle\\\\BundleDefinition::ENTITY_NAME",
                                             "Gone\\\\Elsewhere::NAME")
        self.assertIn("constant('Swag\\\\ExamplePlugin\\\\Gone\\\\Elsewhere::NAME')", out[self.TEMPLATE].decode("utf-8"))
        step = next(p for p in plan if p["kind"] == "storefront.template")
        self.assertEqual(step["verdict"], "manual")
        self.assertIn("Swag\\ExamplePlugin\\Gone\\Elsewhere::NAME", step["why"])
        found = [d for d in app.diagnostics if d["level"] in ("error", "warning")]
        self.assertEqual([(d["level"], d["code"]) for d in found], [("warning", "TEMPLATE_PHP_CONSTANT")])
        self.assertIn("under a condition", found[0]["message"])           # {% if page.extensions.swagBundles %}
        app, plan, out = self.changed_plugin("src/" + self.TEMPLATE, "    {{ parent() }}",
                                             "    {{ parent() }}{{ constant('Not\\\\There::AT_ALL') }}")
        self.assertEqual([(d["level"], d["code"]) for d in app.diagnostics if d["level"] in ("error", "warning")],
                         [("error", "TEMPLATE_PHP_CONSTANT")])

    def test_a_link_to_a_route_of_the_plugin_reaches_a_script(self):
        """Nor has an app routes. The link goes to the one route an app can add to, and a script stands in."""
        text = self.out[self.TEMPLATE].decode("utf-8")
        self.assertIn("path('frontend.script_endpoint', ({ id: page.product.id })|merge({'hook': 'swag-bundle-detail'}))",
                      text)
        self.assertNotIn("frontend.swag.bundle", text)
        scripts = sorted(p for p in self.out if p.startswith("Resources/scripts/"))
        self.assertEqual(scripts, ["Resources/scripts/storefront-swag-bundle-detail/swag-bundle-detail.twig"])
        stub = self.out[scripts[0]].decode("utf-8")           # only the route a template links to gets one
        for part in ("frontend.swag.bundle.detail   GET /bundle/{id}", "BundleController::detail", ", 501)",
                     "hook.setResponse(services.response.json("):
            self.assertIn(part, stub)
        node = next(n for n in self.app.by_kind("app.script"))
        self.assertEqual((node.config["hook"], node.tier), ("storefront-swag-bundle-detail", "sandbox"))
        self.assertIn("script:hook:storefront-swag-bundle-detail", node.effects)
        template = next(p for p in self.plan if p["kind"] == "storefront.template")
        self.assertIn("1 link(s) to the plugin's routes pointed at script endpoints", template["why"])
        controller = next(p for p in self.plan if p["kind"] == "php.controller")
        self.assertEqual(controller["verdict"], "manual")
        self.assertIn("The templates link to 1 of them", controller["why"])
        self.assertIn("storefront-swag-bundle-detail", controller["why"])

    def test_the_projected_app_reads_back_as_written(self):
        again = decompile(self.out, self.app.meta["name"])
        self.assertEqual(compile_graph(again), self.out)
        self.assertEqual([d["code"] for d in again.diagnostics if d["level"] in ("error", "warning")], [])
        template = next(n for n in again.by_kind("storefront.template"))
        self.assertEqual(template.config["links"], ["frontend.script_endpoint"])
        self.assertNotIn("constants", template.config)

    def test_rerouting_keeps_what_the_call_carried(self):
        from zx.decompile import inline_constants, reroute, twig_constants, twig_routes
        text = ("<i style=\"background: url('x.png')\">{# path('a.gone') #}</i>"
                "{{ path('a.b') }} {{ url('a.b', {x: {y: [1, f(2)]}, s: ')'}, true) }} {{ seoUrl('a.c', p) }} "
                "{{ path(name) }} {% set u = path('frontend.home.page') %}")
        self.assertEqual(twig_routes(text), ["a.b", "a.c", "frontend.home.page"])
        out, count = reroute(text, {"a.b": "a-b", "a.c": "a-c"})
        self.assertEqual(count, 3)
        self.assertIn("{{ path('frontend.script_endpoint', {'hook': 'a-b'}) }}", out)
        self.assertIn("{{ url('frontend.script_endpoint', ({x: {y: [1, f(2)]}, s: ')'})|merge({'hook': 'a-b'}), true) }}", out)
        self.assertIn("{{ seoUrl('frontend.script_endpoint', (p)|merge({'hook': 'a-c'})) }}", out)
        for kept in ("url('x.png')", "{# path('a.gone') #}", "{{ path(name) }}", "path('frontend.home.page')"):
            self.assertIn(kept, out)
        self.assertEqual(twig_routes(out), ["frontend.script_endpoint", "frontend.home.page"])
        text = "{{ constant('A\\\\B::C') }} {{ constant(\"\\\\A\\\\B::D\") }} {{ constant('A\\\\B::E') }}"
        self.assertEqual(twig_constants(text), ["A\\B::C", "A\\B::D", "A\\B::E"])
        self.assertEqual(inline_constants(text, {"A\\B::C": "it's", "A\\B::D": "d", "A\\B::E": None}),
                         ("{{ 'it\\'s' }} {{ 'd' }} {{ constant('A\\\\B::E') }}", 2))

    def test_entities_that_point_back_are_left_to_shopware(self):
        """Shopware adds the reverse side of every association itself. A plugin declares both sides, and itself
        as parent; an app that did the same would install and then crash every request of the shop."""
        more = """            new BoolField('active', 'active'),
            new ManyToOneAssociationField('parent', 'parent_id', self::class, 'id', false),
            new OneToManyAssociationField('items', BundleItemDefinition::class, 'bundle_id'),
            new ManyToOneAssociationField('erp', 'erp_id', \\Other\\Vendor\\ErpRecordDefinition::class, 'id', false),"""
        text = self.files[self.DEFINITION].decode("utf-8").replace("            new BoolField('active', 'active'),", more)
        item = text.replace("class BundleDefinition", "class BundleItemDefinition").replace(
            "'swag_bundle'", "'swag_bundle_item'").replace(
            "new OneToManyAssociationField('items', BundleItemDefinition::class, 'bundle_id'),",
            "new ManyToOneAssociationField('bundle', 'bundle_id', BundleDefinition::class, 'id', false),")
        app, plan, out = self.changed_plugin(
            self.DEFINITION, "            new BoolField('active', 'active'),", more,
            {self.DEFINITION.replace("BundleDefinition", "BundleItemDefinition"): item.encode("utf-8")})
        entities = out["Resources/entities.xml"].decode("utf-8")
        self.assertIn('<one-to-many name="items" reference="custom_entity_swag_bundle_item" store-api-aware="false" '
                      'on-delete="cascade"/>', entities)                 # the parent's side stays
        for gone in ('name="parent"', 'name="bundle"', 'name="erp"', "erp_record"):
            self.assertNotIn(gone, entities)
        self.assertEqual([d["code"] for d in app.diagnostics if d["level"] in ("error", "warning")], [])
        why = " ".join(p["why"] for p in plan if p["kind"] == "php.entity-definition")
        for reason in ("parent (refers to its own entity", "bundle (is the reverse side of an association",
                       "erp (refers to erp_record, which is not an entity of"):
            self.assertIn(reason, why)
        if sw.xmllint():
            self.assertEqual([r for r in sw.check_xsd(out) if r["errors"]], [])

    def test_custom_fields_need_a_label(self):
        """Shopware installs a custom-fields-aware entity only if it names a string field as its label."""
        flag = "            new BoolField('active', 'active'),"
        app, plan, out = self.changed_plugin(self.DEFINITION, flag, flag + "\n            new CustomFields(),")
        self.assertIn('<entity name="custom_entity_swag_bundle" custom-fields-aware="true" label-property="name">',
                      out["Resources/entities.xml"].decode("utf-8"))
        self.assertEqual([d["code"] for d in app.diagnostics if d["level"] == "error"], [])
        name = "(new StringField('name', 'name'))->addFlags(new Required(), new ApiAware()),"
        app, plan, out = self.changed_plugin(self.DEFINITION, name, "new CustomFields(),")
        self.assertNotIn("custom-fields-aware", out["Resources/entities.xml"].decode("utf-8"))
        self.assertIn("CustomFields (Shopware needs a string field", next(
            p["why"] for p in plan if p["kind"] == "php.entity-definition"))

    def test_a_cascade_into_shopwares_tables_is_not_written(self):
        """From a custom entity to a table of Shopware's, one-to-many may only set null."""
        flag = "            new BoolField('active', 'active'),"
        app, plan, out = self.changed_plugin(
            self.DEFINITION, flag, flag + "\n            new OneToManyAssociationField('orders', "
            "\\Shopware\\Core\\Checkout\\Order\\OrderDefinition::class, 'bundle_id'),")
        self.assertIn('<one-to-many name="orders" reference="order" store-api-aware="false" on-delete="set-null"/>',
                      out["Resources/entities.xml"].decode("utf-8"))
        self.assertEqual([d["code"] for d in app.diagnostics if d["level"] == "error"], [])

    def test_a_repository_is_not_guessed_from_a_variable_name(self):
        path = "src/Service/ErpClient.php"
        text = self.files[path].decode("utf-8")
        self.assertIn("class ErpClient", text)
        g, _ = graph(PLUGIN)
        known = set(sw.symbols()["entities"]) | {"swag_bundle"}
        for n in g.nodes.values():
            for e in n.effects:
                parts = e.split(":", 2)
                if parts[0] == "dal" and parts[1] in ("read", "write", "delete"):
                    self.assertIn(parts[2], known, e)


# What a real shop does with the complete app although nothing is wrong with it: said, not counted.
NOTES = [("info", "THEME_APP"), ("info", "SHIPPING_WITHOUT_PRICE")]


def findings(g):
    """The diagnostics without the notes every correct version of the complete app carries."""
    return [d for d in g.diagnostics if (d["level"], d["code"]) not in NOTES]


def signed(data, secret):
    """HMAC-SHA256 as Shopware computes it; written here, not taken from the generated code."""
    import hashlib
    import hmac
    data = data if isinstance(data, bytes) else data.encode("utf-8")
    return hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()


class Backend(unittest.TestCase):
    """The backend ZX writes for an app speaks Shopware's app protocol."""

    def write(self, path, tmp):
        g, _ = graph(path)
        app, plan, contract = project(g, "https://b.example.com")
        files = backend.generate(app, contract, plan, None if app is g else g)
        for name, data in files.items():
            full = os.path.join(tmp, name)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return app, files

    def test_every_declared_url_is_an_endpoint(self):
        g, _ = graph(COMPLETE)
        registration, eps = backend.endpoints(g)
        self.assertEqual(registration, "/register")
        types = sorted(set(e["type"] for e in eps))
        self.assertEqual(types, sorted([
            "webhook", "action", "module", "payment-pay", "payment-finalize", "payment-validate", "payment-refund",
            "payment-recurring", "tax", "gateway-checkout", "gateway-context", "gateway-inAppPurchases",
            "flow-action", "mcp-tool", "mcp-prompt", "mcp-resource"]))
        self.assertEqual(len(set(e["fn"] for e in eps)), len(eps))
        self.assertTrue(all(e["type"] in backend.TYPES for e in eps))
        urls = [u for n in g.nodes.values() for k, u in n.config.items()
                if isinstance(u, str) and u.startswith("https://brands.example.com/") and k != "privacy"
                and n.kind not in ("app.setup", "app.base-app-url")]
        self.assertTrue(set(u.split("brands.example.com", 1)[1] for u in urls) <= set(e["path"] for e in eps))

    def test_generated_selftest_passes(self):
        for path in (COMPLETE, APP, PLUGIN):
            with tempfile.TemporaryDirectory() as tmp:
                self.write(path, tmp)
                r = subprocess.run([sys.executable, "selftest.py"], cwd=tmp, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
                self.assertEqual(r.returncode, 0, r.stdout.decode("utf-8") + r.stderr.decode("utf-8"))
                self.assertIn(b"0 failed", r.stdout)

    def test_protocol_with_signatures_computed_here(self):
        import importlib.util
        import threading
        import urllib.error
        import urllib.parse
        import urllib.request

        def http(method, url, body=None, headers=None):
            req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, dict((k.lower(), v) for k, v in r.headers.items()), r.read()
            except urllib.error.HTTPError as e:
                return e.code, dict((k.lower(), v) for k, v in e.headers.items()), e.read()

        with tempfile.TemporaryDirectory() as tmp:
            self.write(COMPLETE, tmp)
            mods = {}
            for name in ("server", "handlers"):
                spec = importlib.util.spec_from_file_location("zx_generated_" + name, os.path.join(tmp, name + ".py"))
                mods[name] = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mods[name])
            app_secret = "app-secret-of-this-test"
            quiet = os.environ.get("QUIET")
            os.environ["QUIET"] = "1"
            server, app = mods["server"].serve(mods["handlers"], app_secret, "http://127.0.0.1",
                                               os.path.join(tmp, "shops.json"))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = "http://127.0.0.1:%d" % server.server_address[1]
            try:
                self.assertEqual(http("GET", base + "/health")[0], 200)
                query = urllib.parse.urlencode({"shop-id": "shopA", "shop-url": "https://shop.example.com",
                                                "timestamp": "1700000000"})
                url = base + "/register?" + query
                self.assertEqual(http("GET", url)[0], 401)
                self.assertEqual(http("GET", url, headers={"shopware-app-signature": signed(query, "other")})[0], 401)
                status, _, raw = http("GET", url, headers={"shopware-app-signature": signed(query, app_secret)})
                self.assertEqual(status, 200)
                reply = json.loads(raw.decode("utf-8"))
                self.assertEqual(reply["proof"],
                                 signed("shopA" + "https://shop.example.com" + "SwagCompleteApp", app_secret))
                secret = reply["secret"]
                confirm = base + urllib.parse.urlparse(reply["confirmation_url"]).path
                body = json.dumps({"apiKey": "k", "secretKey": "s", "timestamp": "1700000001",
                                   "shopUrl": "https://shop.example.com", "shopId": "shopA"}).encode("utf-8")

                # Before the confirmation the shop is not trusted.
                hook = json.dumps({"source": {"url": "https://shop.example.com", "shopId": "shopA"},
                                   "data": {"event": "product.written", "payload": []}}).encode("utf-8")
                self.assertEqual(http("POST", base + "/webhook/product-written", hook,
                                      {"shopware-shop-signature": signed(hook, secret)})[0], 401)
                self.assertEqual(http("POST", confirm, body, {"shopware-shop-signature": signed(body, "x")})[0], 401)
                self.assertEqual(http("POST", confirm, body, {"shopware-shop-signature": signed(body, secret)})[0], 204)

                self.assertEqual(http("POST", base + "/webhook/product-written", hook,
                                      {"shopware-shop-signature": signed(hook, "x")})[0], 401)
                self.assertIn(http("POST", base + "/webhook/product-written", hook,
                                   {"shopware-shop-signature": signed(hook, secret)})[0], (200, 204))
                other = hook.replace(b"shopA", b"shopB")
                self.assertEqual(http("POST", base + "/webhook/product-written", other,
                                      {"shopware-shop-signature": signed(other, secret)})[0], 401)

                action = json.dumps({"source": {"url": "https://shop.example.com", "shopId": "shopA"},
                                     "data": {"ids": ["1"], "entity": "product", "action": "syncBrand"}}).encode("utf-8")
                status, headers, raw = http("POST", base + "/action/sync-brand", action,
                                            {"shopware-shop-signature": signed(action, secret)})
                self.assertEqual(status, 200)
                self.assertEqual(headers["shopware-app-signature"], signed(raw, secret))
                self.assertEqual(json.loads(raw.decode("utf-8"))["actionType"], "notification")

                tool = json.dumps({"tool": "find-brand", "arguments": {"name": "x"},
                                   "source": {"url": "https://shop.example.com", "shopId": "shopA",
                                              "appVersion": "2.0.0"}}).encode("utf-8")
                status, headers, raw = http("POST", base + "/mcp/find-brand", tool,
                                            {"shopware-shop-signature": signed(tool, secret)})
                self.assertEqual(status, 200)
                answer = json.loads(raw.decode("utf-8"))                # the stub says what it is
                self.assertEqual((answer["success"], "find-brand" in answer["error"]), (False, True), answer)
                self.assertEqual(headers["shopware-app-signature"], signed(raw, secret))

                # Shopware checks the signature of an answer before its status: an empty answer and a
                # failing one are signed too (an unsigned 501 breaks a checkout with "could not verify").
                def ask(path, more=None):
                    body = {"source": {"url": "https://shop.example.com", "shopId": "shopA"}}
                    body.update(more or {})
                    data = json.dumps(body).encode("utf-8")
                    status, headers, raw = http("POST", base + path, data, {"shopware-shop-signature": signed(data, secret)})
                    self.assertEqual(headers.get("shopware-app-signature"), signed(raw, secret), path)
                    return status, json.loads(raw.decode("utf-8")) if raw else None

                self.assertEqual(ask("/webhook/order-placed", {"data": {"event": "checkout.order.placed"}}), (204, None))
                self.assertEqual(ask("/tax/process"), (200, {}))                    # the shop keeps its own taxes
                self.assertEqual(ask("/payment/validate"), (200, {"preOrderPayment": {}}))
                status, answer = ask("/payment/pay")
                self.assertEqual((status, "brandPay" in answer["message"]), (200, True))    # a failed payment, not a crash
                self.assertEqual(ask("/gateway/checkout"), (200, []))

                def unwritten(shop, payload):
                    raise NotImplementedError("tax_brand_tax")
                kept, mods["handlers"].tax_brand_tax = mods["handlers"].tax_brand_tax, unwritten
                status, answer = ask("/tax/process")
                self.assertEqual((status, "not implemented" in answer["error"]), (501, True))
                mods["handlers"].tax_brand_tax = lambda shop, payload: 1 // 0
                said = io.StringIO()
                with contextlib.redirect_stderr(said):                              # the server reports the failure
                    self.assertEqual(ask("/tax/process")[0], 500)
                self.assertIn("ZeroDivisionError", said.getvalue())
                mods["handlers"].tax_brand_tax = kept

                frame = "shop-id=shopA&shop-url=https%3A%2F%2Fshop.example.com&timestamp=1700000002&sw-version=6.7.0.0"
                self.assertEqual(http("GET", "%s/admin/dashboard?%s&shopware-shop-signature=%s"
                                      % (base, frame, signed(frame, "x")))[0], 401)
                self.assertEqual(http("GET", "%s/admin/dashboard?%s&shopware-shop-signature=%s"
                                      % (base, frame, signed(frame, secret)))[0], 200)

                # A registered shop registers again only with its current secret, and gets a new one.
                self.assertEqual(http("GET", url, headers={"shopware-app-signature": signed(query, app_secret)})[0], 401)
                status, _, raw = http("GET", url, headers={"shopware-app-signature": signed(query, app_secret),
                                                           "shopware-shop-signature": signed(query, secret)})
                self.assertEqual(status, 200)
                self.assertNotEqual(json.loads(raw.decode("utf-8"))["secret"], secret)
                self.assertEqual(http("POST", base + "/not-declared", b"{}")[0], 404)
            finally:
                server.shutdown()
                server.server_close()
                if quiet is None:
                    del os.environ["QUIET"]
                else:
                    os.environ["QUIET"] = quiet

    def test_a_plugin_backend_names_what_it_takes_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            app, files = self.write(PLUGIN, tmp)
            self.assertIn("PORTING.md", files)
            self.assertTrue(any(p.startswith("legacy/") and p.endswith(".php") for p in files))
            handlers = files["handlers.py"]
            handlers = handlers.decode("utf-8") if isinstance(handlers, bytes) else handlers
            self.assertIn("OrderSubscriber", handlers)
            self.assertIn("def job_", handlers)
            compile(handlers, "handlers.py", "exec")
            listed = json.loads(files["endpoints.json"] if isinstance(files["endpoints.json"], str)
                                else files["endpoints.json"].decode("utf-8"))
            self.assertTrue(listed)

    def test_an_app_can_be_pointed_at_the_generated_backend(self):
        g, files = graph(COMPLETE)
        moved = backend.rehost(g, "https://tunnel.example.net/")
        out = compile_graph(g)
        self.assertEqual(moved, len(backend.endpoints(g)[1]) + 1)        # every endpoint and the registration
        for path in ("manifest.xml", "Resources/mcp.xml", "Resources/flow.xml"):
            self.assertNotIn(b"https://brands.example.com/webhook", out[path])
        manifest = out["manifest.xml"].decode("utf-8")
        self.assertIn("<registrationUrl>https://tunnel.example.net/register</registrationUrl>", manifest)
        self.assertIn('url="https://tunnel.example.net/webhook/product-written"', manifest)
        self.assertIn("<host>tunnel.example.net</host>", manifest)
        self.assertNotIn("<secret>", manifest)
        self.assertIn("<privacy>https://brands.example.com/privacy</privacy>", manifest)   # not a backend URL
        self.assertIn("<tracking-url>https://brands.example.com/track/%s</tracking-url>", manifest)
        self.assertEqual(sorted(p for p in out if out[p] != files[p]),
                         ["Resources/flow.xml", "Resources/mcp.xml", "manifest.xml"])
        again = decompile(out, "SwagCompleteApp")
        self.assertEqual(findings(again), [])
        self.assertEqual([e["path"] for e in backend.endpoints(again)[1]], [e["path"] for e in backend.endpoints(g)[1]])
        if sw.xmllint():
            self.assertEqual([r for r in sw.check_xsd(out) if r["errors"]], [])
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "zx", "backend", COMPLETE, "-o", tmp, "--backend",
                                "https://tunnel.example.net"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(r.returncode, 0, r.stderr)
            name, packed, _ = load(os.path.join(tmp, "SwagCompleteApp.rehosted-app.zip"))
            self.assertEqual(packed["manifest.xml"], out["manifest.xml"])

    def test_a_local_shop_gets_a_development_secret_and_a_plain_host(self):
        """A shop on this machine cannot ask the store for the secret, and it compares hosts without the port."""
        g, _ = graph(COMPLETE)
        backend.rehost(g, "http://host.docker.internal:8000", "dev-secret-of-this-test")
        manifest = compile_graph(g)["manifest.xml"].decode("utf-8")
        self.assertIn("<registrationUrl>http://host.docker.internal:8000/register</registrationUrl>", manifest)
        self.assertIn("<secret>dev-secret-of-this-test</secret>", manifest)
        self.assertIn("<host>host.docker.internal</host>", manifest)
        self.assertNotIn("<host>host.docker.internal:8000</host>", manifest)
        again = decompile(compile_graph(g), "SwagCompleteApp")
        self.assertEqual([d["code"] for d in findings(again)], ["SECRET_IN_MANIFEST"])
        if sw.xmllint():
            self.assertEqual([r for r in sw.check_xsd(compile_graph(g)) if r["errors"]], [])
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "zx", "backend", COMPLETE, "-o", tmp, "--backend",
                                "http://host.docker.internal:8000", "--dev-secret", "dev-secret-of-this-test"],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(r.returncode, 0, r.stderr)
            packed = load(os.path.join(tmp, "SwagCompleteApp.rehosted-app.zip"))[1]
            self.assertEqual(packed["manifest.xml"].decode("utf-8"), manifest)

    def test_a_plugin_gets_its_app_built_for_the_backend(self):
        """`zx backend <plugin> --backend URL` writes the app next to the backend: one command to a shop test."""
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "zx", "backend", PLUGIN, "-o", tmp, "--backend",
                                "http://host.docker.internal:8001", "--dev-secret", "dev-secret-of-this-test"],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.exists(os.path.join(tmp, "SwagExamplePlugin.backend", "server.py")))
            name, packed, _ = load(os.path.join(tmp, "SwagExamplePlugin.cloud-app.zip"))
            manifest = packed["manifest.xml"].decode("utf-8")
            self.assertIn("<registrationUrl>http://host.docker.internal:8001/register</registrationUrl>", manifest)
            self.assertIn("<secret>dev-secret-of-this-test</secret>", manifest)
            self.assertIn("http://host.docker.internal:8001/webhook/", manifest)
            self.assertIn("Resources/scripts/storefront-swag-bundle-detail/swag-bundle-detail.twig", packed)
            app = decompile(packed, name)
            self.assertEqual([d["code"] for d in app.diagnostics if d["level"] == "error"], [])

    def test_cli_keeps_handlers_that_were_edited(self):
        def run(*args):
            return subprocess.run([sys.executable, "-m", "zx"] + list(args), cwd=ROOT, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("backend", COMPLETE, "-o", tmp).returncode, 0)
            handlers = os.path.join(tmp, "SwagCompleteApp.backend", "handlers.py")
            self.assertTrue(os.path.exists(os.path.join(tmp, "SwagCompleteApp.backend", "server.py")))
            with open(handlers, "a") as fh:
                fh.write("\n# my work\n")
            self.assertEqual(run("backend", COMPLETE, "-o", tmp).returncode, 0)
            with open(handlers) as fh:
                self.assertIn("# my work", fh.read())
            self.assertEqual(run("backend", COMPLETE, "-o", tmp, "--force").returncode, 0)
            with open(handlers) as fh:
                self.assertNotIn("# my work", fh.read())


class PhpHost(unittest.TestCase):
    """zx host: the plugin's PHP runs unchanged in a service; the app carries the bridge to it."""

    @classmethod
    def setUpClass(cls):
        cls.g, cls.source = graph(PLUGIN)
        cls.app, cls.host, cls.plan, cls.info = hostgen.build(cls.g, "https://host.example/", "dev-secret", ["customer:read"])

    def text(self, path):
        return self.app[path].decode("utf-8")

    def test_the_plugin_is_carried_byte_for_byte(self):
        carried = dict((k[len("plugin/"):], v) for k, v in self.host.items() if k.startswith("plugin/"))
        php = [k for k in carried if k.endswith(".php")]
        self.assertGreater(len(php), 5)
        for path in php:
            self.assertEqual(carried[path], self.source[path], path)

    def test_the_runtime_comes_along(self):
        for path in ("runtime/boot.php", "runtime/bin/zx", "runtime/src/Linker.php", "runtime/src/Remote/Repository.php",
                     "runtime/src/Http/Call.php", "public/index.php", "composer.json", "Dockerfile", "README.md"):
            self.assertIn(path, self.host)
        config = json.loads(self.host["host.json"])
        self.assertEqual(config["url"], "https://host.example")
        self.assertEqual(config["plugin"]["class"], "Swag\\ExamplePlugin\\SwagExamplePlugin")
        self.assertEqual(config["entities"], {"swag_bundle": "custom_entity_swag_bundle"})
        self.assertEqual(config["ticket"], self.info["ticket"])
        self.assertIn("shopware/core", json.loads(self.host["composer.json"])["require"])
        # Shopware's own routes, so that a redirect of the plugin to one of them can be built outside the shop
        self.assertEqual(json.loads(self.host["shop-routes.json"])["frontend.checkout.cart.page"], "/checkout/cart")

    def test_every_storefront_route_has_an_entry_in_the_shop(self):
        self.assertEqual([r["hook"] for r in self.info["routes"]], ["swag-bundle-delete", "swag-bundle-detail"])
        for route in self.info["routes"]:
            script = self.text("Resources/scripts/storefront-%s/%s.twig" % (route["hook"], route["hook"]))
            self.assertIn("'hook': '%s'" % route["hook"], script)
            self.assertIn("storefront/zx/run.html.twig", script)
            self.assertNotIn("501", script)                    # no stub: the route is served
        base = self.text("Resources/views/storefront/base.html.twig")
        self.assertIn("routes: ['swag-bundle-delete', 'swag-bundle-detail']", base)
        self.assertIn("path('frontend.gateway.context')", base)
        self.assertIn("window.fetch = function", base)
        self.assertIn("XMLHttpRequest.prototype.send", base)

    def test_the_bridge_script_is_balanced(self):
        for a, b in ("{}", "()", "[]"):
            self.assertEqual(hostgen.BRIDGE_JS.count(a), hostgen.BRIDGE_JS.count(b), a + b)

    def test_the_answer_comes_back_through_a_ticket(self):
        finish = self.text("Resources/scripts/storefront-zx-finish-swag-example-plugin/zx-finish-swag-example-plugin.twig")
        # the hook carries the app's name: a shop runs a hook's scripts of every app, and two hosted apps would
        # answer each other's tickets with "not found"
        self.assertEqual(hostgen.finish_hook("SwagExamplePlugin"), "zx-finish-swag-example-plugin")
        self.assertIn("finish: 'zx-finish-swag-example-plugin'", self.text("Resources/views/storefront/base.html.twig"))
        self.assertIn("cfg.endpoint.replace('__ZX__', cfg.finish)", hostgen.BRIDGE_JS)
        ticket = self.info["ticket"]
        self.assertTrue(ticket.startswith("ce_zxt_"))
        self.assertIn("services.repository.search('%s'" % ticket, finish)
        self.assertIn("services.writer.delete('%s'" % ticket, finish)     # read once
        self.assertIn("services.response.redirect(a.route", finish)
        self.assertIn("services.response.render(a.view", finish)
        self.assertIn('<entity name="%s">' % ticket, self.text("Resources/entities.xml"))

    def test_shopware_entities_are_loaded_in_the_shop(self):
        finish = self.text("Resources/scripts/storefront-zx-finish-swag-example-plugin/zx-finish-swag-example-plugin.twig")
        self.assertIn("services.store.search(load.entity, load.criteria)", finish)
        self.assertEqual(finish.count("['@zx'] is defined"), hostgen.HYDRATE_DEPTH)
        self.assertEqual(hostgen._hydrate("x", 0), "x")
        self.assertIn("x|map(z1 => z1)", hostgen._hydrate("x", 1))

    def test_the_manifest_leads_to_the_host(self):
        root = ET.fromstring(self.app["manifest.xml"])
        self.assertEqual(root.findtext("setup/registrationUrl"), "https://host.example/register")
        self.assertEqual(root.findtext("setup/secret"), "dev-secret")
        self.assertEqual(root.findtext("gateways/context"), "https://host.example/gateway/context")
        order = [child.tag for child in root]
        self.assertEqual(order, sorted(order, key=hostgen.MANIFEST_ORDER.index))
        granted = set((el.tag, el.text) for el in root.find("permissions"))
        for needed in (("permission", "context_gateway"), ("read", "system_config"), ("read", "sales_channel_domain"),
                       ("read", self.info["ticket"]), ("create", self.info["ticket"]), ("delete", self.info["ticket"]),
                       ("read", "customer")):
            self.assertIn(needed, granted)

    def test_the_app_is_one_zx_accepts(self):
        self.assertEqual([d for d in self.info["diagnostics"] if d["level"] == "error"], [])

    @unittest.skipUnless(sw.xmllint(), "no xmllint on this machine")
    def test_shopware_schemas_accept_the_app(self):
        result = sw.check_xsd(self.app)
        self.assertTrue(result)
        self.assertEqual([r for r in result if r["errors"]], [])

    def test_the_plan_says_where_the_code_runs(self):
        by_kind = dict((p["kind"], p) for p in self.plan if p["target"] == "PHP host")
        self.assertEqual(by_kind["php.controller"]["verdict"], "remote")
        self.assertIn("/storefront/script/swag-bundle-detail", by_kind["php.controller"]["why"])
        self.assertIn("php.service", by_kind)

    def test_a_block_the_plugin_has_already_gets_the_bridge_inside(self):
        block = "{% block base_body_script %}\n    {{ parent() }}\n    <script>BRIDGE</script>\n{% endblock %}\n"
        own = ("{% sw_extends 'x' %}\n{% block base_body_script %}\n{{ parent() }}{% block inner %}i{% endblock %}OWN\n"
               "{% endblock %}\n{% block other %}{% endblock %}\n")
        merged = hostgen._into_block(own, "base_body_script", block)
        self.assertEqual(merged.count("{% block base_body_script %}"), 1)
        self.assertLess(merged.index("OWN"), merged.index("BRIDGE"))
        self.assertLess(merged.index("BRIDGE"), merged.index("{% block other %}"))
        self.assertIn("BRIDGE", hostgen._into_block("{% sw_extends 'x' %}\n", "base_body_script", block))

    def test_a_many_to_many_needs_its_mapping_entity(self):
        xml = (b'<entities><entity name="custom_entity_a"><fields><many-to-many name="customers" reference="customer"/>'
               b'</fields></entity></entities>')
        self.assertEqual(hostgen.mapping_grants(xml), ["custom_entity_a_customers:read", "custom_entity_a_customers:create",
                                                       "custom_entity_a_customers:delete"])
        self.assertEqual(hostgen.mapping_grants(None), [])

    def test_criteria_paths_become_read_rights(self):
        php = (b"<?php $criteria->addAssociation('product.cover.media'); $c->addFilter(new EqualsFilter('order.id', $x));"
               b" $this->log('not.a.path');")
        found = hostgen.reads(self.g, {"src/Any.php": php})
        self.assertIn("product_media:read", found)
        self.assertIn("media:read", found)
        self.assertNotIn("custom_entity_swag_bundle:read", found)     # its own entities are granted anyway

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "zx", "host", PLUGIN, "-o", tmp, "--url", "https://h.example"],
                               cwd=ROOT, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(b"/storefront/script/swag-bundle-detail", r.stdout)
            for name in ("SwagExamplePlugin.host/host.json", "SwagExamplePlugin.host/runtime/boot.php",
                         "SwagExamplePlugin.host-app/manifest.xml", "SwagExamplePlugin.host-app.zip",
                         "SwagExamplePlugin.host-plan.json"):
                self.assertTrue(os.path.exists(os.path.join(tmp, name)), name)
            r = subprocess.run([sys.executable, "-m", "zx", "host", APP, "-o", tmp, "--url", "https://h.example"],
                               cwd=ROOT, capture_output=True)
            self.assertEqual(r.returncode, 2)
            self.assertIn(b"is an app", r.stderr)
            # the bridge needs the context gateway
            r = subprocess.run([sys.executable, "-m", "zx", "--shopware", "6.6.10.32", "host", PLUGIN, "-o", tmp,
                                "--url", "https://h.example"], cwd=ROOT, capture_output=True)
            self.assertEqual(r.returncode, 2)
            self.assertIn(b"no context gateway", r.stderr)


class HostAdministration(unittest.TestCase):
    """The plugin's administration module, its Admin API routes and its SQL, in the host."""

    @classmethod
    def setUpClass(cls):
        cls.g, cls.source = graph(PLUGIN)
        cls.app, cls.host, cls.plan, cls.info = hostgen.build(cls.g, "https://host.example/", "dev-secret", (), "https://admin.example/")

    def test_the_module_opens_at_the_address_a_browser_reaches(self):
        root = ET.fromstring(self.app["manifest.xml"])
        module = root.find("admin/module")
        self.assertEqual(module.get("source"), "https://admin.example/admin/swag-bundle")
        self.assertEqual(root.find("setup/registrationUrl").text, "https://host.example/register")
        # without one, the browser is sent where the shop is sent
        app, _, _, _ = hostgen.build(self.g, "https://host.example")
        self.assertEqual(ET.fromstring(app["manifest.xml"]).find("admin/module").get("source"), "https://host.example/admin/swag-bundle")

    def test_the_host_knows_the_route_the_menu_entry_opens(self):
        self.assertEqual(self.info["adminModules"], {"swag-bundle": "swag.bundle.list"})
        self.assertEqual(json.loads(self.host["host.json"])["admin"], {"modules": {"swag-bundle": "swag.bundle.list"}})
        files = {"src/Resources/app/administration/src/a.js":
                 b"Module.register('one', {navigation: [{path: 'one.index', parent: 'sw-order'}]});\n"
                 b"Shopware.Module.register(\"two-b\", {routes: {list: {path: 'list'}}});"}
        self.assertEqual(hostgen.admin_modules(files, "src/Resources"), {"one": "one.index", "two-b": "two.b.list"})
        # a module of the settings has no menu entry; without a route the frame would open the dashboard
        files = {"src/Resources/app/administration/src/a.js":
                 b"Module.register('my-archive', {routes: {list: {path: 'list'}, detail: {path: 'detail/:id'}},\n"
                 b"settingsItem: [{group: 'plugins', to: 'my.archive.detail', icon: 'x'}]});\n"
                 b"Module.register('bare', {title: 'x'});"}
        self.assertEqual(hostgen.admin_modules(files, "src/Resources"), {"my-archive": "my.archive.detail", "bare": None})

    def test_the_administration_itself_is_a_dependency_of_the_host(self):
        need = json.loads(self.host["composer.json"])["require"]
        self.assertEqual(need["shopware/administration"], need["shopware/core"])
        for path in ("runtime/src/Http/Admin.php", "runtime/src/Http/admin.html", "runtime/src/Remote/Replica.php"):
            self.assertIn(path, self.host)
        page = self.host["runtime/src/Http/admin.html"].decode("utf-8")
        for mark in ("{{ start }}", "{{ entry }}", "{{ title }}", "sw-app-loaded", "window.startApplication", "bearerAuth"):
            self.assertIn(mark, page)

    def test_what_an_administration_reads_at_start_is_granted(self):
        granted = set((el.tag, el.text) for el in ET.fromstring(self.app["manifest.xml"]).find("permissions"))
        for grant in hostgen.ADMIN_GRANTS:
            entity, _, op = grant.rpartition(":")
            self.assertIn((op, entity), granted)

    def test_javascript_that_is_source_only_is_said(self):
        codes = [d["code"] for d in self.info["diagnostics"]]
        self.assertIn("ZX_HOST_ADMIN_NOT_BUILT", codes)
        self.assertIn("ZX_HOST_STOREFRONT_NOT_BUILT", codes)
        self.assertEqual(self.info["assets"]["admin"], {"source": True, "built": False, "folder": "swagexampleplugin"})
        built = dict(self.source)
        built["src/Resources/public/administration/.vite/entrypoints.json"] = b"{}"
        built["src/Resources/app/storefront/dist/storefront/js/swag-example-plugin/swag-example-plugin.js"] = b""
        found = hostgen.assets(built, "src/Resources", "SwagExamplePlugin")
        self.assertTrue(found["admin"]["built"] and found["storefront"]["built"])

    def test_tables_the_sql_names_are_granted_for_reading(self):
        files = {
            "src/Service/Stats.php": b"<?php $q->select('x')->from('swag_own', 'o')->leftJoin('o', 'product', 'p', 'o.x = p.id')\n"
                                     b"->innerJoin('p', 'product_translation', 't', '1');\n"
                                     b"$c->fetchAllAssociative('SELECT * FROM `order` o JOIN order_line_item l ON 1');",
            "src/Migration/Migration1.php": b"<?php $c->executeStatement('INSERT INTO mail_template SELECT * FROM customer');",
            "src/Other.php": b"<?php // read this from the docs, then join the team",
        }
        self.assertEqual(hostgen.sql_reads(files), ["order:read", "order_line_item:read", "product:read", "product_translation:read"])

    def test_entities_the_administration_reads_are_granted(self):
        files = {"src/Resources/app/administration/src/page/index.js":
                 b"this.repositoryFactory.create('sales_channel'); this.repositoryFactory.create(\"swag_own\"); Criteria.create('x');"}
        self.assertEqual(hostgen.admin_reads(files, "src/Resources"), ["sales_channel:read"])

    def test_a_second_run_leaves_nothing_of_the_first(self):
        """A file an earlier run generated and this one does not would still be installed with the app."""
        with tempfile.TemporaryDirectory() as out:
            run = [sys.executable, "-m", "zx", "host", PLUGIN, "-o", out, "--url", "https://host.example"]
            self.assertEqual(subprocess.run(run, cwd=ROOT, capture_output=True, text=True).returncode, 0)
            app, hosted = os.path.join(out, "SwagExamplePlugin.host-app"), os.path.join(out, "SwagExamplePlugin.host")
            stale = [os.path.join(app, "Resources", "scripts", "storefront-old", "old.twig"),
                     os.path.join(hosted, "runtime", "src", "Gone.php")]
            kept = [os.path.join(hosted, "var", "shops.json"), os.path.join(hosted, "vendor", "autoload.php")]
            for path in stale + kept:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write("x")
            r = subprocess.run(run, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("removed       2 file(s)", r.stdout)
            self.assertEqual([os.path.exists(p) for p in stale], [False, False])
            self.assertFalse(os.path.exists(os.path.dirname(stale[0])))
            self.assertEqual([os.path.exists(p) for p in kept], [True, True])     # the host's own state is not ours

    def test_the_cli_takes_the_browser_address(self):
        with tempfile.TemporaryDirectory() as out:
            r = subprocess.run([sys.executable, "-m", "zx", "host", PLUGIN, "-o", out, "--url", "https://host.example",
                                "--admin-url", "http://localhost:8020"], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("ZX_HOST_ADMIN_NOT_BUILT", r.stdout)
            with open(os.path.join(out, "SwagExamplePlugin.host-app", "manifest.xml"), encoding="utf-8") as fh:
                self.assertIn('source="http://localhost:8020/admin/swag-bundle"', fh.read())


class HostMailsFilesAndSql(unittest.TestCase):
    """A plugin that takes part in the shop's mails, keeps HTML and links its entity to itself."""

    MAILS = (b"<?php namespace Swag\\ExamplePlugin\\Subscriber;\n"
             b"use Shopware\\Core\\Content\\Mail\\Service\\AbstractMailSender;\n"
             b"use Shopware\\Core\\Content\\MailTemplate\\Service\\Event\\MailBeforeSentEvent;\n"
             b"class Archive extends AbstractMailSender {}\n")

    @classmethod
    def setUpClass(cls):
        name, files, root = load(PLUGIN)
        cls.plain = hostgen.build(decompile(dict(files), name, root), "https://host.example")
        files = dict(files)
        files["src/Subscriber/Archive.php"] = cls.MAILS
        d = "src/Core/Content/Bundle/BundleDefinition.php"
        text = files[d].decode("utf-8")
        text = text.replace("            new BoolField('active', 'active'),\n",
                            "            new BoolField('active', 'active'),\n"
                            "            (new LongTextField('story', 'story'))->addFlags(new AllowHtml()),\n"
                            "            new LongTextField('note', 'note'),\n"
                            "            new FkField('source_id', 'sourceId', self::class),\n"
                            "            new ManyToOneAssociationField('source', 'source_id', self::class, 'id', false),\n"
                            "            new OneToManyAssociationField('copies', self::class, 'source_id'),\n")
        text = text.replace("use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\BoolField;\n",
                            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\BoolField;\n"
                            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\LongTextField;\n"
                            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\OneToManyAssociationField;\n"
                            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\Flag\\AllowHtml;\n")
        assert "sourceId" in text and "AllowHtml()" in text
        files[d] = text.encode("utf-8")
        files["src/Resources/app/administration/src/page/detail.js"] = (
            b"const c = new Criteria(); c.addAssociation('product.manufacturer'); c.addAssociation('product.cover.media');")
        cls.app, cls.host, cls.plan, cls.info = hostgen.build(decompile(files, name, root), "https://host.example")

    def manifest(self, app=None):
        return ET.fromstring((app or self.app)["manifest.xml"])

    def test_code_around_a_mail_gets_the_webhook_and_the_log(self):
        self.assertEqual(hostgen.mail_part({"src/A.php": self.MAILS}), {"replay": True, "sends": True})
        self.assertEqual(hostgen.mail_part({"src/A.php": b"<?php class A { function x(MailSentEvent $e) {} }"}),
                         {"replay": True, "sends": False})
        self.assertEqual(hostgen.mail_part({"src/A.php": b"<?php // mails are nice", "src/a.js": self.MAILS,
                                            "src/Migration/M.php": self.MAILS}), {"replay": False, "sends": False})
        root = self.manifest()
        hooks = dict((w.get("event"), w.get("url")) for w in root.find("webhooks"))
        self.assertEqual(hooks["mail.sent"], "https://host.example/webhook/zx-mail-sent")
        granted = set((el.tag, el.text) for el in root.find("permissions"))
        for grant in hostgen.MAIL_GRANTS:
            entity, _, op = grant.rpartition(":")
            self.assertIn((op, entity), granted)
        self.assertIn(("permission", "api_send_email"), granted)
        self.assertTrue(self.info["mails"]["replay"])
        # a plugin that does neither asks for none of it
        plain = self.manifest(self.plain[0])
        self.assertNotIn("mail.sent", [w.get("event") for w in plain.find("webhooks")])
        granted = set((el.tag, el.text) for el in plain.find("permissions"))
        self.assertNotIn(("read", "log_entry"), granted)
        self.assertNotIn(("permission", "api_send_email"), granted)

    def test_the_runtime_for_mails_files_and_sql_comes_along(self):
        for path in ("runtime/src/Mails.php", "runtime/src/Remote/Mailer.php", "runtime/src/Remote/Files.php",
                     "runtime/src/Remote/ReplicaStatement.php"):
            self.assertIn(path, self.host)
        replica = self.host["runtime/src/Remote/Replica.php"].decode("utf-8")
        for mark in ("function carry(", "function settle(", "function beginTransaction(", "zx_before",
                     "function unbind(", "READ-COMMITTED", "lock_wait_timeout"):
            self.assertIn(mark, replica)
        # a migration never meets the shop's rows of the plugin's own table: that check comes before any other
        before = replica[replica.index("private function before("):]
        self.assertLess(before.index("$this->replay !== null && SchemaLink::get()->own($table)"), before.index("$this->replay->take("))
        self.assertLess(before.index("$this->replay !== null && SchemaLink::get()->own($table)"), before.index("$own = $table;"))
        self.assertIn("'sql' => self::sql(", self.host["runtime/src/Cli.php"].decode("utf-8"))
        readme = self.host["README.md"].decode("utf-8")
        for word in ("zx mails", "ZX_FILES", "zx sql"):
            self.assertIn(word, readme)

    def test_html_is_kept_where_the_plugin_allows_it(self):
        entities = self.app["Resources/entities.xml"].decode("utf-8")
        self.assertIn('<text name="story" store-api-aware="false" allow-html="true" />', entities)
        self.assertIn('<text name="note" store-api-aware="false" />', entities)

    def test_a_link_to_the_own_entity_keeps_its_key_as_a_value(self):
        entities = self.app["Resources/entities.xml"].decode("utf-8")
        # an association of a custom entity to itself takes the shop down; the id it stores is still kept
        self.assertIn('<string name="source_id" store-api-aware="false" />', entities)
        self.assertNotIn('name="source"', entities)
        self.assertNotIn('name="copies"', entities)

    def test_what_the_administration_joins_is_granted(self):
        granted = set((el.tag, el.text) for el in self.manifest().find("permissions"))
        for entity in ("product_manufacturer", "product_media", "media"):
            self.assertIn(("read", entity), granted)
        self.assertNotIn(("read", "product_manufacturer"), set((el.tag, el.text) for el in self.manifest(self.plain[0]).find("permissions")))

    def test_a_plugin_without_storefront_routes_gets_no_bridge(self):
        self.assertEqual(hostgen.bridge_files("X", [], "ce_zxt_x"), {})
        some = hostgen.bridge_files("SomeApp", [{"hook": "a-b", "name": "a.b", "methods": ["GET"], "path": "/a", "class": "A", "method": "b"}], "ce_zxt_some_app")
        self.assertIn("Resources/scripts/storefront-zx-finish-some-app/zx-finish-some-app.twig", some)


class HostRuntime(unittest.TestCase):
    """The PHP of the runtime cannot run here. What can be held to: its files are where the autoloader looks."""

    KIT = os.path.join(ROOT, "zx", "hostkit")

    def files(self):
        for base, _, names in os.walk(os.path.join(self.KIT, "src")):
            for name in names:
                if name.endswith(".php"):
                    yield os.path.join(base, name)

    def test_namespace_and_class_match_the_path(self):
        count = 0
        for path in self.files():
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            rel = os.path.relpath(path, os.path.join(self.KIT, "src"))[:-4].split(os.sep)
            self.assertTrue(text.startswith("<?php declare(strict_types=1);"), path)
            self.assertIn("namespace %s;" % "\\".join(["Zx", "Host"] + rel[:-1]), text, path)
            self.assertRegex(text, r"\n(final |abstract )?(class|interface|trait|enum) %s\b" % rel[-1], path)
            count += 1
        self.assertGreater(count, 25)

    def test_every_class_it_uses_from_itself_exists(self):
        have = set(os.path.relpath(p, os.path.join(self.KIT, "src"))[:-4].replace(os.sep, "\\") for p in self.files())
        for path in self.files():
            with open(path, encoding="utf-8") as fh:
                for used in re.findall(r"^use Zx\\Host\\([\w\\]+);", fh.read(), re.M):
                    self.assertIn(used, have, "%s uses Zx\\Host\\%s" % (path, used))

    @unittest.skipUnless(shutil.which("php"), "no PHP on this machine")
    def test_php_accepts_the_syntax(self):
        for path in self.files():
            r = subprocess.run(["php", "-l", path], capture_output=True)
            self.assertEqual(r.returncode, 0, r.stdout)


class ShopwareForHosts(unittest.TestCase):
    """What a service outside the shop has to know about the shop, per version."""

    def test_route_paths_and_associations(self):
        for name in sw.available():
            sw.use(name)
            try:
                symbols = sw.symbols()
                self.assertEqual(symbols["routePaths"]["frontend.checkout.cart.page"], "/checkout/cart")
                self.assertEqual(symbols["routePaths"]["frontend.script_endpoint"], "/storefront/script/{hook}")
                self.assertEqual(symbols["associations"]["product"]["cover"], "product_media")
                self.assertEqual(symbols["associations"]["product_media"]["media"], "media")
                self.assertEqual(symbols["associations"]["order"]["lineItems"], "order_line_item")
            finally:
                sw.use(None)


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



@unittest.skipUnless(logic.analyzer_ready(), "the PHP analyzer is not installed (zx/analyzer: composer install)")
class LogicGraph(unittest.TestCase):
    """L2: what each entry point reads, writes and calls, from the PHP syntax tree."""

    @classmethod
    def setUpClass(cls):
        g, files = graph(CARTRULE)
        cls.cart = logic.build(g, files)
        g, files = graph(PLUGIN)
        cls.example = logic.build(g, files)

    def handler(self, logic_doc, kind):
        return [h for h in logic_doc["handlers"] if h["kind"] == kind]

    def test_cart_processor_reads_and_writes(self):
        [process] = self.handler(self.cart, "cart.process")
        reads = set((f["what"], f.get("key") or f.get("entity")) for f in process["reads"])
        self.assertIn(("config", "ZxCartRule.config.threshold"), reads)
        self.assertIn(("config", "ZxCartRule.config.percent"), reads)
        self.assertIn(("config", "ZxCartRule.config.excludeTopseller"), reads, "the collector's read belongs to the processor")
        product = [f for f in process["reads"] if f["what"] == "entity"]
        self.assertEqual(product[0]["entity"], "product", "entity from services.xml, not from the parameter name")
        self.assertIn("markAsTopseller", product[0]["fields"])
        self.assertTrue(any(f["what"] == "cart" for f in process["writes"]), process["writes"])

    def test_cart_hook_is_registered_for_the_bus(self):
        [hook] = self.cart["hooks"]
        self.assertEqual((hook["hook"], hook["priority"], hook["collect"]), ("cart.process", 4500, True))
        self.assertEqual(hook["failure"], "closed", "a handler that changes money fails closed")
        self.assertTrue(hook["money"])
        self.assertEqual(hook["reads"], {"config": ["ZxCartRule.config"], "entities": ["product"]})
        self.assertIn("cart:add", hook["writes"])
        self.assertEqual(self.cart["unserved"], [])

    def test_entry_points_of_the_example_plugin(self):
        kinds = sorted(h["kind"] for h in self.example["handlers"])
        self.assertGreaterEqual(len(kinds), 10, kinds)
        sync = [h for h in self.example["handlers"] if h.get("timing") == "sync"]
        self.assertTrue(sync, "an in-request event or a decorator is synchronous")
        self.assertEqual([u for u in self.example["unserved"] if not u.get("servedBy")], [], "every synchronous kind has a bus hook")
        served = [u for u in self.example["unserved"] if u.get("servedBy")]
        self.assertTrue(all(u["hook"].startswith("route") for u in served), served)
        [decorator] = [h for h in self.example["hooks"] if h["hook"] == "service.decorate"]
        self.assertEqual(decorator["decorates"], "Shopware\\Core\\Content\\Product\\SalesChannel\\Price\\ProductPriceCalculator")
        self.assertIn("calculate", decorator["methods"])

    def test_every_synchronous_kind_becomes_a_bus_hook(self):
        g, files = graph(os.path.join(ROOT, "tests", "fixtures", "ZxShowcase"))
        doc = logic.build(g, files)
        hooks = sorted((h["hook"], h.get("event") or h.get("decorates"), h["priority"], h["failure"], h["money"]) for h in doc["hooks"])
        self.assertEqual(hooks, [
            ("event.sync", "Shopware\\Core\\Content\\Product\\Events\\ProductListingCriteriaEvent", -10, "open", False),
            ("event.sync", "Shopware\\Storefront\\Page\\Product\\ProductPageLoadedEvent", 0, "open", False),
            ("event.sync", "sales_channel.product.loaded", 0, "open", False),
            ("service.decorate", "Shopware\\Core\\Content\\Product\\SalesChannel\\Price\\ProductPriceCalculator", 0, "closed", True),
        ])
        page = [h for h in doc["hooks"] if h.get("event", "").endswith("ProductPageLoadedEvent")][0]
        self.assertIn("product_manufacturer", page["reads"]["entities"])
        self.assertEqual(doc["unserved"], [])
        [decorator] = [h for h in doc["hooks"] if h["hook"] == "service.decorate"]
        self.assertEqual(decorator["innerFirst"], ["calculate"])

    def test_extension_points_called_by_tag_become_bus_hooks(self):
        g, files = graph(os.path.join(ROOT, "tests", "fixtures", "ZxExtensions"))
        doc = logic.build(g, files)
        self.assertEqual(doc["unserved"], [])
        by = {}
        for h in doc["hooks"]:
            by.setdefault(h["hook"], []).append(h)
        [rule] = by["rule.match"]
        self.assertEqual((rule["name"], rule["properties"]), ("zxCartWeight", {"weight": "float", "operator": "string"}))
        [twig] = by["twig.call"]
        self.assertEqual([(f["name"], f["method"], f["options"]) for f in twig["filters"]], [("zx_label", "label", {"is_safe": ["html"]})])
        self.assertEqual([(f["name"], f["method"]) for f in twig["functions"]], [("zx_badge", "badge")])
        self.assertEqual([(f["name"], f["method"]) for f in twig["tests"]], [("zx_heavy", "heavy")])
        tagged = {h["class"].rsplit("\\", 1)[-1]: h for h in by["service.tagged"]}
        self.assertEqual(sorted(tagged), ["FlatTaxProvider", "NoteAction", "NoteCmsResolver", "NotePaymentHandler", "NoteRouteScope"],
                         "a rule and a Twig extension have hooks of their own")
        scope = tagged["NoteRouteScope"]
        self.assertEqual((scope["type"], scope["constants"], scope["defaults"]),
                         ("Shopware\\Core\\Framework\\Routing\\AbstractRouteScope", {"getId": "zx_note"}, {"allowedPaths": ["zx-scope"]}),
                         "a route scope's id stays in the shop, its paths are the stand-in's default; isAllowed asks the host")
        self.assertIn("isAllowed", scope["methods"])
        self.assertEqual(tagged["NoteCmsResolver"]["constants"], {"getType": "zx-note"})
        self.assertEqual(sorted(tagged["NotePaymentHandler"]["methods"]), ["pay", "supports"])
        self.assertEqual(rule["interfaces"], [{"name": "Zx\\Extensions\\Rule\\WeightCondition", "extends": [],
                                               "methods": {"describe": {"params": {"unit": "string"}, "returns": "string", "static": False}}}],
                         "the stand-in is instanceof the plugin's own interface; its methods ask the host")
        self.assertEqual(tagged["FlatTaxProvider"]["type"], "Shopware\\Core\\Checkout\\Cart\\TaxProvider\\AbstractTaxProvider")
        action = tagged["NoteAction"]
        self.assertEqual(action["tags"], [{"name": "flow.action", "attrs": {"priority": 600, "key": "action.zx.note"}}])
        self.assertEqual(action["constants"], {"getName": "action.zx.note", "requirements": ["Shopware\\Core\\Framework\\Event\\OrderAware"]},
                         "literal answers stay in the shop")
        self.assertIn("handleFlow", action["methods"])
        routes = {h["route"]: h for h in by["route.call"]}
        api = routes["api.action.zx_note"]
        self.assertEqual((api["path"], api["methods"], api["scope"], api["action"]), ("/api/_action/zx-note/{orderId}", ["GET"], ["api"], "note"))
        self.assertEqual(api["defaults"], {"_acl": ["order:read"]}, "the shop checks the route's ACL as declared")
        self.assertEqual(api["requirements"], {"orderId": "[0-9a-f]{32}"})
        self.assertEqual(hostgen.route_acl(g), ["order:read"], "the app calls the route as itself: its role holds what the route requires")
        self.assertEqual((routes["zx_note.hello"]["scope"], routes["zx_note.hello"]["path"]), (["zx_note"], "/zx-scope/hello"),
                         "a route of the plugin's own scope")
        widget = routes["frontend.zx_note.widget"]
        self.assertEqual((widget["scope"], widget["defaults"]), (["storefront"], {"XmlHttpRequest": True, "_httpCache": False}))

    def test_rows_a_migration_writes_into_shopware_are_granted(self):
        _, files = graph(os.path.join(ROOT, "tests", "fixtures", "ZxExtensions"))
        grants = hostgen.migration_writes(files)
        for op in ("read", "create", "update"):
            self.assertIn("document_type:" + op, grants)
            self.assertIn("document_type_translation:" + op, grants)
        self.assertFalse([g for g in grants if g.startswith("zx_note")], "the plugin's own table stays in the host")
        self.assertIn("payment_method:create", grants)
        self.assertIn("product:read", grants, "a table the migration alters is read into the host's copy")
        self.assertNotIn("product:update", grants, "the column itself is added by the bus, not through the Admin API")

    def test_the_app_learns_of_its_activation_and_update(self):
        manifest = hostgen.patch_manifest(b'<manifest><meta><name>X</name><version>1.0.0</version></meta></manifest>', "http://h", "x", stamp=1)
        hooks = {(w.get("event"), w.get("url")) for w in ET.fromstring(manifest).findall("webhooks/webhook")}
        self.assertEqual(hooks, {("app.activated", "http://h/webhook/zx-app-activated"), ("app.updated", "http://h/webhook/zx-app-updated")},
                         "the host runs the plugin's migrations then")

    def test_each_build_is_a_higher_app_version(self):
        manifest = b'<manifest><meta><name>X</name><version>1.2.3</version></meta></manifest>'
        first = hostgen.patch_manifest(manifest, "http://h", "x", stamp=hostgen.build_stamp(1767225600 + 60 * 10))
        later = hostgen.patch_manifest(manifest, "http://h", "x", stamp=hostgen.build_stamp(1767225600 + 60 * 11))
        version = lambda xml: re.search(rb"<version>([^<]+)</version>", xml).group(1).decode()
        self.assertEqual((version(first), version(later)), ("1.2.3.10", "1.2.3.11"))
        key = lambda v: [int(p) for p in v.split(".")]
        self.assertLess(key("1.2.3"), key(version(first)))
        self.assertLess(key(version(later)), key("1.2.4"))

    def test_a_decorator_runs_inner_first_only_with_its_own_arguments(self):
        def analysis(first, params=("products", "context")):
            return {"classes": {"D": {"extends": "Shopware\\X", "properties": {"inner": "Shopware\\X"},
                                      "methods": {"calculate": {"params": {p: None for p in params}, "first": first}}}}}
        same = {"holder": "inner", "method": "calculate", "args": ["products", "context"], "returns": False}
        self.assertTrue(logic._inner_first("D", "calculate", "Shopware\\X", analysis(same)))
        self.assertTrue(logic._inner_first("D", "calculate", "Shopware\\X", analysis(dict(same, holder="@getDecorated"))))
        self.assertFalse(logic._inner_first("D", "calculate", "Shopware\\X", analysis(dict(same, args=["other", "context"]))))
        self.assertFalse(logic._inner_first("D", "calculate", "Shopware\\X", analysis(dict(same, method="reset"))))
        self.assertFalse(logic._inner_first("D", "calculate", "Shopware\\X", analysis(dict(same, holder="cache"))))
        self.assertFalse(logic._inner_first("D", "calculate", "Shopware\\X", analysis(None)))

    def test_trace_agrees_with_the_static_facts(self):
        with open(os.path.join(ROOT, "tests", "scenarios", "ZxCartRule.trace.jsonl")) as fh:
            records = [json.loads(line) for line in fh if line.strip()]
        merged = logic.merge_trace(copy.deepcopy(self.cart), records)
        [process] = self.handler(merged, "cart.process")
        self.assertEqual(process["evidence"]["unseenStatically"], [])
        self.assertEqual(process["evidence"]["notExercised"], [])

    def test_a_runtime_fact_the_code_does_not_show_is_reported(self):
        records = [{"frame": "Zx\\CartRule\\Cart\\ThresholdDiscountProcessor::process", "kind": "cart.process",
                    "reads": [{"what": "config", "key": "ZxCartRule.config.hidden"}], "writes": [], "ms": 1}]
        merged = logic.merge_trace(copy.deepcopy(self.cart), records)
        self.assertIn("UNSEEN_STATICALLY", [f["code"] for f in merged["findings"]])


class Universality(unittest.TestCase):
    """What lets ZX take a large plugin as it is: where each entry point runs, which services of the
    shop it asks for, and what of a repository is the plugin."""

    @staticmethod
    def kernel(guards):
        return {"classes": {"P\\L": {"methods": {"on": {"guards": guards}}}}}

    def test_a_kernel_listener_on_the_plugins_own_route_runs_in_the_host(self):
        where, _, _ = logic._kernel_placement({"class": "P\\L", "method": "on"},
                                              self.kernel([{"kind": "main"}, {"kind": "route", "value": "api.clone"}]),
                                              {"api.clone"}, ["/api/_action/clone"])
        self.assertEqual(where, "host")

    def test_a_kernel_listener_on_the_plugins_paths_runs_in_the_host(self):
        where, _, _ = logic._kernel_placement({"class": "P\\L", "method": "on"},
                                              self.kernel([{"kind": "pathPrefix", "value": "/api/_action/co"}]),
                                              set(), ["/api/_action/co/units"])
        self.assertEqual(where, "host")

    def test_a_kernel_listener_on_a_shop_route_is_a_bus_hook(self):
        where, why, guards = logic._kernel_placement({"class": "P\\L", "method": "on"},
                                                     self.kernel([{"kind": "route", "value": "frontend.checkout.confirm.page"}]),
                                                     {"api.clone"}, ["/api/_action/clone"])
        self.assertEqual(where, "bus")
        self.assertIn("frontend.checkout.confirm.page", why)

    def test_a_generic_prefix_does_not_make_a_listener_the_plugins(self):
        where, _, _ = logic._kernel_placement({"class": "P\\L", "method": "on"},
                                              self.kernel([{"kind": "pathPrefix", "value": "/api/"}]),
                                              set(), ["/api/_action/co"])
        self.assertEqual(where, "bus")

    def test_a_kernel_listener_without_a_guard_stays_in_the_host(self):
        where, _, _ = logic._kernel_placement({"class": "P\\L", "method": "on"}, self.kernel([]), set(), [])
        self.assertEqual(where, "host")

    def test_event_constants_are_named(self):
        self.assertEqual(logic._event_name("const:Symfony\\Component\\HttpKernel\\KernelEvents::REQUEST"), "kernel.request")
        self.assertEqual(logic._event_name("const:Unknown::X"), "const:Unknown::X")
        self.assertEqual(logic._event_name("checkout.order.placed"), "checkout.order.placed")

    def test_the_shop_services_a_plugin_is_built_with(self):
        analysis = {"classes": {"Acme\\Mine": {}}}
        services = {"a": {"args": ["@Shopware\\Core\\Checkout\\Cart\\CartCalculator", "@product.repository",
                                   "@Shopware\\Core\\System\\SystemConfig\\SystemConfigService", "@Acme\\Mine",
                                   "@Doctrine\\DBAL\\Connection", None, "%param%"]},
                    "b": {"args": ["@Shopware\\Core\\Content\\Mail\\Service\\AbstractMailService",
                                   "@Shopware\\Core\\Checkout\\Cart\\CartCalculator"]}}
        self.assertEqual(logic._shop_services(services, analysis),
                         ["Shopware\\Core\\Checkout\\Cart\\CartCalculator", "Shopware\\Core\\Content\\Mail\\Service\\AbstractMailService"])

    def test_a_plugin_in_a_repository_is_read_as_the_plugin(self):
        from zx.source import package_roots
        with tempfile.TemporaryDirectory() as tmp:
            def put(rel, data=b"x"):
                full = os.path.join(tmp, rel)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as fh:
                    fh.write(data)
            put("composer.json", json.dumps({"type": "shopware-platform-plugin", "autoload": {"psr-4": {"A\\": "src/"}}}).encode())
            put("src/A.php", b"<?php")
            put("legacy/import.php", b"<?php")
            put("README.md")
            put("node_modules/x/index.js")
            put("private/notes.txt")
            put(".gitignore", b"/private/\n")
            put("package-lock.json", b"x" * 300000)
            for i in range(501):
                put("docs/page%d.md" % i)
            notes = []
            roots = package_roots(tmp, notes)
            self.assertEqual(sorted(roots), [".gitignore", "README.md", "composer.json", "legacy", "src"])
            self.assertEqual(sorted(n.split(":")[0] for n in notes),
                             ["docs/", "node_modules/", "package-lock.json", "private/"])

    def test_a_folder_that_is_no_plugin_is_read_whole(self):
        from zx.source import package_roots
        self.assertIsNone(package_roots(os.path.join(os.path.dirname(__file__), "fixtures", "SwagExampleApp")))


class MorePlugins(unittest.TestCase):
    """What other plugins than the ones ZX grew up with needed (the Frosh plugins: HtmlMinify,
    ProductCompare, ShareBasket, AltchaCaptcha, ...)."""

    SUBSCRIBER = b"""<?php
namespace Acme\\X;
use Shopware\\Core\\Content\\Product\\ProductDefinition;
use Symfony\\Component\\EventDispatcher\\EventSubscriberInterface;
class S implements EventSubscriberInterface {
    public const PREFIX = 'acme' . '.thing';
    public static function getSubscribedEvents(): array {
        return [ProductDefinition::ENTITY_NAME . '.written' => 'onWritten', self::PREFIX . '.done' => 'onDone'];
    }
    public function onWritten($e): void {}
    public function onDone($e): void {}
}
"""

    @staticmethod
    def plugin(extra):
        files = {
            "composer.json": json.dumps({"name": "acme/x", "type": "shopware-platform-plugin", "version": "1.0.0",
                                         "autoload": {"psr-4": {"Acme\\X\\": "src/"}},
                                         "extra": {"shopware-plugin-class": "Acme\\X\\AcmeX", "label": {"en-GB": "X"}}}).encode(),
            "src/AcmeX.php": b"<?php\nnamespace Acme\\X;\nuse Shopware\\Core\\Framework\\Plugin;\nclass AcmeX extends Plugin {}\n",
        }
        files.update(extra)
        return files

    def test_event_names_put_together_from_constants(self):
        files = self.plugin({
            "src/Resources/config/services.xml": b'<?xml version="1.0"?>\n<container xmlns="http://symfony.com/schema/dic/services"><services>'
                                                 b'<service id="Acme\\X\\S"><tag name="kernel.event_subscriber"/></service></services></container>',
            "src/S.php": self.SUBSCRIBER})
        events = [n.config["events"] for n in decompile(files, "x").nodes.values() if n.config.get("events")][0]
        self.assertEqual([(e["event"], e["method"]) for e in events], [("product.written", "onWritten"), ("acme.thing.done", "onDone")])

    def test_services_of_a_prototype_are_tagged_by_their_type(self):
        files = {"src/Resources/config/services.xml": b'<container><services><defaults autowire="true" autoconfigure="true"/>'
                                                      b'<prototype namespace="Acme\\X\\" resource="../../"/></services></container>'}
        analysis = {"classes": {
            "Acme\\X\\Sub": {"kind": "class", "implements": ["Symfony\\Component\\EventDispatcher\\EventSubscriberInterface"]},
            "Acme\\X\\Tagged": {"kind": "class", "attributes": [{"name": "Symfony\\Component\\DependencyInjection\\Attribute\\AutoconfigureTag",
                                                                  "args": {"name": "acme.thing"}}]},
            "Acme\\X\\Base": {"kind": "class", "abstract": True, "implements": ["Symfony\\Component\\EventDispatcher\\EventSubscriberInterface"]},
            "Acme\\X\\Plain": {"kind": "class"},
            "Other\\Sub": {"kind": "class", "implements": ["Symfony\\Component\\EventDispatcher\\EventSubscriberInterface"]},
        }}
        services = logic._autoconfigured({}, analysis, files)
        self.assertEqual({k: [t["name"] for t in v["tags"]] for k, v in services.items()},
                         {"Acme\\X\\Sub": ["kernel.event_subscriber"], "Acme\\X\\Tagged": ["acme.thing"]})
        self.assertEqual(logic._autoconfigured({}, analysis, {"src/Resources/config/services.xml": b"<container/>"}), {})

    def test_a_listener_on_the_shops_html_responses_is_a_bus_hook(self):
        kernel = {"classes": {"P\\L": {"methods": {"on": {"guards": [{"kind": "contentType", "value": "text/html"}]}}}}}
        where, _, _ = logic._kernel_placement({"class": "P\\L", "method": "on", "event": "kernel.response"}, kernel, set(), [])
        self.assertEqual(where, "bus")

    def test_the_shopware_versions_a_plugin_admits(self):
        from zx.validate import allows
        self.assertTrue(allows("~6.7.0.0", "6.7.0.5"))
        self.assertFalse(allows("~6.7.0.0", "6.7.16.0"))
        self.assertTrue(allows("^6.7", "6.7.16.0"))
        self.assertTrue(allows("~6.6.0 || ~6.7.0", "6.7.3.0"))
        self.assertFalse(allows(">=6.5 <6.7", "6.7.1.0"))

    def test_a_config_component_apps_may_not_use_becomes_an_input_field(self):
        from zx.cloud import app_config
        out, changes = app_config(b'<config><card><component name="sw-switch-field"><name>on</name><label>On</label>'
                                  b'<defaultValue>true</defaultValue><bordered>true</bordered></component>'
                                  b'<component name="sw-entity-single-select"><name>p</name><entity>product</entity></component></card></config>',
                                  sw.symbols()["configComponents"], sw.symbols()["entities"])
        out = out.decode()
        self.assertEqual(changes, {"on": ("sw-switch-field", '<input-field type="bool">')})
        self.assertIn('<input-field type="bool"><name>on</name><label>On</label><defaultValue>true</defaultValue></input-field>', out)
        self.assertIn('<component name="sw-entity-single-select">', out)

    def test_what_shopwares_services_read_is_granted(self):
        files = {"src/Page.php": b"<?php\nnamespace Acme\\X;\nuse Shopware\\Core\\Content\\Product\\SalesChannel\\Review\\ProductReviewLoader;\n"
                                 b"use Shopware\\Core\\System\\SystemConfig\\SystemConfigService;\n"
                                 b"class Page { public function __construct(private ProductReviewLoader $reviews, SystemConfigService $config) {} }\n"}
        self.assertEqual(hostgen.service_reads(files), ["language:read", "locale:read", "product:read", "product_review:read"])


class PaymentAndCmsPlugins(unittest.TestCase):
    """What the payment, CMS, tax and surcharge plugins of the second round needed (Mollie, PayPal,
    Adyen, OpenBlogware, an order surcharge plugin, a tax provider)."""

    plugin = staticmethod(MorePlugins.plugin)

    def events(self, php, xml=b'<service id="Acme\\X\\S"><tag name="kernel.event_subscriber"/></service>', extra=None):
        files = self.plugin({"src/Resources/config/services.xml": b'<?xml version="1.0"?>\n<container xmlns="http://symfony.com/schema/dic/services"><services>'
                                                                  + xml + b'</services></container>', "src/S.php": php, **(extra or {})})
        found = [n.config["events"] for n in decompile(files, "x").nodes.values() if n.config.get("events")]
        return [e["event"] for e in found[0]] if found else []

    def test_event_names_of_extension_points_static_methods_and_class_constants(self):
        php = b"""<?php
namespace Acme\\X;
use Shopware\\Core\\Framework\\Extensions\\ExtensionDispatcher;
use Shopware\\Core\\Content\\Cms\\Extension\\CmsSlotsDataResolveExtension;
use Symfony\\Component\\EventDispatcher\\EventSubscriberInterface;
class S implements EventSubscriberInterface {
    public const OWN = Filter::class;
    public static function getSubscribedEvents(): array {
        return [ExtensionDispatcher::post(CmsSlotsDataResolveExtension::NAME) => 'a', self::OWN => 'b',
                'subscription.' . Filter::class => 'c', Action::getName() => 'd'];
    }
}
"""
        action = b"<?php\nnamespace Acme\\X;\nclass Action { public static function getName(): string { return 'action.acme.ship'; } }\n"
        self.assertEqual(self.events(php, extra={"src/Action.php": action}),
                         ["cms-slots-data.resolve.post", "Acme\\X\\Filter", "subscription.Acme\\X\\Filter", "action.acme.ship"])

    def test_services_of_a_yaml_prototype_and_the_attributes_of_autoconfigure_tag(self):
        files = {"src/Resources/config/services.yaml": b"services:\n    _defaults:\n        autoconfigure: true\n\n"
                                                       b"    Acme\\X\\:\n        resource: '../../'\n"}
        analysis = {"classes": {"Acme\\X\\Refund": {"kind": "class", "attributes": [{
            "name": "Symfony\\Component\\DependencyInjection\\Attribute\\AutoconfigureTag",
            "args": ["flow.action", {"array": ["action.acme.refund", 900], "keys": ["key", "priority"]}]}]}}}
        tag = logic._autoconfigured({}, analysis, files)["Acme\\X\\Refund"]["tags"][0]
        self.assertEqual((tag["name"], tag["priority"], tag["attrs"]), ("flow.action", 900, {"key": "action.acme.refund"}))

    def test_service_files_imported_by_services_xml_and_named_arguments(self):
        head = b'<?xml version="1.0"?>\n<container xmlns="http://symfony.com/schema/dic/services">'
        files = self.plugin({
            "src/Resources/config/services.xml": head + b'<imports><import resource="services/*.xml"/></imports></container>',
            "src/Resources/config/services/repositories.xml": head + b'<services><service id="Acme\\X\\Repo">'
                b'<argument key="$repository" type="service" id="acme_attempt.repository"/></service></services></container>',
            "src/Repo.php": b"<?php\nnamespace Acme\\X;\nuse Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository;\n"
                            b"class Repo { public function __construct(private EntityRepository $repository) {} }\n"})
        services = logic._services(decompile(files, "x"))
        self.assertEqual(services["Acme\\X\\Repo"]["named"], {"repository": "acme_attempt.repository"})
        reader = logic.Reader({"classes": {"Acme\\X\\Repo": {"methods": {"__construct": {"params": {"repository": {}}}}}}}, services, {})
        self.assertEqual(reader.repository_entity("Acme\\X\\Repo", "repository"), "acme_attempt")

    def test_a_config_component_of_the_plugin_that_only_shows_something_is_left_out(self):
        from zx.cloud import app_config
        out, changes = app_config(b'<config><card><title>Info</title><component name="acme-info"><name>info</name></component></card>'
                                  b'<card><title>B</title><component name="acme-picker"><name>pick</name><label>Pick</label></component></card></config>',
                                  sw.symbols()["configComponents"], ())
        out = out.decode()
        self.assertEqual(changes, {"info": ("acme-info", None), "pick": ("acme-picker", '<input-field type="text">')})
        # a button with a setting of its own, twice on the page: no field, and no setting named twice
        twice, gone = app_config(b'<config><card><input-field><name>key</name></input-field>'
                                 b'<component name="acme-test"><name>test</name><apiMode>live</apiMode></component>'
                                 b'<component name="acme-test"><name>test</name><apiMode>sandbox</apiMode></component></card></config>',
                                 sw.symbols()["configComponents"], ())
        self.assertNotIn("test", twice.decode())
        self.assertEqual(gone, {"test": ("acme-test", None)})
        self.assertNotIn("acme-info", out)
        self.assertNotIn("<title>Info</title>", out)
        self.assertIn('<input-field type="text"><name>pick</name><label>Pick</label></input-field>', out)

    def test_the_line_item_types_a_plugin_brings(self):
        analysis = {"classes": {
            "Acme\\X\\FeeItem": {"kind": "class", "extends": "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem", "constants": {"TYPE": "acme-fee"}},
            "Acme\\X\\Processor": {"kind": "class", "constants": {"SURCHARGE_LINE_ITEM_TYPE": "acme-surcharge", "OTHER": "x"}},
            "Acme\\X\\Fake": {"kind": "class", "extends": "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem", "constants": {"TYPE": "product"}},
        }}
        self.assertEqual(logic._own_line_item_types(analysis, logic._constants(analysis)), ["acme-fee", "acme-surcharge"])
def _text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class WideCorpus(unittest.TestCase):
    """What the first run over two hundred real plugins found missing."""

    CONFIG = b"""<?xml version="1.0" encoding="UTF-8"?>
<config>
    <card>
        <title>Basics</title>
        <input-field type="text"><name>apiKey</name></input-field>
        <component name="sw-switch-field">
            <name>enabled</name>
            <bordered>bordered</bordered>
            <defaultValue>true</defaultValue>
        </component>
        <component name="sw-entity-single-select">
            <name>fallbackProduct</name>
            <entity>product</entity>
        </component>
        <component name="my-order-state-select">
            <name>finalState</name>
            <entity>state_machine_state</entity>
        </component>
        <component name="my-transition-select">
            <name>onPaid</name>
            <defaultValue>reopen</defaultValue>
        </component>
        <component name="my-transition-select">
            <name>onVoid</name>
        </component>
    </card>
    <card>
        <title>Check</title>
        <component name="my-api-test-button">
            <name>apiTest</name>
        </component>
    </card>
</config>
"""

    def test_an_apps_settings_page_only_names_what_shopware_draws(self):
        from zx.cloud import app_config
        allowed = sw.symbols()["configComponents"]
        out, changes = app_config(self.CONFIG, allowed, sw.symbols()["entities"])
        text = out.decode("utf-8")
        self.assertEqual(changes, {
            "enabled": ("sw-switch-field", '<input-field type="bool">'),
            "finalState": ("my-order-state-select", '<component name="sw-entity-single-select">'),
            "onPaid": ("my-transition-select", '<input-field type="text">'),
            "onVoid": ("my-transition-select", '<input-field type="text">'),     # as its sibling with a default
            "apiTest": ("my-api-test-button", None),
        })
        self.assertEqual(sorted(set(re.findall(r'<component name="([^"]+)"', text))), ["sw-entity-single-select"])
        self.assertNotIn("bordered", text)
        self.assertNotIn("Check", text)              # the card whose only field went is gone with it
        self.assertIn("<name>fallbackProduct</name>", text)
        ET.fromstring(text)
        # nothing to change: the same bytes; nothing left: no page
        plain = b"<config><card><input-field><name>a</name></input-field></card></config>"
        self.assertEqual(app_config(plain, allowed, ()), (plain, {}))
        only = b'<config><card><component name="my-info"><name>info</name></component></card></config>'
        self.assertEqual(app_config(only, allowed, ()), (None, {"info": ("my-info", None)}))

    def test_a_plugin_with_its_own_config_component_gives_an_installable_app(self):
        name, files, root = load(PLUGIN)
        files = dict(files)
        files["src/Resources/config/config.xml"] = self.CONFIG
        app, plan, _ = project(decompile(files, name, root))
        self.assertEqual([d for d in app.diagnostics if d.get("code") == "CONFIG_COMPONENT"], [])
        cards = [p for p in plan if p["kind"] == "config.card"]
        self.assertEqual(sorted(p["verdict"] for p in cards), ["partial", "partial"])
        self.assertIn("the host answers with the default", " ".join(p["why"] for p in cards))
        self.assertNotIn(b"my-api-test-button", compile_graph(app)["Resources/config/config.xml"])
        # the host reads the defaults from the plugin's own file, which it still has whole
        kit = _text(os.path.join(ROOT, "zx", "hostkit", "src", "Remote", "SystemConfig.php"))
        self.assertIn("function defaults()", kit)
        self.assertIn("ConfigReader", kit)

    def test_constants_are_followed_to_their_value(self):
        from zx.decompile import constant_values, inline_constants
        files = {
            "A.php": "<?php namespace P; abstract class Base { public const ID = 'frontendData'; const LEVEL = 3; }",
            "B.php": "<?php namespace P; use P\\Base as Up; class Child extends Up { const KEY = self::ID; "
                     "const PATH = 'core.captcha.' . self::NAME . '.config'; const NAME = 'altcha'; "
                     "const LOOP = self::LOOP2; const LOOP2 = self::LOOP; const RUN = PHP_VERSION . 'x'; }",
        }
        index = {}
        for path, src in files.items():
            pf = phpscan.scan(src)
            for cls in pf.classes:
                index[cls.fqcn] = (path, cls, pf)
        values = constant_values(index)
        self.assertEqual(values["P\\Child::ID"], "frontendData")            # declared by the parent
        self.assertEqual(values["P\\Child::KEY"], "frontendData")
        self.assertEqual(values["P\\Child::PATH"], "core.captcha.altcha.config")
        self.assertEqual(values["P\\Child::LEVEL"], 3)
        for unknown in ("P\\Child::LOOP", "P\\Child::RUN"):
            self.assertNotIn(unknown, values)
        text, count = inline_constants("{{ constant('P\\\\Child::PATH') }} {{ constant('P\\\\Child::LEVEL') }} "
                                       "{{ constant('P\\\\Child::RUN') }}", values)
        self.assertEqual(count, 2)
        self.assertIn("'core.captcha.altcha.config'", text)
        self.assertIn("{{ 3 }}", text)
        self.assertIn("constant('P\\\\Child::RUN')", text)

    ENTITY = (b"<?php declare(strict_types=1);\nnamespace Swag\\ExamplePlugin\\Faq;\n"
              b"use Shopware\\Core\\Content\\Product\\ProductEntity;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\Entity as EntityAttribute;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\Field;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\FieldType;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\ForeignKey;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\ManyToOne;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Attribute\\PrimaryKey;\n"
              b"use Shopware\\Core\\Framework\\DataAbstractionLayer\\Entity;\n\n"
              b"#[EntityAttribute('swag_faq_entry')]\nclass FaqEntryEntity extends Entity\n{\n"
              b"    #[PrimaryKey]\n    #[Field(type: FieldType::UUID)]\n    public string $id;\n\n"
              b"    #[ForeignKey(entity: 'product')]\n    public string $productId;\n\n"
              b"    #[Field(type: FieldType::TEXT, api: true)]\n    public string $question;\n\n"
              b"    #[Field(type: FieldType::INT)]\n    public ?int $sortOrder = null;\n\n"
              b"    #[ManyToOne(entity: 'product')]\n    public ?ProductEntity $product = null;\n\n"
              b"    public array $notStored = ['a' => [1, 2]];\n}\n")

    def test_an_entity_declared_with_attributes_is_an_entity(self):
        name, files, root = load(PLUGIN)
        files = dict(files)
        files["src/Faq/FaqEntryEntity.php"] = self.ENTITY
        g = decompile(files, name, root)
        self.assertEqual(compile_graph(g)["src/Faq/FaqEntryEntity.php"], self.ENTITY)
        node = [n for n in g.by_kind("php.entity-definition") if n.config["class"].endswith("FaqEntryEntity")][0]
        entity = node.config["entity"]
        self.assertEqual(entity["name"], "swag_faq_entry")
        self.assertEqual([(f["type"], f["storage"], f.get("flags", [])) for f in entity["fields"]], [
            ("IdField", "id", ["PrimaryKey", "Required"]),
            ("FkField", "product_id", ["Required"]),
            ("LongTextField", "question", ["Required", "ApiAware"]),
            ("IntField", "sort_order", []),
            ("ManyToOneAssociationField", "product", []),
        ])
        app, plan, _ = project(g)
        made = [n for n in app.by_kind("app.custom-entity") if n.config["name"] == "custom_entity_swag_faq_entry"][0]
        xml = compile_graph(app)["Resources/entities.xml"].decode("utf-8")
        self.assertIn('<many-to-one name="product" reference="product"', xml)
        self.assertIn('<text name="question" store-api-aware="true" required="true"', xml)
        self.assertTrue(made)
        _, host, _, info = hostgen.build(g, "https://host.example")
        self.assertEqual(json.loads(host["host.json"])["entities"]["swag_faq_entry"], "custom_entity_swag_faq_entry")
        kit = os.path.join(ROOT, "zx", "hostkit", "src")
        self.assertIn("function addAttribute(", _text(os.path.join(kit, "Remote", "Registry.php")))
        self.assertIn("addAttribute($class)", _text(os.path.join(kit, "Linker.php")))

    def test_language_codes_of_composer_json_fit_a_manifest(self):
        name, files, root = load(PLUGIN)
        files = dict(files)
        comp = json.loads(files["composer.json"])
        comp.setdefault("extra", {})["description"] = {"de_DE": "Hilfe", "en_GB": "Help", "x": "no language"}
        comp["extra"]["label"] = {"de_DE": "Hilfe", "en_GB": "Help"}
        files["composer.json"] = json.dumps(comp).encode("utf-8")
        app, _, _ = project(decompile(files, name, root))
        manifest = compile_graph(app)["manifest.xml"].decode("utf-8")
        self.assertIn('<description lang="de-DE">Hilfe</description>', manifest)
        self.assertNotIn("de_DE", manifest)
        self.assertNotIn("no language", manifest)

    def test_the_host_answers_what_real_plugins_asked_for(self):
        kit = os.path.join(ROOT, "zx", "hostkit", "src")
        linker = _text(os.path.join(kit, "Linker.php"))
        for mark in ("Remote\\Cache::class", "FlockStore", "'kernel.shopware_version_revision'", "function whyMissing(",
                     "getCompilerPassConfig()", "$definition->getFactory() !== null ? []", "$reached = $roots;",
                     "Looked for namespace"):
            self.assertIn(mark, linker, mark)
        self.assertIn("FilesystemTagAwareAdapter", _text(os.path.join(kit, "Remote", "Cache.php")))
        self.assertIn("function shopId()", _text(os.path.join(kit, "Host.php")))
        self.assertIn("http://symfony.com/schema/dic/", _text(os.path.join(kit, "NullExtension.php")))
        cli = _text(os.path.join(kit, "Cli.php"))
        self.assertIn("register_shutdown_function", cli)
        self.assertIn("The plugin does not load with Shopware", cli)

    def test_what_a_shop_refused_at_installation(self):
        """Each of these ended `app:install` in a real shop; none is caught by Shopware's schemas."""
        from zx.cloud import app_config
        allowed = sw.symbols()["configComponents"]
        # a component asked for by name inside an input field, and a comment between the cards
        config = (b"<?xml version=\"1.0\"?>\n<!-- licence -->\n<config>\n    <!-- general -->\n    <card>\n        <title>A</title>\n        <!-- stays -->\n"
                  b"        <input-field type=\"bool\">\n            <name>bridge</name>\n"
                  b"            <componentName>my-settings</componentName>\n        </input-field>\n    </card>\n"
                  b"    <!-- end -->\n</config>\n")
        out, changes = app_config(config, allowed, ())
        self.assertEqual(changes["bridge"], ("my-settings", "its <input-field>"))
        self.assertNotIn(b"componentName", out)
        self.assertEqual(re.findall(rb"<!-- (\w+) -->", out), [b"stays"])
        self.assertEqual([c.tag for c in ET.fromstring(out)], ["card"])
        # a route scope written with Shopware's constants is the scope
        pf = phpscan.scan("<?php #[Route(defaults: [PlatformRequest::ATTRIBUTE_ROUTE_SCOPE => [StorefrontRouteScope::ID]])] "
                          "class C { #[Route(path: '/a', name: 'frontend.a', defaults: "
                          "[PlatformRequest::ATTRIBUTE_LOGIN_REQUIRED => true], methods: [Request::METHOD_GET])] function a() {} }")
        route = phpscan.routes_of(pf.classes[0])[0]
        self.assertEqual((route["scope"], route["defaults"]), (["storefront"], {"_loginRequired": True}))
        # a definition that lists created_at as a plain date, and one column twice
        name, files, root = load(PLUGIN)
        files = dict(files)
        d = "src/Core/Content/Bundle/BundleDefinition.php"
        text = files[d].decode("utf-8")
        files[d] = text.replace("            new BoolField('active', 'active'),\n",
                                "            new BoolField('active', 'active'),\n"
                                "            new BoolField('active', 'isActive'),\n"
                                "            new DateTimeField('created_at', 'createdAt'),\n").encode("utf-8")
        self.assertNotEqual(files[d].decode("utf-8"), text)
        app, _, _ = project(decompile(files, name, root))
        entities = compile_graph(app)["Resources/entities.xml"].decode("utf-8")
        self.assertEqual(entities.count('name="active"'), 1)
        self.assertNotIn('name="created_at"', entities)
        # texts for the Administration below a key of Shopware's own
        files["src/Resources/app/administration/snippet/en-GB.json"] = json.dumps(
            {"global": {"entities": {"swag_bundle": "Bundle"}}, "swag-example": {"title": "Bundles"}}).encode("utf-8")
        app, plan, _ = project(decompile(files, name, root))
        texts = json.loads(compile_graph(app)["Resources/app/administration/snippet/en-GB.json"])
        self.assertEqual(texts, {"swag-example": {"title": "Bundles"}})
        self.assertIn("global", [p for p in plan if p["kind"] == "i18n.snippets" and p["verdict"] == "partial"][0]["why"])


class ThirdRoundOfPlugins(unittest.TestCase):
    """What the third round of open-source plugins asked for (minimum order value, delivery dates,
    storefront access protection, a translated custom entity)."""

    def test_a_repository_that_keeps_the_plugin_one_folder_down(self):
        from zx import source
        root = tempfile.mkdtemp()
        try:
            inner = os.path.join(root, "AcmeMin")
            os.makedirs(os.path.join(inner, "src"))
            with open(os.path.join(inner, "composer.json"), "w") as fh:
                json.dump({"type": "shopware-platform-plugin", "autoload": {"psr-4": {"Acme\\Min\\": "src/"}}}, fh)
            with open(os.path.join(inner, "src", "Min.php"), "w") as fh:
                fh.write("<?php\n")
            with open(os.path.join(root, "README.md"), "w") as fh:
                fh.write("readme")
            os.environ["ZX_QUIET"] = "1"
            name, files, _ = source.load(root)
            self.assertEqual(name, "AcmeMin")
            self.assertEqual(sorted(files), ["composer.json", "src/Min.php"])
        finally:
            shutil.rmtree(root)

    def test_the_line_item_type_written_where_the_line_item_is_made(self):
        analysis = {"classes": {"Acme\\X\\Processor": {"kind": "class", "constants": {"T": "acme-const"}, "methods": {"process": {"new": [
            {"class": "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem", "args": [{"kind": "value", "value": "id"}, {"kind": "value", "value": "minimumOrderValue"}]},
            {"class": "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem", "args": [{"kind": "value", "value": "id"}, {"kind": "value", "value": {"const": "Acme\\X\\Processor::T"}}]},
            {"class": "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem", "args": [{"kind": "value", "value": "id"}, {"kind": "value", "value": "product"}]},
        ]}}}}}
        self.assertEqual(logic._own_line_item_types(analysis, logic._constants(analysis)), ["acme-const", "minimumOrderValue"])

    def test_a_decorator_that_extends_what_it_decorates_inherits_its_methods(self):
        analysis = {"classes": {
            "Acme\\X\\DeliveryBuilder": {"kind": "class", "extends": "Shopware\\Core\\Checkout\\Cart\\Delivery\\DeliveryBuilder"},
            "Acme\\X\\Wrapper": {"kind": "class", "implements": ["Shopware\\Core\\Checkout\\Cart\\Delivery\\DeliveryBuilderInterface"]}}}
        self.assertEqual(logic._parents("Acme\\X\\DeliveryBuilder", analysis), ["Shopware\\Core\\Checkout\\Cart\\Delivery\\DeliveryBuilder"])
        self.assertEqual(logic._parents("Acme\\X\\Wrapper", analysis), [])

    def test_an_autowired_service_names_the_shop_services_of_its_constructor(self):
        files = {"src/Resources/config/services.xml": b'<container><services><defaults autowire="true" autoconfigure="true"/>'
                                                      b'<prototype namespace="Acme\\X\\" resource="../../"/></services></container>'}
        analysis = {"classes": {"Acme\\X\\Subscriber": {"kind": "class", "methods": {"__construct": {"params": {
            "transformer": "Shopware\\Core\\Framework\\Routing\\RequestTransformerInterface",
            "repo": "Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository",
            "context": "Shopware\\Core\\System\\SalesChannel\\SalesChannelContext",
            "config": "Shopware\\Core\\System\\SystemConfig\\SystemConfigService"}}}}}}
        self.assertEqual(logic._shop_services({}, analysis, files), ["Shopware\\Core\\Framework\\Routing\\RequestTransformerInterface"])

    def test_a_tagged_field_becomes_a_textarea_of_one_word_per_line(self):
        from zx.cloud import app_config
        out = app_config(b'<config><card><title>A</title><component name="sw-tagged-field"><name>allowedIps</name><label>IPs</label>'
                         b'<defaultValue>[]</defaultValue></component><component name="sw-tagged-field"><name>roles</name>'
                         b'<defaultValue>["a", "b"]</defaultValue></component></card></config>', set(), ())[0].decode()
        self.assertIn('<input-field type="textarea"><name>allowedIps</name><label>IPs</label></input-field>', out)
        self.assertIn("<defaultValue>a\nb</defaultValue>", out)
        self.assertNotIn("sw-tagged-field", out)

    def test_a_translated_custom_entity_keeps_its_translations(self):
        g, files = graph(PLUGIN)
        path = PluginAsShopwareApp.DEFINITION
        text = files[path].decode("utf-8").replace(
            "(new StringField('name', 'name'))->addFlags(new Required(), new ApiAware()),",
            "(new TranslatedField('name'))->addFlags(new ApiAware()),\n"
            "            new TranslationsAssociationField(BundleTranslationDefinition::class, 'swag_bundle_id'),").replace(
            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\StringField;",
            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\StringField;\n"
            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\TranslatedField;\n"
            "use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\TranslationsAssociationField;")
        translation = """<?php declare(strict_types=1);

namespace Swag\\ExamplePlugin\\Core\\Content\\Bundle;

use Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityTranslationDefinition;
use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\Flag\\ApiAware;
use Shopware\\Core\\Framework\\DataAbstractionLayer\\Field\\StringField;
use Shopware\\Core\\Framework\\DataAbstractionLayer\\FieldCollection;

class BundleTranslationDefinition extends EntityTranslationDefinition
{
    public const ENTITY_NAME = 'swag_bundle_translation';

    public function getEntityName(): string
    {
        return self::ENTITY_NAME;
    }

    protected function getParentDefinitionClass(): string
    {
        return BundleDefinition::class;
    }

    protected function defineFields(): FieldCollection
    {
        return new FieldCollection([
            (new StringField('name', 'name'))->addFlags(new ApiAware()),
        ]);
    }
}
"""
        services = "src/Resources/config/services.xml"
        registered = files[services].decode("utf-8").replace(
            '<tag name="shopware.entity.definition" entity="swag_bundle"/>\n        </service>',
            '<tag name="shopware.entity.definition" entity="swag_bundle"/>\n        </service>\n'
            '        <service id="Swag\\ExamplePlugin\\Core\\Content\\Bundle\\BundleTranslationDefinition">\n'
            '            <tag name="shopware.entity.definition" entity="swag_bundle_translation"/>\n        </service>')
        self.assertIn("BundleTranslationDefinition", registered)
        files = dict(files, **{path: text.encode("utf-8"), services: registered.encode("utf-8"),
                               path.replace("BundleDefinition", "BundleTranslationDefinition"): translation.encode("utf-8")})
        app, plan, _ = project(decompile(files, "SwagExamplePlugin"), "https://b.example.com")
        entities = compile_graph(app)["Resources/entities.xml"].decode("utf-8")
        self.assertRegex(entities, r'<string name="name"[^>]*translatable="true"')
        self.assertNotIn("swag_bundle_translation", entities)
        self.assertIn("folded into it as translatable", " ".join(p["why"] for p in plan))



class WhatTheAppsStillMissed(unittest.TestCase):
    """What running twelve apps through orders, scheduled tasks and every admin route still found."""

    def test_a_method_route_takes_the_acl_of_its_class_route(self):
        from zx import phpscan
        cls = phpscan.scan("""<?php
use Symfony\\Component\\Routing\\Attribute\\Route;
#[Route(defaults: ['_routeScope' => ['api'], '_acl' => ['order:read', 'scheduled_task:read']])]
class C {
    #[Route(path: '/api/_action/x', name: 'api.x', methods: ['GET'], defaults: ['_acl' => ['order:read']])]
    public function a() {}
    #[Route(path: '/api/_action/y', name: 'api.y', methods: ['GET'])]
    public function b() {}
}""").classes[0]
        routes = dict((r["name"], r) for r in phpscan.routes_of(cls))
        self.assertEqual(routes["api.y"]["defaults"]["_acl"], ["order:read", "scheduled_task:read"])
        self.assertEqual(routes["api.x"]["defaults"]["_acl"], ["order:read"])        # the method's own wins
        self.assertEqual(routes["api.y"]["scope"], ["api"])

    def test_a_shop_service_that_acts_for_someone_brings_its_privilege(self):
        from zx import host
        self.assertEqual(host.service_privileges([
            "Shopware\\Core\\System\\SalesChannel\\Context\\SalesChannelContextFactory",
            "Shopware\\Core\\Content\\Mail\\Service\\MailService",
            "Shopware\\Core\\Framework\\Adapter\\Cache\\CacheInvalidator",
            "Shopware\\Core\\Checkout\\Cart\\CartCalculator"]),
            ["api_proxy_switch-customer", "api_send_email", "system:clear:cache"])

    def test_services_the_host_answers_are_not_asked_of_the_shop(self):
        from zx import logic
        services = {"A\\Svc": {"args": ["@Shopware\\Core\\Framework\\App\\Payload\\AppPayloadServiceHelper",
                                        "@Shopware\\Core\\Checkout\\Cart\\SalesChannel\\CartService",
                                        "@Shopware\\Core\\Checkout\\Cart\\CartCalculator"]}}
        self.assertEqual(logic._shop_services(services, {"classes": {}}), ["Shopware\\Core\\Checkout\\Cart\\CartCalculator"])

    def test_a_prototype_event_names_no_shop_service(self):
        """A prototype registers every class of its namespace, events too; an event is built with the cart
        and a line item, which are data, not services of the shop."""
        from zx import logic
        files = {"src/Resources/config/services.xml": b'<services><defaults autowire="true"/><prototype namespace="V\\" resource="../../"/></services>'}
        ctor = lambda *types: {"kind": "class", "methods": {"__construct": {"params": {"p%d" % i: t for i, t in enumerate(types)}}}}
        analysis = {"classes": {"V\\Events\\AddEvent": ctor("Shopware\\Core\\Checkout\\Cart\\Cart", "Shopware\\Core\\Checkout\\Cart\\LineItem\\LineItem"),
                                "V\\Service\\Shares": ctor("Shopware\\Core\\Checkout\\Cart\\CartCalculator")}}
        self.assertEqual(logic._shop_services({}, analysis, files), ["Shopware\\Core\\Checkout\\Cart\\CartCalculator"])



class HostDocument(unittest.TestCase):
    """zx host writes the Lean document of the app with its host: what the host runs is not work to do."""

    def test_settle(self):
        from zx import host, ir
        g = ir.Graph("V", "shopware-plugin")
        def add(nid, kind, cls, effects=()):
            g.nodes[nid] = ir.Node(nid, kind, "native", {"class": cls})
            g.nodes[nid].effect(*effects)
        add("php:V\\Sub", "php.subscriber", "V\\Sub", ["event:subscribe:class:Shopware\\Storefront\\Page\\GenericPageLoadedEvent"])
        add("php:V\\Half", "php.subscriber", "V\\Half", ["event:subscribe:kernel.request"])
        add("php:V\\Ext", "php.entity-extension", "V\\Ext")
        add("php:V\\Mig", "php.migration", "V\\Mig")
        add("php:V\\Dec", "php.decorator", "V\\Dec")
        plan = [{"node": n, "kind": g.nodes[n].kind, "verdict": v, "target": "-", "why": "x"} for n, v in
                (("php:V\\Sub", "manual"), ("php:V\\Half", "blocked"), ("php:V\\Ext", "manual"),
                 ("php:V\\Mig", "manual"), ("php:V\\Dec", "blocked"))]
        found = {"hooks": [{"hook": "event.sync", "handler": "event:V\\Sub::on", "class": "V\\Sub"},
                           {"hook": "service.decorate", "handler": "decorator:V\\Dec::persist", "class": "V\\Dec"}],
                 "handlers": [{"id": "event:V\\Sub::on", "class": "V\\Sub", "kind": "event"},
                              {"id": "event:V\\Half::a", "class": "V\\Half", "kind": "event", "placement": "bus"},
                              {"id": "decorator:V\\Dec::persist", "class": "V\\Dec", "kind": "decorator"},
                              {"id": "decorator:V\\Dec::own", "class": "V\\Dec", "kind": "decorator", "placement": "bus"}],
                 "unserved": []}
        settled, events = host.settle(g, plan, found, {})
        verdicts = dict((p["node"], p["verdict"]) for p in settled)
        self.assertEqual(verdicts, {"php:V\\Sub": "remote", "php:V\\Half": "blocked", "php:V\\Ext": "manual",
                                    "php:V\\Mig": "remote", "php:V\\Dec": "remote"})
        self.assertEqual(events, ["class:Shopware\\Storefront\\Page\\GenericPageLoadedEvent"])
        self.assertEqual(plan[0]["verdict"], "manual")                    # the projection's plan is left as it was

    def test_the_fixture_with_its_host(self):
        """With its host the fixture's PHP is carried; what stays open is what the host cannot carry: an
        override of a core administration component, and a folder ZX did not understand."""
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "zx", "host", PLUGIN, "-o", tmp, "--url", "https://h.example"],
                               cwd=ROOT, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(b"proved no_event_is_lost", r.stdout)
            self.assertIn(b"proved data_access_is_granted", r.stdout)
            plan = json.load(open(os.path.join(tmp, "SwagExamplePlugin.host-plan.json")))["plan"]
            self.assertEqual(sorted(p["node"] for p in plan if p["verdict"] in ("manual", "blocked")),
                             ["admin.bundle:administration", "residual:legacy"])
            text = open(os.path.join(tmp, "SwagExamplePlugin.lean"), encoding="utf-8").read()
            self.assertIn("def zxHostEvents : List Nat", text)
            # the same plugin without a host: its PHP is work to do
            r = subprocess.run([sys.executable, "-m", "zx", "lean", PLUGIN, "-o", tmp], cwd=ROOT, capture_output=True)
            self.assertIn(b"OPEN   migration_is_complete", r.stdout)

if __name__ == "__main__":
    unittest.main()


class WooCommerceExtensions(unittest.TestCase):
    """A WooCommerce extension read into the same format as a Shopware plugin (zx/woo.py)."""

    FIXTURE = os.path.join(ROOT, "tests", "fixtures", "woocommerce", "wc-smart-fees")

    def _files(self):
        from zx.source import load
        return load(self.FIXTURE)[1]

    def test_it_is_told_from_a_shopware_plugin(self):
        from zx import woo
        from zx.source import load
        self.assertTrue(woo.is_woocommerce(self._files()))
        self.assertFalse(woo.is_woocommerce(load(os.path.join(ROOT, "tests", "fixtures", "ZxCartRule"))[1]))

    def test_every_hook_is_placed_or_named_with_its_reason(self):
        from zx import woo
        info = woo.read(self._files())
        places = dict((h["hook"], h["place"]) for h in info["hooks"])
        self.assertEqual(places["woocommerce_cart_calculate_fees"], "cart")
        self.assertEqual(places["woocommerce_check_cart_items"], "check")
        self.assertEqual(places["woocommerce_checkout_order_processed"], "order")
        self.assertEqual(places["plugins_loaded"], "boot")
        self.assertEqual(places["woocommerce_get_settings_products"], "settings")
        mail = [h for h in info["hooks"] if h["hook"] == "woocommerce_email_after_order_table"][0]
        self.assertFalse(mail["carried"])
        self.assertIn("mail", mail["note"])
        self.assertEqual(mail["at"], "wc-smart-fees.php:41")
        self.assertEqual(info["missingFunctions"], {})       # the runtime defines all it calls
        self.assertEqual(info["missingClasses"], {})

    def test_its_settings_become_the_configuration(self):
        from zx import woo
        info = woo.read(self._files())
        self.assertEqual(sorted(info["options"]), ["wcsf_enabled", "wcsf_fee", "wcsf_label", "wcsf_max_qty", "wcsf_rules", "wcsf_threshold"])
        self.assertEqual(info["options"]["wcsf_enabled"]["type"], "checkbox")
        self.assertEqual(info["options"]["wcsf_threshold"]["default"], "50")
        xml = woo.config_xml("T", info["options"]).decode()
        self.assertIn('<input-field type="bool">\n            <name>wcsfEnabled</name>', xml)
        self.assertIn("<defaultValue>4.95</defaultValue>", xml)
        errors = [e for r in (sw.check_xsd({"Resources/config/config.xml": xml.encode()}) or []) for e in r["errors"]]
        self.assertEqual(errors, [])

    def test_a_function_the_runtime_lacks_is_named_before_anything_runs(self):
        from zx import woo
        files = {"x.php": b"<?php\n/* Plugin Name: X */\nadd_action('woocommerce_cart_calculate_fees', 'x_fee');\n"
                          b"function x_fee($cart) { $s = wc_get_product_ids_on_sale(); echo strlen('wp_mail() in a text'); new WC_Coupon('a'); }\n"}
        info = woo.read(files)
        self.assertEqual(sorted(info["missingFunctions"]), ["wc_get_product_ids_on_sale"])   # not strlen, not x_fee, not a text
        stubs = woo.missing_php(info).decode()   # defined to say so when called, so the rest of the extension loads
        self.assertIn("function wc_get_product_ids_on_sale(...$args) { \\Zx\\Wp\\Wp::unsupported('wc_get_product_ids_on_sale'); }", stubs)
        self.assertEqual(sorted(info["missingClasses"]), ["WC_Coupon"])

    def test_the_bridge_is_a_shopware_plugin_with_the_extension_unchanged(self):
        from zx import woo
        files = self._files()
        name, out, _ = woo.bridge(files)
        self.assertEqual(name, "WooSmartFees")
        for path, data in files.items():
            self.assertEqual(out["port/wordpress/wp-content/plugins/wc-smart-fees/" + path], data)   # where WordPress keeps it
        self.assertIn("port/wordpress/wp-admin/includes/plugin.php", out)          # included by path: there, empty
        services = out["src/Resources/config/services.xml"].decode()
        self.assertIn('<tag name="shopware.cart.processor" priority="4000"/>', services)
        self.assertIn('<tag name="shopware.cart.validator"/>', services)
        self.assertIn('id="order.repository"', services)
        self.assertIn('id="product.repository"', services)      # a product's custom fields, read from the shop (cached)
        # the same contract as every platform: the bridge classes are the port's, the manifest names the places
        self.assertIn("class Totals extends \\Zx\\Port\\Bridge\\Totals", out["src/Bridge/Totals.php"].decode())
        m = json.loads(out["port/ports.json"])
        self.assertEqual(m["schema"], "transcend.port/1")
        self.assertEqual([(e["id"], e["platform"], e["runtime"]["class"]) for e in m["extensions"]], [("wc-smart-fees", "woocommerce", "Zx\\Wp\\Port")])
        self.assertTrue({"cart.totals", "cart.check", "order.placed"} <= set(m["extensions"][0]["places"]))
        from zx import port
        self.assertEqual(port.validate(json.loads(out["port/woo/wc-smart-fees/descriptor.json"])), [])

    def test_an_option_of_its_own_shape_is_set_as_json_and_activation_gives_its_default(self):
        from zx import woo
        info = woo.read(self._files())
        self.assertEqual(info["options"]["wcsf_rules"]["type"], "json")   # an array: no field of its own
        self.assertEqual([h["place"] for h in info["hooks"] if h["hook"] == "activate"], ["boot"])
        xml = woo.config_xml("T", info["options"]).decode()
        self.assertNotIn("<name>wcsfRules</name>", xml)
        self.assertIn("<name>wpOptions</name>", xml)
        files = {"q.php": b"<?php\n/* Plugin Name: Q */\nclass Q { const KEY = 'q_rules'; }\n"
                          b"define('Q_LIMITS', 'q_limits');\nadd_action('woocommerce_check_cart_items', 'q_check');\n"
                          b"function q_check() { $a = get_option(Q_LIMITS); $b = get_option(Q::KEY); }\n"}
        self.assertEqual(sorted(woo.read(files)["options"]), ["q_limits", "q_rules"])   # named by constants

    def test_quantity_hooks_become_the_products_purchase_limits_and_item_checks_the_carts(self):
        from zx import woo
        files = {"m.php": b"<?php\n/* Plugin Name: M */\n"
                          b"add_filter('woocommerce_quantity_input_args', 'm_args', 10, 2);\n"
                          b"add_filter('woocommerce_update_cart_validation', 'm_valid', 10, 4);\n"
                          b"function m_args($args, $product) { $args['min_value'] = 2; return $args; }\n"
                          b"function m_valid($ok, $key, $values, $qty) { return $qty % 2 === 0; }\n"}
        info = woo.read(files)
        places = dict((h["hook"], h["place"]) for h in info["hooks"])
        self.assertEqual(places["woocommerce_quantity_input_args"], "quantity")
        self.assertEqual(places["woocommerce_update_cart_validation"], "check")
        name, out, _ = woo.bridge(files)
        self.assertIn("class Quantity extends \\Zx\\Port\\Bridge\\Quantity", out["src/Bridge/Quantity.php"].decode())
        self.assertIn("src/Bridge/Check.php", out)
        self.assertNotIn("src/Bridge/Totals.php", out)     # no fee hook: no cart processor
        self.assertIn('<tag name="kernel.event_subscriber"/>', out["src/Resources/config/services.xml"].decode())
        self.assertEqual(json.loads(out["port/ports.json"])["extensions"][0]["places"], ["cart.check", "product.quantity"])

    def test_zx_reads_the_extension_as_a_plugin_whose_every_part_is_placed(self):
        from zx import cli
        g = cli._open(self.FIXTURE)
        self.assertEqual(g.meta["origin"], "shopware-plugin")
        self.assertEqual(g.meta["from"], "woocommerce-plugin")
        kinds = set(n.kind for n in g.nodes.values())
        self.assertIn("wordpress.extension", kinds)
        self.assertNotIn("residual", kinds)
        self.assertEqual([d["code"] for d in g.diagnostics if d["code"].startswith("WOO_")], ["WOO_HOOK_NOT_CARRIED"])

    def test_the_host_may_read_what_rebuilds_a_placed_order(self):
        from zx import host
        found = {"handlers": [{"kind": "event", "event": "checkout.order.placed", "delivery": "webhook"},
                              {"kind": "event", "event": "product.written", "delivery": "webhook"}]}
        reads = host.event_privileges(found)
        self.assertIn("order_line_item:read", reads)
        self.assertIn("sales_channel:read", reads)
        self.assertEqual(len(reads), len(set(reads)))

    @unittest.skipUnless(shutil.which("php"), "php is not installed")
    def test_the_runtime_runs_the_extension(self):
        r = subprocess.run(["php", os.path.join(ROOT, "zx", "wpkit", "tests", "runtime.php")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Review(unittest.TestCase):
    """zx audit: findings over PHP and Twig, the Lean statements, the studio page; zx carts: the rules."""

    CONTROLLER = r"""<?php
namespace Acme\Controller;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\Routing\Attribute\Route;
use Acme\Repo\Stats;

#[Route(defaults: ['_routeScope' => ['api']])]
class StatsController
{
    public function __construct(private readonly Connection $connection, private readonly Stats $stats) {}

    #[Route(path: '/api/acme/raw', methods: ['POST'])]
    public function raw(Request $request): JsonResponse
    {
        $sort = $request->get('sort');
        $rows = $this->connection->fetchAllAssociative("SELECT * FROM acme ORDER BY $sort");
        return new JsonResponse($rows);
    }

    #[Route(path: '/api/acme/safe/{id}', methods: ['GET'], defaults: ['_acl' => ['acme:read']])]
    public function safe(Request $request, string $id): JsonResponse
    {
        $page = (int) $request->get('page');
        $dir = $request->get('dir');
        if (!in_array($dir, ['ASC', 'DESC'], true)) {
            throw new \InvalidArgumentException('dir');
        }
        $rows = $this->connection->fetchAllAssociative('SELECT * FROM acme WHERE id = :id LIMIT ' . $page . ' ' . $dir, ['id' => $id]);
        return new JsonResponse($rows);
    }

    #[Route(path: '/api/acme/deep', methods: ['GET'], defaults: ['_acl' => ['acme:read']])]
    public function deep(Request $request): JsonResponse
    {
        return new JsonResponse($this->stats->byField($request->query->get('field')));
    }
}
"""
    REPO = r"""<?php
namespace Acme\Repo;
class Stats
{
    public function __construct(private readonly Connection $connection) {}

    public function byField(string $field): array
    {
        $sql = sprintf('SELECT %s, COUNT(*) FROM acme GROUP BY %s', $field, $field);
        return $this->connection->fetchAllAssociative($sql);
    }
}
"""

    def review(self, files, kind="plugin", reach=None):
        from zx import audit
        return audit.review({p: t.encode("utf-8") for p, t in files.items()}, kind, reach)

    def test_sql_from_request_input(self):
        r = self.review({"src/Controller/StatsController.php": self.CONTROLLER, "src/Repo/Stats.php": self.REPO})
        sql = [f for f in r["findings"] if f["kind"] == "sql"]
        self.assertEqual(sorted((f["file"], f["line"]) for f in sql),
                         [("src/Controller/StatsController.php", 17), ("src/Repo/Stats.php", 10)])
        deep = next(f for f in sql if f["file"] == "src/Repo/Stats.php")
        self.assertIn("Stats::byField() receives it", deep["via"][0])          # followed into the repository
        self.assertEqual(r["stats"]["sqlCalls"], 3)
        acl = [f for f in r["findings"] if f["kind"] == "acl"]
        self.assertEqual([f["detail"] for f in acl], ["StatsController::raw"])    # the others carry an _acl

    def test_sanitizers_and_guards_end_the_input(self):
        from zx import audit
        php = r"""<?php
class C {
    public function a(Request $request) {
        $id = $request->query->getInt('id');
        $name = $request->get('name');
        $col = match ($request->get('col')) { 'a' => 'col_a', 'b' => 'col_b', default => throw new \Exception() };
        $this->connection->executeStatement('DELETE FROM t WHERE id = ' . $id . ' AND c = ' . $col);
        $this->connection->executeStatement('UPDATE t SET n = ' . $this->connection->quote($name));
        $this->connection->executeStatement(sprintf('UPDATE t SET n = %d', $name));
        return new Response(htmlspecialchars($name));
    }
}
"""
        r = self.review({"C.php": php})
        self.assertEqual([f for f in r["findings"] if f["severity"] != "low"], [])
        self.assertEqual(audit.counts(r["findings"])["high"], 0)

    def test_redirects_through_objects(self):
        php = r"""<?php
class Urls {
    public function __construct(private string $finish) {}
    public static function fromRequest(Request $request): self { return new self((string) $request->get('finishUrl')); }
    public function finish(string $orderId): string { return str_replace('{id}', $orderId, $this->finish); }
}
class Gateway {
    public function byId(string $id): Payment { $p = $this->client->get($id); return new Payment($id, $p); }
}
class Route {
    public function __construct(private Gateway $gateway) {}
    #[Route(path: '/pay/finish/{transactionId}')]
    public function finish(string $transactionId, Request $request): RedirectResponse {
        $urls = Urls::fromRequest($request);
        if ($request->get('x')) {
            return new RedirectResponse($this->gateway->byId($transactionId)->getCheckoutUrl());
        }
        return new RedirectResponse($urls->finish($transactionId));
    }
}
"""
        r = self.review({"Route.php": php})
        self.assertEqual([(f["kind"], f["line"]) for f in r["findings"]], [("redirect", 18)])   # the template from the request, not the lookup by id

    def test_twig_raw(self):
        r = self.review({"src/Resources/views/storefront/page.html.twig":
                         "{{ page.searchTerm|raw }}\n{{ product.translated.description|raw }}\n{{ 'x'|trans|raw }}\n"
                         "{{ page.searchTerm|sw_sanitize|raw }}\n"})
        self.assertEqual([(f["line"], f["severity"]) for f in r["findings"]], [(1, "high"), (2, "low")])
        self.assertEqual(r["stats"]["rawOutputs"], 4)

    def test_woocommerce_handlers_and_reach(self):
        from zx import woo
        main = r"""<?php
/**
 * Plugin Name: Acme Fees
 * Requires Plugins: woocommerce
 */
add_action('woocommerce_cart_calculate_fees', 'acme_fees');
add_action('wp_ajax_nopriv_acme_save', 'acme_save');
function acme_fees($cart) {
    global $wpdb;
    $row = $wpdb->get_row("SELECT * FROM {$wpdb->prefix}acme WHERE code = '" . $_GET['code'] . "'");
    $cart->add_fee('Acme', 1);
}
function acme_save() {
    update_option('acme_rate', $_POST['rate']);
}
"""
        files = {"acme-fees.php": main.encode("utf-8")}
        reach = woo.reach_of(files)[0]
        r = self.review({"acme-fees.php": main}, "woocommerce", reach)
        by = {f["kind"]: f for f in r["findings"]}
        self.assertEqual(by["sql"]["severity"], "high")
        self.assertTrue(by["sql"]["reached"])                     # a cart hook TRANSCEND carries
        self.assertEqual(by["wp-handler"]["detail"], "wp_ajax_nopriv_acme_save")
        self.assertFalse(by["wp-handler"]["reached"])             # AJAX is not carried into the shop

    def test_lean_statements(self):
        from zx import audit
        findings = [{"kind": "sql", "severity": "high", "file": "a.php", "line": 3},
                    {"kind": "twig-raw", "severity": "low", "file": "b.twig", "line": 1},
                    {"kind": "redirect", "severity": "medium", "file": "c.php", "line": 9, "reached": False}]
        doc = {"title": "Acme", "nodes": [], "edges": []}
        audit.lean_section(doc, findings, lean._nid)
        theorems = {n["name"]: n for n in doc["nodes"] if n.get("kind") == "lean_theorem"}
        self.assertEqual(theorems["no_sql_from_input"]["tactics"], "sorry")
        self.assertEqual(theorems["no_unescaped_input_in_output"]["tactics"], "rfl")   # low and unreached do not count
        text = lean.lean_source(doc)
        self.assertIn('def zxSqlFindings : List String :=\n  [\n    "a.php:3"\n  ]', text)
        self.assertIn("theorem no_code_or_paths_from_input :\n    zxCodeFindings = [] := by\n  rfl", text)
        checked = lean.kernel_check(text)
        if checked is not None:
            self.assertTrue(checked["ok"], checked["errors"])
            self.assertEqual(checked["open"], 1)

    def test_cart_rules_and_studio(self):
        from zx import carts, studioapp
        cart = {"price": {"positionPrice": 30.0, "totalPrice": 34.9, "taxStatus": "gross"},
                "lineItems": [{"price": {"totalPrice": 20.0}}, {"price": {"totalPrice": 10.0}}],
                "deliveries": [{"shippingCosts": {"totalPrice": 4.9}}]}
        self.assertEqual(carts._check_amounts(cart), [])
        cart["lineItems"].append({"price": {"totalPrice": 2.5}})
        self.assertEqual([r for r, _ in carts._check_amounts(cart)], ["sum-of-lines"])
        report = {"shop": "http://shop", "seed": 1, "scenarios": [{"id": "c01", "violations": [{"rule": "stable"}]}]}
        self.assertIn('"c01 stable"', carts.lean(report))
        self.assertIn("sorry", carts.lean(report))
        rep = {"name": "Acme", "kind": "plugin", "about": {"title": "Acme", "does": [], "settings": []},
               "findings": [{"severity": "high", "file": "a.php", "line": 3, "code": "secret()", "via": ["x"], "detail": "d"}],
               "stats": {}, "counts": {}, "countsAll": {}, "statements": []}
        clean = dict(rep, name="Clean", findings=[], about={"title": "Clean", "does": [], "settings": []})
        shown, withheld = studioapp.redact([rep, clean])
        self.assertEqual(([r["name"] for r in shown], withheld), (["Clean"], 1))
        html = studioapp.page(shown, None, withheld=withheld)
        self.assertIn("TRANSCEND Review", html)
        self.assertNotIn("secret()", html)
        self.assertNotIn('"Acme"', html)


MAGENTO = os.path.join(FIX, "magento", "Acme_MinimumOrder")


class Workbench(unittest.TestCase):
    """The studio's pipeline, the platform adapters and the neutral surface model."""

    def test_magento_settings_port_to_shopware_and_veyndo(self):
        from zx import magento, platforms, surfaces
        name, files, _ = load(MAGENTO)
        p = platforms.detect(files)
        self.assertEqual((p.key, p.carries_code), ("magento2", True))
        model = p.surfaces(files)
        fields = {f["key"]: f for s in model if s["kind"] == "settings" for f in s["fields"]}
        self.assertEqual((fields["enabled"]["type"], fields["enabled"]["default"]), ("bool", "1"))
        self.assertEqual((fields["amount"]["type"], fields["amount"]["default"]), ("float", "50"))
        self.assertEqual((fields["fee"]["type"], fields["fee"]["default"]), ("float", "4.95"))
        self.assertEqual([o["id"] for o in fields["mode"]["options"]], ["block", "surcharge"])
        self.assertEqual(fields["api_key"]["type"], "password")
        # a list of Magento's payment methods: the shop's payment methods, by id
        self.assertEqual((fields["blocked_payments"]["type"], fields["blocked_payments"]["entity"]), ("multiselect", "payment_method"))
        self.assertEqual(fields["amount"]["source"]["path"], "acme_minimum_order/general/amount")
        # the app of its settings alone (for a module none of whose code has a place in the shop)
        app_name, app = magento.settings_app(files)
        self.assertEqual(app_name, "MgAcmeMinimumOrder")
        xsd = sw.check_xsd(app)
        if xsd is not None:
            self.assertEqual([e for r in xsd for e in r["errors"]], [])
        self.assertIn(b'<component name="sw-entity-multi-id-select">', app["Resources/config/config.xml"])
        # the port read back by the decompiler keeps every field, its type and its default
        g = decompile(app, app_name, "")
        back = {f["key"]: f for s in surfaces.from_graph(g) if s["kind"] == "settings" for f in s["fields"]}
        self.assertEqual(sorted(back), sorted(surfaces.camel(k) for k in fields if k != "blocked_payments"))
        self.assertEqual((back["enabled"]["type"], back["enabled"]["default"]), ("bool", "true"))
        self.assertEqual(back["mode"]["type"], "select")
        settings, notes = surfaces.veyndo_settings(model)
        self.assertEqual({s["key"]: s["kind"] for s in settings}["apiKey"], "secret")
        self.assertTrue(any("'mode' is a selection" in n for n in notes))
        self.assertTrue(any("payment method" in n for n in notes))

    def test_magento_module_is_carried_by_a_bridge(self):
        from zx import cli, magento
        name, files, _ = load(MAGENTO)
        info = magento.read(files)
        self.assertEqual(info["carried"], ["cart", "check", "order", "payment"])
        where = {(p["place"], p["kind"], p["name"]) for p in info["places"]}
        self.assertIn(("cart", "total", "acme_surcharge"), where)
        self.assertIn(("check", "observer", "sales_model_service_quote_submit_before"), where)
        self.assertIn(("order", "observer", "sales_order_place_after"), where)
        self.assertIn(("payment", "plugin", "Magento\\Payment\\Model\\MethodList"), where)
        self.assertEqual(info["missingClasses"], {})
        bname, out, _ = magento.bridge(files, name)
        self.assertEqual(bname, "MgAcmeMinimumOrder")
        # the module byte for byte, the runtime, what the XML says
        self.assertEqual(out["port/magento/Acme_MinimumOrder/module/Model/Total/Surcharge.php"], files["Model/Total/Surcharge.php"])
        for f in magento.RUNTIME:
            self.assertIn("port/magento/runtime/" + f, out)
        conf = json.loads(out["port/magento/Acme_MinimumOrder/port.json"])
        self.assertEqual(conf["totals"], [{"code": "acme_surcharge", "instance": "Acme\\MinimumOrder\\Model\\Total\\Surcharge", "sort": 450, "section": "quote"}])
        self.assertEqual(conf["fields"]["acme_minimum_order/general/blocked_payments"], {"key": "blockedPayments", "type": "multiselect", "entity": "payment_method"})
        self.assertEqual(conf["di"]["types"]["Magento\\Payment\\Model\\MethodList"]["plugins"][0]["name"], "acme_minimum_order_hide_payment")
        services = out["src/Resources/config/services.xml"].decode()
        self.assertIn('<tag name="shopware.cart.processor" priority="4000"/>', services)
        self.assertIn('<tag name="shopware.cart.validator"/>', services)
        self.assertIn("further configuration", out["src/Resources/config/config.xml"].decode())
        php = shutil.which("php")
        if php:
            for path in [p for p in out if p.startswith(("src/", "port/kit/")) and p.endswith(".php")] + ["port/magento/runtime/" + f for f in magento.RUNTIME]:
                with tempfile.NamedTemporaryFile("wb", suffix=".php") as fh:
                    fh.write(out[path])
                    fh.flush()
                    r = subprocess.run([php, "-l", fh.name], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, path + r.stdout + r.stderr)
        # from here a plugin like any: its module is one node, carried
        with contextlib.redirect_stdout(io.StringIO()):
            g = cli._decompile(out, bname, "")
        self.assertEqual(g.meta["from"], "magento2-module")
        self.assertEqual(len(g.by_kind("magento.module")), 1)

    def test_module_xml_configuration_is_read_from_the_modules(self):
        """Config\\Data with a module's reader: etc/<file> of each module, by its converter; BooleanUtils; Module\\Dir."""
        php = shutil.which("php")
        if not php:
            self.skipTest("no php")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "Acme_Zip", "etc"))
            with open(os.path.join(d, "Acme_Zip", "etc", "acme_zip.xml"), "w") as fh:
                fh.write('<?xml version="1.0"?><config><zip country="DE"><code active="true">26465</code>'
                         '<code active="false">26474</code></zip></config>')
            script = os.path.join(d, "t.php")
            with open(script, "w") as fh:
                fh.write(r"""<?php
require $argv[1] . '/zx/mgkit/Mg.php'; require_once $argv[1] . '/zx/mgkit/framework.php';
\Zx\Mg\Mg::$modules['Acme_Zip'] = ['id' => 'Acme_Zip', 'module' => 'Acme_Zip', 'dir' => $argv[2] . '/Acme_Zip', 'conf' => []];
class Conv implements \Magento\Framework\Config\ConverterInterface {
    public function __construct(private \Magento\Framework\Stdlib\BooleanUtils $b) {}
    public function convert($source) { $o = [];
        foreach ($source->getElementsByTagName('zip') as $z) foreach ($z->getElementsByTagName('code') as $c)
            if ($this->b->toBoolean($c->getAttribute('active'))) $o[$z->getAttribute('country')][] = $c->nodeValue;
        return $o; }
}
class Rd extends \Magento\Framework\Config\Reader\Filesystem {}
$data = new \Magento\Framework\Config\Data(new Rd(null, new Conv(new \Magento\Framework\Stdlib\BooleanUtils()), null, null, 'acme_zip.xml'));
echo json_encode([$data->get(), $data->get('DE/0'), (new \Magento\Framework\Module\Dir\Reader())->getModuleDir(\Magento\Framework\Module\Dir::MODULE_ETC_DIR, 'Acme_Zip')]);
""")
            r = subprocess.run([php, script, ROOT, d], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(json.loads(r.stdout), [{"DE": ["26465"]}, "26465", os.path.join(d, "Acme_Zip", "etc")])

    def test_magento_runtime_runs_the_fixture(self):
        """The fixture's own PHP on the runtime, without Shopware (zx/mgkit/tests/runtime.php)."""
        from zx import magento
        php = shutil.which("php")
        if not php:
            self.skipTest("no php")
        name, files, _ = load(MAGENTO)
        _, out, _ = magento.bridge(files, name)
        with tempfile.NamedTemporaryFile("wb", suffix=".json") as fh:
            fh.write(out["port/magento/Acme_MinimumOrder/port.json"])
            fh.flush()
            r = subprocess.run([php, os.path.join(ROOT, "zx", "mgkit", "tests", "runtime.php"), MAGENTO, fh.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout)
        # below the minimum: the collector's surcharge, cash on delivery not offered; above: neither
        self.assertEqual([(t["code"], t["title"], t["amount"]) for t in d["below"]], [("acme_surcharge", "Minimum order surcharge", 4.95)])
        self.assertEqual(d["belowPayments"], ["banktransfer"])
        self.assertEqual([t["amount"] for t in d["above"]], [0])
        self.assertEqual(d["abovePayments"], ["cashondelivery", "banktransfer"])
        # the shop's settings: by id; block mode stops the order
        self.assertEqual(d["blockPayments"], ["cashondelivery"])
        self.assertEqual(d["blocked"], "Orders below the minimum carry a surcharge.")
        # a placed order: what the observer set and wrote
        self.assertEqual(d["order"], {"acme_surcharge": 4.95})
        self.assertEqual(d["comments"], ["Minimum order surcharge of 4.95 applied."])
        self.assertEqual(d["notes"], [])

    def test_every_fixture_has_an_adapter(self):
        from zx import platforms
        for path, key in ((APP, "shopware-app"), (PLUGIN, "shopware-plugin"), (CARTRULE, "shopware-plugin"),
                          (os.path.join(FIX, "woocommerce", "wc-smart-fees"), "woocommerce")):
            with contextlib.redirect_stdout(io.StringIO()):
                _, files, _ = load(path)
            self.assertEqual(platforms.detect(files).key, key, path)

    def test_pipeline_communication_and_simulation(self):
        from zx import workbench
        if not logic.analyzer_ready():
            self.skipTest("the PHP analyzer is not installed")
        work = tempfile.mkdtemp()
        try:
            res = workbench.analyze(CARTRULE, work)
            self.assertEqual(res["platform"]["key"], "shopware-plugin")
            self.assertTrue(res["host"]["files"] and res["lean"]["obligations"])
            lanes = {n["id"]: n["lane"] for n in res["comm"]["nodes"]}
            hk = res["logic"]["hooks"][0]
            self.assertEqual(lanes["b:" + hk["handler"]], "bus")
            self.assertIn({"from": "b:" + hk["handler"], "to": "h:" + hk["handler"], "label": "signed HTTP", "kind": "sync"}, res["comm"]["edges"])
            # cached by digest: the second run reads the file
            self.assertEqual(workbench.analyze(CARTRULE, work)["digest"], res["digest"])
            sim = workbench.simulate(res, 0)
            self.assertEqual({s["src"] for s in sim["steps"]} - {"-"}, {"estimate"})
            app = res["host"]["app"]
            logged = [{"app": app, "hook": hk["hook"], "service": hk["service"], "memo": True, "ms": 2.0},
                      {"app": app, "hook": hk["hook"], "service": hk["service"], "memo": False, "ms": 40.0, "httpMs": 12.0,
                       "hostMs": 8.0, "pluginMs": 0.5, "treeMs": 6.0, "checkMs": 3.0, "bytesOut": 9000, "bytesIn": 900,
                       "hostSteps": {"take": 4.0, "build": 2.0, "diff": 1.0}, "parts": {"context": [8000, False, "a"], "cart": [1000, True, "b"]}}]
            sim = workbench.simulate(res, 0, logged)
            self.assertEqual((sim["measured"]["real"], sim["measured"]["memo"], sim["measuredTotal"]), (1, 1, 40.0))
            post = next(s for s in sim["steps"] if s["label"].startswith("POST"))
            self.assertIn("unchanged: not sent again", post["detail"])
        finally:
            shutil.rmtree(work)

    def test_upload_stays_in_its_folder(self):
        from zx import workbench
        work = tempfile.mkdtemp()
        try:
            buf = io.BytesIO()
            with __import__("zipfile").ZipFile(buf, "w") as z:
                z.writestr("Acme/registration.php", "<?php // Magento")
                z.writestr("Acme/etc/module.xml", "<config/>")
            dest = workbench.unpack_upload(buf.getvalue(), "acme.zip", work)
            self.assertEqual(sorted(os.listdir(dest)), ["etc", "registration.php"])
            self.assertIn("acme", [i["name"] for i in workbench.library(work)])
            bad = io.BytesIO()
            with __import__("zipfile").ZipFile(bad, "w") as z:
                z.writestr("../evil.php", "<?php")
            with self.assertRaises(ValueError):
                workbench.unpack_upload(bad.getvalue(), "evil.zip", work)
            self.assertFalse(os.path.exists(os.path.join(work, "uploads", "evil.php")))
        finally:
            shutil.rmtree(work)

    def test_server_answers_this_machine_only(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from zx import workbench
        work = tempfile.mkdtemp()
        workbench.Handler.state = workbench.State(work)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), workbench.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = "http://127.0.0.1:%d" % srv.server_address[1]
            lib = json.loads(urllib.request.urlopen(base + "/api/library").read())
            self.assertIn("magento2", [p["key"] for p in lib["platforms"]])
            self.assertIn("ZxCartRule", [i["name"] for i in lib["items"]])
            req = urllib.request.Request(base + "/api/library", headers={"Origin": "http://evil.example"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            self.assertEqual(e.exception.code, 403)
            self.assertIn(b"TRANSCEND Studio", urllib.request.urlopen(base + "/").read())
        finally:
            srv.shutdown()
            shutil.rmtree(work)

    def test_agent_prompt_and_switch(self):
        from zx import agents
        old = os.environ.get("ZX_AGENT")
        os.environ["ZX_AGENT"] = "off"
        try:
            self.assertIsNone(agents.mode())
            self.assertIn("error", agents.verify("finding", {}, CARTRULE, {"name": "ZxCartRule"}))
        finally:
            if old is None:
                del os.environ["ZX_AGENT"]
            else:
                os.environ["ZX_AGENT"] = old
        text, f, line = agents.prompt("finding", {"rule": "sql", "severity": "high", "title": "SQL from the request",
                                                  "file": "src/A.php", "line": 12, "why": "x"}, CARTRULE, {"name": "ZxCartRule"})
        self.assertEqual((f, line), ("src/A.php", 12))
        self.assertIn("is this finding real", text)
        self.assertEqual(agents.VERDICT["properties"]["verdict"]["enum"], ["confirmed", "refuted", "uncertain"])


GIFT = os.path.join(FIX, "magento", "Acme_GiftRule")
GUARD = os.path.join(FIX, "magento", "Acme_AddressGuard")
WOOFIX = os.path.join(FIX, "woocommerce", "wc-smart-fees")


class PortSchema(unittest.TestCase):
    """One schema for every shop system (zx/port.py, transcend.port/1) and one contract for every runtime
    (zx/portkit): Shopware, WooCommerce and Magento packages say what they are in the same terms, and one
    plugin carries extensions of several platforms."""

    def _describe(self, path):
        from zx import platforms
        name, files, _ = load(path)
        with contextlib.redirect_stdout(io.StringIO()):
            return platforms.detect(files).descriptor(files, name)

    def _bundle(self, *paths, name="PortTest"):
        from zx import platforms
        return platforms.bundle([load(p)[:2] for p in paths], name)

    def test_every_platform_says_what_it_is_in_one_schema(self):
        from zx import port
        seen = {}
        for path in (CARTRULE, os.path.join(FIX, "SwagCompleteApp"), MAGENTO, WOOFIX):
            d = self._describe(path)
            self.assertEqual(port.validate(d), [], path)
            seen[d["platform"]] = set(d["places"])
        self.assertEqual(set(seen), {"shopware-plugin", "shopware-app", "magento2", "woocommerce"})
        # the same words for the same place, whatever the platform calls it
        self.assertIn("cart.totals", seen["shopware-plugin"])
        self.assertIn("cart.totals", seen["magento2"])
        self.assertIn("cart.totals", seen["woocommerce"])
        self.assertIn("order.placed", seen["magento2"] & seen["woocommerce"])

    def test_a_bundle_carries_extensions_of_two_platforms_in_one_plugin(self):
        from zx import magento, port, woo
        name, out = self._bundle(WOOFIX, MAGENTO, GIFT)
        m = port.manifest(out)
        self.assertEqual(m["schema"], port.SCHEMA)
        self.assertEqual([(e["id"], e["platform"], e["configPrefix"], e["switch"]) for e in m["extensions"]],
                         [("wc-smart-fees", "woocommerce", "x1", True), ("Acme_MinimumOrder", "magento2", "x2", True),
                          ("Acme_GiftRule", "magento2", "x3", True)])
        # one runtime per platform, once for all of its extensions; the contract and the four services once
        for f in magento.RUNTIME:
            self.assertIn("port/magento/runtime/" + f, out)
        self.assertIn("port/wordpress/runtime/Port.php", out)
        for f in port.KIT_FILES:
            self.assertIn("port/kit/" + f, out)
        for svc in ("Totals", "Check", "OrderPlaced"):
            self.assertIn("class %s extends \\Zx\\Port\\Bridge\\%s" % (svc, svc), out["src/Bridge/%s.php" % svc].decode())
        # where each service acts is written in the plugin's own class, so that the shop's bus finds it (zx/logic.py)
        from zx.decompile import decompile
        with contextlib.redirect_stdout(io.StringIO()):
            g = decompile(out, name, "")
        found = {n.config.get("class"): n for n in (g.nodes.values() if isinstance(g.nodes, dict) else g.nodes)}
        ns = "Port\\%s\\Bridge\\" % name
        self.assertIn("cart-processor", found[ns + "Totals"].config.get("roles") or [])
        self.assertEqual([e["event"] for e in found[ns + "OrderPlaced"].config.get("events") or []], ["checkout.order.placed"])
        self.assertIn("CartValidatorInterface", out["src/Bridge/Check.php"].decode())
        config = out["src/Resources/config/config.xml"].decode()
        for prefix in ("x1", "x2", "x3"):
            self.assertIn("<name>%sActive</name>" % prefix, config)       # each extension has its switch
        for card in ET.fromstring(config).findall("card"):               # Shopware's config.xsd: letters and digits only
            for field in card:
                if field.find("name") is not None:
                    self.assertRegex(field.findtext("name"), r"^[a-zA-Z][a-zA-Z0-9]*$")
        self.assertIn("<name>x3MgSalesRules</name>", config)              # the merchant's rules of the module that adds an action
        self.assertNotIn("<name>x2MgSalesRules</name>", config)
        self.assertEqual(port.origin(out), "transcend-port")
        self.assertEqual(json.loads(out["composer.json"])["extra"]["zx-origin"]["kind"], "transcend-port")

    def test_checkout_fields_are_order_custom_fields_and_comments_the_customer_comment(self):
        from zx import magento, port
        name, out = self._bundle(GIFT, MAGENTO)
        m = port.manifest(out)
        self.assertEqual(m["checkoutFields"], [{"name": "zx_checkout_porttest__acme_delivery_date", "set": "zx_checkout_porttest",
                                                "key": "acme_delivery_date", "type": "date", "ports": ["Acme_GiftRule"]}])
        plugin = out["src/PortTest.php"].decode()
        self.assertIn("public function install(", plugin)
        self.assertIn("Zx\\Port\\Fields::install(", plugin)
        # in a host the plugin class does not run: the app declares them
        manifest = b'<?xml version="1.0"?><manifest><meta><name>PortTest</name></meta><webhooks/></manifest>'
        root = ET.fromstring(hostgen.port_custom_fields(manifest, out))
        self.assertEqual([c.tag for c in root], ["meta", "custom-fields", "webhooks"])
        self.assertEqual(root.find("custom-fields/custom-field-set/name").text, "zx_checkout_porttest")
        self.assertEqual(root.find("custom-fields/custom-field-set/fields/datetime").get("name"), "zx_checkout_porttest__acme_delivery_date")
        # a comment column (setup scripts too, by constant) is the shop's customer comment, no custom field
        files = {"Setup/InstallData.php": b"<?php $q->addAttribute('quote', OrderComment::FIELD, ['type' => Table::TYPE_TEXT]);"
                                          b" $s->addAttribute('order', OrderComment::FIELD, ['type' => Table::TYPE_TEXT]);",
                 "Model/OrderComment.php": b"<?php class OrderComment { const FIELD = 'acme_order_comment'; }"}
        self.assertEqual(magento.checkout_fields(files), [{"key": "acme_order_comment", "kind": "comment", "type": "text"}])

    @unittest.skipUnless(shutil.which("php"), "no PHP on this machine")
    def test_address_plugins_run_in_the_rest_checkout_and_rates_know_their_address(self):
        """Plugins on the address services see Magento's REST area and body; a rate's address has its country and postcode."""
        name, out = self._bundle(GUARD)

        def run(overlay):
            with tempfile.TemporaryDirectory() as tmp:
                for path, data in out.items():
                    os.makedirs(os.path.dirname(os.path.join(tmp, path)), exist_ok=True)
                    with open(os.path.join(tmp, path), "wb") as fh:
                        fh.write(data)
                with open(os.path.join(tmp, "settings.json"), "w") as fh:
                    json.dump({"x1Active": True}, fh)
                with open(os.path.join(tmp, "overlay.json"), "w") as fh:
                    json.dump(overlay, fh)
                r = subprocess.run(["php", os.path.join(ROOT, "zx", "portkit", "tests", "ports.php"), tmp,
                                    os.path.join(tmp, "settings.json"), os.path.join(tmp, "overlay.json")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return json.loads(r.stdout)["small"]

        plain = run({})
        self.assertEqual(plain["messages"], [])
        self.assertEqual(plain["shipping"], ["s-std", "s-exp"])
        bad = run({"shipping": {"street": ["{{var this.getTemplateFilter()}}"]}})
        self.assertIn("This address is not permitted.", [m["text"] for m in bad["messages"]])
        self.assertEqual(run({"shipping": {"postcode": "99100"}})["shipping"], [])

    @unittest.skipUnless(shutil.which("php"), "no PHP on this machine")
    def test_the_contract_runs_every_platform_of_a_bundle(self):
        """zx/portkit/tests/ports.php: the bridge's runtimes on requests of the request schema, without Shopware."""
        name, out = self._bundle(WOOFIX, MAGENTO, GIFT)
        rules = [{"rule_id": 7, "name": "Free mug", "simple_action": "acme_gift", "discount_amount": 2, "gift_sku": "SW-GIFT", "sort_order": 1,
                  "conditions": {"type": "Magento\\SalesRule\\Model\\Rule\\Condition\\Combine", "aggregator": "all", "value": "1", "conditions": [
                      {"type": "Magento\\SalesRule\\Model\\Rule\\Condition\\Address", "attribute": "base_subtotal", "operator": ">=", "value": "50"}]}},
                 {"rule_id": 8, "name": "10 % off", "simple_action": "by_percent", "discount_amount": 10, "sort_order": 2}]

        def run(settings, overlay=None):
            with tempfile.TemporaryDirectory() as tmp:
                for path, data in out.items():
                    os.makedirs(os.path.dirname(os.path.join(tmp, path)), exist_ok=True)
                    with open(os.path.join(tmp, path), "wb") as fh:
                        fh.write(data)
                with open(os.path.join(tmp, "settings.json"), "w") as fh:
                    json.dump(settings, fh)
                with open(os.path.join(tmp, "overlay.json"), "w") as fh:
                    json.dump(overlay or {}, fh)
                r = subprocess.run(["php", os.path.join(ROOT, "zx", "portkit", "tests", "ports.php"), tmp,
                                    os.path.join(tmp, "settings.json"), os.path.join(tmp, "overlay.json")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return json.loads(r.stdout)

        on = {"x1Active": True, "x2Active": True, "x2Mode": "surcharge", "x2Amount": 50, "x2Fee": 4.95, "x2Enabled": True,
              "x3Active": True, "x3MgSalesRules": json.dumps(rules)}
        d = run(on, {"checkout": {"fields": {"acme_delivery_date": "2020-01-01"}}})
        self.assertEqual(d["platforms"], ["Zx\\Wp\\Port", "Zx\\Mg\\Port"])
        small = {(l["port"], l["code"]): l for l in d["small"]["lines"]}
        self.assertEqual(small[("wc-smart-fees", "small-order-fee-free-from-50-00-eur")]["amount"], 4.95)   # a WooCommerce fee
        self.assertEqual(small[("Acme_MinimumOrder", "acme_surcharge")]["amount"], 4.95)                   # a Magento totals collector
        self.assertEqual(small[("Acme_GiftRule", "salesrule_8")]["tax"], "goods")                          # a cart price rule
        self.assertEqual(d["small"]["payments"], ["p-pre", "p-inv"])                                       # cash on delivery refused
        large = {(l["port"], l["code"]): l for l in d["large"]["lines"]}
        self.assertEqual(large[("Acme_GiftRule", "gift_sw-gift")]["gift"], {"sku": "SW-GIFT", "qty": 2, "rule": 7})   # the module's action
        self.assertAlmostEqual(large[("Acme_GiftRule", "salesrule_8")]["amount"], -10.084)                 # the gift gets no discount
        self.assertEqual(large[("Acme_GiftRule", "acme_packaging")]["tax"], {"rate": 19})                  # Magento's tax calculation
        self.assertIn({"port": "wc-smart-fees", "type": "error", "text": "You can order at most 10 of Mug."}, d["large"]["messages"])
        self.assertIn("The delivery date 2020-01-01 is in the past.", [m["text"] for m in d["large"]["messages"]])   # a checkout field
        self.assertEqual(d["small"]["order"]["Acme_MinimumOrder"], {"data": {"acme_surcharge": 4.95}, "comments": ["Minimum order surcharge of 4.95 applied."]})
        # WooCommerce's fees of the order: its own and the Magento collector's charge; the cart rule's discount is a discount
        self.assertEqual(d["small"]["order"]["wc-smart-fees"]["data"]["_wcsf_fee_paid"], "9.90")
        # the merchant switches an extension off: its code takes no part, the others' does
        off = run(dict(on, x2Active=False))
        self.assertNotIn("Acme_MinimumOrder", {l["port"] for l in off["small"]["lines"]})
        self.assertIn("p-cash", off["small"]["payments"] or ["p-cash"])                             # nothing refuses it now
        self.assertIn("wc-smart-fees", {l["port"] for l in off["small"]["lines"]})
