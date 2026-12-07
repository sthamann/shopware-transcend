"""Shopware's declarative file formats as FileSchemas.

Field order follows the Shopware XSD sequences, so a freshly authored node is
emitted in schema order. Anything missing here still round-trips (see Spec).
"""
from __future__ import annotations

from .liftxml import Entry, FileSchema
from .xmlcodec import FlagSpec, Spec

XSI = "http://www.w3.org/2001/XMLSchema-instance"
MANIFEST_XSD = ("https://raw.githubusercontent.com/shopware/shopware/trunk/"
                "src/Core/Framework/App/Manifest/Schema/manifest-3.0.xsd")
ENTITIES_XSD = ("https://raw.githubusercontent.com/shopware/shopware/trunk/"
                "src/Core/System/CustomEntity/Xml/entity-1.0.xsd")

D, S_, R, N_ = "declarative", "sandbox", "remote", "native"

# -- manifest.xml ----------------------------------------------------------
META = Spec([("name", "s"), ("label", "i"), ("description", "i"), ("author", "s"), ("copyright", "s"),
             ("version", "s"), ("icon", "s"), ("license", "s"), ("compatibility", "s"),
             ("privacy", "s"), ("privacyPolicyExtensions", "i")])
SETUP = Spec([("registrationUrl", "s"), ("secret", "s")])
PERMISSIONS = Spec([("read", "l"), ("create", "l"), ("update", "l"), ("delete", "l"), ("crud", "l"),
                    ("permission", "l")])
ALLOWED_HOSTS = Spec([("host", "l")])
SEO_URL = Spec([("path", "i")], attrs=["name", "hook"])
ENTITY_SEO_URL = Spec([("default-template", "s")], attrs=["name", "hook", "entity"])
STOREFRONT = Spec([("template-load-priority", "s"), ("seo-url", "n", SEO_URL),
                   ("entity-seo-url", "n", ENTITY_SEO_URL)])
GATEWAYS = Spec([("checkout", "s"), ("context", "s"), ("inAppPurchases", "s")])
WEBHOOK = Spec(attrs=["name", "url", "event", "onlyLiveVersion"])
ACTION_BUTTON = Spec([("label", "i")], attrs=["action", "entity", "view", "url"])
ADMIN_MODULE = Spec([("label", "i")], attrs=["name", "source", "parent", "position"])
MAIN_MODULE = Spec(attrs=["source"])
BASE_APP_URL = Spec(text="url")
CUSTOM_FIELD_SET = Spec([("name", "s"), ("label", "i"), ("related-entities", "x"), ("fields", "x")],
                        attrs=["global"])
COOKIE = Spec([("cookie", "s"), ("snippet-name", "s"), ("snippet-description", "s"),
               ("value", "s"), ("expiration", "s")])
COOKIE_GROUP = Spec([("snippet-name", "s"), ("snippet-description", "s"), ("entries", "x")])
PAYMENT = Spec([("identifier", "s"), ("name", "i"), ("description", "i"), ("pay-url", "s"),
                ("finalize-url", "s"), ("validate-url", "s"), ("capture-url", "s"),
                ("refund-url", "s"), ("recurring-url", "s"), ("icon", "s")])
SHIPPING = Spec([("identifier", "s"), ("name", "i"), ("description", "i"), ("icon", "s"),
                 ("position", "s"), ("active", "s"), ("delivery-time", "x"), ("tracking-url", "i")])
RULE_CONDITION = Spec([("identifier", "s"), ("name", "i"), ("group", "s"), ("script", "s"),
                       ("constraints", "x")])
TAX_PROVIDER = Spec([("identifier", "s"), ("name", "s"), ("priority", "s"), ("process-url", "s")])
DOCUMENT_CONFIG = Spec([(key, "s") for key in (
    "page-size", "page-orientation", "items-per-page", "display-header", "display-footer",
    "display-page-count", "display-line-items", "display-prices", "filename-prefix", "filename-suffix",
    "display-company-address", "display-return-address", "display-customer-vat-id",
    "display-line-item-position", "display-divergent-delivery-address")])
DOCUMENT_TYPE = Spec([("identifier", "s"), ("label", "i"), ("formats", "o", Spec([("format", "l")])),
                      ("config", "o", DOCUMENT_CONFIG)])
