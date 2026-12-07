# Porting SwagExamplePlugin

The app package holds everything Shopware runs itself. What is listed here is the plugin's PHP
that has to run in this backend instead. `legacy/` holds the original files for reference.

## Event handlers

| Event | Was | Now |
|---|---|---|
| `checkout.order.placed` | `Swag\ExamplePlugin\Subscriber\OrderSubscriber::onOrderPlaced` | `handlers.py` |
| `product.written` | `Swag\ExamplePlugin\Subscriber\OrderSubscriber::onProductWritten` | `handlers.py` |
| `customer.deleted` | `Swag\ExamplePlugin\Subscriber\OrderSubscriber::onCustomerDeleted` | `handlers.py` |
| `app.deleted` | `Swag\ExamplePlugin\SwagExamplePlugin::lifecycle` | `handlers.py` |
| `app.installed` | `Swag\ExamplePlugin\SwagExamplePlugin::lifecycle` | `handlers.py` |

## Scheduled jobs

| Job | Every | Was |
|---|---|---|
| `swag_example.sync` | 3600 s | `Swag\ExamplePlugin\ScheduledTask\SyncTask` |

## Classes

| Class | Kind | What to do |
|---|---|---|
| `Swag\ExamplePlugin\Subscriber\OrderSubscriber` | php.subscriber | Handlers run in the app backend. product.loaded runs at read time; webhooks are asynchronous, so there is no equivalent; ProductPageLoadedEvent: port to an app script in Resources/scripts/product-page-loaded/; swag_bundle.synced is the plugin's own event and stays inside the backend. |
| `Swag\ExamplePlugin\Service\ErpClient` | php.service | Supporting service. Moves to the app backend together with the logic that uses it. |
| `Swag\ExamplePlugin\Service\PriceDecorator` | php.decorator | Decorates Shopware\Core\Content\Product\SalesChannel\Price\ProductPriceCalculator. Apps cannot decorate services. For prices, the product-pricing and cart app script hooks are the closest mechanism. |
| `Swag\ExamplePlugin\Storefront\Controller\BundleController` | php.controller | 2 route(s) in scope storefront. Port to app script endpoints (storefront-*, store-api-*, api-*) or serve them from the app backend. The templates link to 1 of them; a script that answers 501 stands in for each: storefront-swag-bundle-detail. |
| `Swag\ExamplePlugin\ScheduledTask\SyncTask` | php.scheduled-task | Scheduled job. Runs on a scheduler in the app backend. |
| `Swag\ExamplePlugin\ScheduledTask\SyncTaskHandler` | php.task-handler | Scheduled job. Runs on a scheduler in the app backend. |
| `Monolog\Logger` | php.service | Supporting service. Moves to the app backend together with the logic that uses it. |
| `Swag\ExamplePlugin\SwagExamplePlugin` | php.plugin-class | Lifecycle code becomes handlers for app.deleted, app.installed. |
