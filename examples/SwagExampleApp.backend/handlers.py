"""What the app does. One function per endpoint the manifest declares.

server.py has already checked the signature when a function is called.
shop.id and shop.url identify the shop; shop.api calls its Admin API, for example
    shop.api.post("/api/search/product", {"limit": 1})
Raise NotImplementedError for an endpoint that is not written yet: the shop gets a 501
and falls back to its own behaviour where it has one."""


def action_sync_product(shop, payload):
    r"""A button in the Administration. Return a notification, openModal, openNewTab or reload action.

    Declared by app.action-button:syncProduct."""
    return {"actionType": "notification", "payload": {"status": "success", "message": 'syncProduct received'}}


def module_example_module(shop, query):
    r"""A page shown inside the Administration. Return its HTML.

    Declared by app.admin-module:exampleModule."""
    return "<!doctype html><title>exampleModule</title><h1>exampleModule</h1>"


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


def webhook_customer_written(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:customer-written for the event customer.written."""
    return None


def payment_pay_example_pay(shop, payload):
    r"""Start a payment. Return {"redirectUrl": ...} or {"status": "paid"}.

    Declared by app.payment-method:examplePay."""
    raise NotImplementedError("payment_pay_example_pay")


def payment_finalize_example_pay(shop, payload):
    r"""The customer came back. Return {"status": "paid"}.

    Declared by app.payment-method:examplePay."""
    raise NotImplementedError("payment_finalize_example_pay")


def tax_example_tax(shop, payload):
    r"""Calculate taxes. Return {"lineItemTaxes": {...}, "deliveryTaxes": {...}, "cartPriceTaxes": [...]}.

    Declared by app.tax-provider:Example tax."""
    raise NotImplementedError("tax_example_tax")


def gateway_checkout_checkout(shop, payload):
    r"""Change what checkout offers. Return a list of commands; [] changes nothing.

    Declared by app.gateways:gateways."""
    return []


def flow_action_slackmessage(shop, payload):
    r"""An action of the Flow Builder. Return nothing.

    Declared by app.flow-action:slackmessage."""
    return None
