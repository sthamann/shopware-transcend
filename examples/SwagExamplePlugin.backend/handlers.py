"""What the app does. One function per endpoint the manifest declares.

server.py has already checked the signature when a function is called.
shop.id and shop.url identify the shop; shop.api calls its Admin API, for example
    shop.api.post("/api/search/product", {"limit": 1})

Each function starts with the answer that changes nothing in the shop, where Shopware has one
(taxes, gateways, payment validation). A payment starts with a message, which the shop shows as a
failed payment. Raise NotImplementedError to answer 501 instead: a shop in production then logs it
and goes on where it can, a shop in development mode stops with the error."""


def module_swag_bundle(shop, query):
    r"""A page shown inside the Administration. Return its HTML.

    Declared by app.admin-module:swag-bundle."""
    return "<!doctype html><title>swag-bundle</title><h1>swag-bundle</h1>"


def webhook_checkout_order_placed(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:checkout-order-placed for the event checkout.order.placed.
    Takes over Swag\ExamplePlugin\Subscriber\OrderSubscriber::onOrderPlaced (priority 100)."""
    return None


def webhook_product_written(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:product-written for the event product.written.
    Takes over Swag\ExamplePlugin\Subscriber\OrderSubscriber::onProductWritten."""
    return None


def webhook_customer_deleted(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:customer-deleted for the event customer.deleted.
    Takes over Swag\ExamplePlugin\Subscriber\OrderSubscriber::onCustomerDeleted."""
    return None


def webhook_app_deleted(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:app-deleted for the event app.deleted.
    Takes over Swag\ExamplePlugin\SwagExamplePlugin::lifecycle."""
    return None


def webhook_app_installed(shop, payload):
    r"""An event of the shop. Return nothing.

    Declared by app.webhook:app-installed for the event app.installed.
    Takes over Swag\ExamplePlugin\SwagExamplePlugin::lifecycle."""
    return None


def job_swag_example_sync(shops):
    r"""Scheduled job, every 3600 seconds. Takes over Swag\ExamplePlugin\ScheduledTask\SyncTask.

    `shops` are the registered shops."""
    return None