# <requirements> holds one empty element per requirement the shop has to meet.
REQUIREMENTS = FlagSpec("requirements")

MANIFEST = FileSchema(
    "app.manifest", "manifest", "app.fragment",
    one={
        "meta": Entry("app.meta", D, META),
        "setup": Entry("app.setup", R, SETUP),
        "permissions": Entry("app.permissions", D, PERMISSIONS),
        "allowed-hosts": Entry("app.allowed-hosts", D, ALLOWED_HOSTS),
        "storefront": Entry("app.storefront", D, STOREFRONT),
        "gateways": Entry("app.gateways", R, GATEWAYS),
        "requirements": Entry("app.requirements", D, REQUIREMENTS),
    },
    each={
        "admin": {
            "action-button": Entry("app.action-button", R, ACTION_BUTTON),
            "module": Entry("app.admin-module", R, ADMIN_MODULE),
            "main-module": Entry("app.main-module", R, MAIN_MODULE),
            "base-app-url": Entry("app.base-app-url", R, BASE_APP_URL),
        },
        "custom-fields": {"custom-field-set": Entry("app.custom-field-set", D, CUSTOM_FIELD_SET)},
        "webhooks": {"webhook": Entry("app.webhook", R, WEBHOOK)},
        "cookies": {"cookie": Entry("app.cookie", D, COOKIE, name_key="cookie"),
                    "group": Entry("app.cookie-group", D, COOKIE_GROUP, name_key="snippet-name")},
        "payments": {"payment-method": Entry("app.payment-method", R, PAYMENT)},
        "shipping-methods": {"shipping-method": Entry("app.shipping-method", D, SHIPPING)},
        "rule-conditions": {"rule-condition": Entry("app.rule-condition", S_, RULE_CONDITION)},
        "tax": {"tax-provider": Entry("app.tax-provider", R, TAX_PROVIDER)},
        "documents": {"document-type": Entry("app.document-type", D, DOCUMENT_TYPE, name_key="identifier")},
    },
    order=["meta", "setup", "admin", "storefront", "permissions", "allowed-hosts", "custom-fields",
           "webhooks", "cookies", "payments", "shipping-methods", "rule-conditions", "tax", "gateways",
           "documents", "requirements"],
)

# -- Resources/config/custom-fields.xml (preferred over the manifest section) --
CUSTOM_FIELDS = FileSchema(
    "app.custom-fields", "custom-fields", "app.custom-fields-fragment",
    items={"custom-field-set": Entry("app.custom-field-set", D, CUSTOM_FIELD_SET)})

# -- Resources/entities.xml ------------------------------------------------
CUSTOM_ENTITY = Spec([("fields", "x")],
                     attrs=["name", "custom-fields-aware", "label-property", "cms-aware"])
ENTITIES = FileSchema("app.entities", "entities", "app.entities-fragment",
                      items={"entity": Entry("app.custom-entity", D, CUSTOM_ENTITY)})

# -- Resources/config/admin-ui.xml: administration pages for custom entities --
ADMIN_UI_ENTITY = Spec([("listing", "x"), ("detail", "x")],
                       attrs=["name", "navigation-parent", "position", "icon", "color"])
ADMIN_UI = FileSchema("app.admin-ui", "admin-ui", "app.admin-ui-fragment",
                      items={"entity": Entry("app.entity-admin-ui", D, ADMIN_UI_ENTITY)})

# -- Resources/mcp.xml: tools, prompts and resources offered to AI agents ---
MCP_TOOL = Spec([("label", "i"), ("description", "i"), ("input-schema", "x"),
                 ("required-privileges", "o", Spec([("privilege", "l")]))], attrs=["name", "url"])
MCP_PROMPT = Spec([("label", "i"), ("description", "i")], attrs=["name", "url"])
MCP_RESOURCE = Spec([("label", "i"), ("description", "i")], attrs=["name", "uri", "url", "mime-type"])
MCP = FileSchema(
    "app.mcp", "mcp", "app.mcp-fragment",
    each={"mcp-tools": {"mcp-tool": Entry("app.mcp-tool", R, MCP_TOOL)},
          "mcp-prompts": {"mcp-prompt": Entry("app.mcp-prompt", R, MCP_PROMPT)},
          "mcp-resources": {"mcp-resource": Entry("app.mcp-resource", R, MCP_RESOURCE)}},
    order=["mcp-tools", "mcp-prompts", "mcp-resources"],
)

