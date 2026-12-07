"""What the app does. One function per endpoint the manifest declares.

server.py has already checked the signature when a function is called.
shop.id and shop.url identify the shop; shop.api calls its Admin API, for example
    shop.api.post("/api/search/product", {"limit": 1})
Raise NotImplementedError for an endpoint that is not written yet: the shop gets a 501
and falls back to its own behaviour where it has one."""


def action_sync_brand(shop, payload):
    r"""A button in the Administration. Return a notification, openModal, openNewTab or reload action.

    Declared by app.action-button:syncBrand."""
    return {"actionType": "notification", "payload": {"status": "success", "message": 'syncBrand received'}}


def module_brand_dashboard(shop, query):
    r"""A page shown inside the Administration. Return its HTML.

    Declared by app.admin-module:brandDashboard."""
    return "<!doctype html><title>brandDashboard</title><h1>brandDashboard</h1>"


def module_main(shop, query):
    r"""A page shown inside the Administration. Return its HTML.

    Declared by app.main-module:main-module."""
    return "<!doctype html><title>main</title><h1>main</h1>"


def module_sdk(shop, query):
    r"""A page shown inside the Administration. Return its HTML.

    Declared by app.base-app-url:base-app-url."""
    return "<!doctype html><title>sdk</title><h1>sdk</h1>"


def webhook_product_written(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:product-written for the event product.written."""
    return None


def webhook_order_placed(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:order-placed for the event checkout.order.placed."""
    return None


def webhook_order_paid(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:order-paid for the event state_enter.order_transaction.state.paid."""
    return None


def webhook_app_deleted(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:app-deleted for the event app.deleted."""
    return None


def payment_pay_brand_pay(shop, payload):
    r"""Start a payment. Return {"redirectUrl": ...} or {"status": "paid"}.

    Declared by app.payment-method:brandPay."""
    raise NotImplementedError("payment_pay_brand_pay")


def payment_finalize_brand_pay(shop, payload):
    r"""The customer came back. Return {"status": "paid"}.

    Declared by app.payment-method:brandPay."""
    raise NotImplementedError("payment_finalize_brand_pay")


def payment_validate_brand_pay(shop, payload):
    r"""Validate before the order exists. Return {"preOrderPayment": {...}}.

    Declared by app.payment-method:brandPay."""
    raise NotImplementedError("payment_validate_brand_pay")


def payment_refund_brand_pay(shop, payload):
    r"""Refund. Return {"status": "completed"}.

    Declared by app.payment-method:brandPay."""
    raise NotImplementedError("payment_refund_brand_pay")


def payment_recurring_brand_pay(shop, payload):
    r"""Charge a subscription. Return {"status": "paid"}.

    Declared by app.payment-method:brandPay."""
    raise NotImplementedError("payment_recurring_brand_pay")


def tax_brand_tax(shop, payload):
    r"""Calculate taxes. Return {"lineItemTaxes": {...}, "deliveryTaxes": {...}, "cartPriceTaxes": [...]}.

    Declared by app.tax-provider:Brand tax."""
    raise NotImplementedError("tax_brand_tax")


def gateway_checkout_checkout(shop, payload):
    r"""Change what checkout offers. Return a list of commands; [] changes nothing.

    Declared by app.gateways:gateways."""
    return []


def gateway_context_context(shop, payload):
    r"""Change the customer's context. Return a list of commands; [] changes nothing.

    Declared by app.gateways:gateways."""
    return []


def gateway_in_app_purchases_in_app_purchases(shop, payload):
    r"""Filter the in-app purchases the shop may use. Return the ones that stay.

    Declared by app.gateways:gateways."""
    return {"purchases": payload.get("purchases", [])}


def flow_action_swag_brand_notify(shop, payload):
    r"""An action of the Flow Builder. Return nothing.

    Declared by app.flow-action:swag.brand.notify."""
    return None


def mcp_tool_find_brand(shop, payload):
    r"""A tool call of an AI agent. Return {"success": True, "data": {...}}.

    Declared by app.mcp-tool:find-brand."""
    return {"success": False, "error": "find-brand is not implemented"}


def mcp_prompt_brand_voice(shop, payload):
    r"""A prompt requested by an AI agent. Return {"success": True, "data": {...}}.

    Declared by app.mcp-prompt:brand-voice."""
    return {"success": False, "error": "brand-voice is not implemented"}


def mcp_resource_brand_stats(shop, payload):
    r"""A resource read by an AI agent. Return {"success": True, "data": {...}}.

    Declared by app.mcp-resource:brand-stats."""
    return {"success": False, "error": "brand-stats is not implemented"}