# -- Resources/flow.xml ----------------------------------------------------
FLOW_META = Spec([("name", "s"), ("label", "i"), ("description", "i"), ("headline", "i"), ("url", "s"),
                  ("sw-icon", "s"), ("icon", "s"), ("requirements", "l"), ("delayable", "s"),
                  ("badge", "i")])
FLOW = FileSchema(
    "app.flow", "flow-extensions", "app.flow-fragment",
    each={
        "flow-events": {"flow-event": Entry("app.flow-trigger", D, Spec([("name", "s"), ("aware", "l")]))},
        "flow-actions": {"flow-action": Entry("app.flow-action", R, Spec(
            [("meta", "o", FLOW_META), ("headers", "x"), ("parameters", "x"), ("config", "x")]))},
    },
    order=["flow-events", "flow-actions"],
)
# Shopware < 6.5 used flow-action.xml with root <flow-actions>.
FLOW_LEGACY = FileSchema(
    "app.flow-legacy", "flow-actions", "app.flow-fragment",
    items={"flow-action": Entry("app.flow-action", R, Spec(
        [("meta", "o", FLOW_META), ("headers", "x"), ("parameters", "x"), ("config", "x")]))},
)

# -- Resources/cms.xml -----------------------------------------------------
CMS = FileSchema(
    "app.cms", "cms", "app.cms-fragment",
    each={"blocks": {"block": Entry("app.cms-block", D, Spec(
        [("name", "s"), ("category", "s"), ("label", "i"), ("slots", "x"), ("default-config", "x")]))}},
)

# -- Resources/config/config.xml (same format for apps and plugins) --------
INPUT_FIELD = Spec([("name", "s"), ("label", "i"), ("placeholder", "i"), ("helpText", "i"),
                    ("defaultValue", "s"), ("required", "s"), ("disabled", "s"), ("copyable", "s"),
                    ("css", "s"), ("options", "x")], attrs=["type", "cache-relevant"])
# A <component> passes its children to the administration component as properties, so the list is open.
COMPONENT = Spec([("name", "s"), ("entity", "s"), ("label", "i"), ("placeholder", "i"), ("helpText", "i"),
                  ("defaultValue", "s"), ("required", "s"), ("disabled", "s"), ("options", "x")],
                 attrs=[("name", "component"), "cache-relevant"])
CARD = Spec([("title", "i"), ("subtitle", "i"), ("name", "s"), ("ai-badge", "s"), ("flag", "s"),
             ("input-field", "n", INPUT_FIELD), ("component", "n", COMPONENT)])
CONFIG = FileSchema(
    "config.xml", "config", "config.fragment",
    items={"card": Entry("config.card", D, CARD, name_key="name")},
    # A <tab> is a node of its own (title, name) and holds cards.
    each={"tab": {"card": Entry("config.card", D, CARD, name_key="name")}},
    heads={"tab": Entry("config.tab", D, Spec([("title", "i"), ("name", "s")]), name_key="name")},
)

# -- Resources/config/services.xml (Symfony DI, plugins) -------------------
SERVICE = Spec(
    [("argument", "g"), ("tag", "g"), ("call", "g"), ("property", "g"), ("bind", "g"),
     ("factory", "x"), ("configurator", "x")],
    attrs=["id", "class", "public", "decorates", "decoration-inner-name", "decoration-priority",
           "decoration-on-invalid", "parent", "abstract", "lazy", "autowire", "autoconfigure",
           "shared", "alias"])
SERVICES = FileSchema(
    "plugin.services", "container", "php.di-fragment", tier=N_,
    each={"services": {"service": Entry("php.service", N_, SERVICE, slot="service")}},
    order=["imports", "parameters", "services"],
)

EMITTERS = dict((s.name, s) for s in (MANIFEST, CUSTOM_FIELDS, ENTITIES, ADMIN_UI, MCP, FLOW, FLOW_LEGACY,
                                      CMS, CONFIG, SERVICES))
