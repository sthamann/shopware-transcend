<?php declare(strict_types=1);

/**
 * Every place of a carried Magento module, once, on sample requests, without Shopware: the totals
 * collectors, the observers of the checkout and the order, the plugins on the payment and shipping
 * methods. Prints one JSON object: what each place returned or which exception ended it, and what the
 * runtime noted (stand-ins called). Run it where the module's code may run (the lab's host container):
 *
 *     php smoke.php <bridge>/magento [settings.json]
 */

use Zx\Mg\Mg;
use Zx\Mg\Totals;

require __DIR__ . '/../Mg.php';
require __DIR__ . '/sample.php';

$dir = rtrim($argv[1] ?? '', '/');
$conf = json_decode((string) file_get_contents($dir . '/mg-config.json'), true);
$settings = isset($argv[2]) ? (array) json_decode((string) file_get_contents($argv[2]), true) : [];
Mg::$config = static function (string $path) use (&$settings) {
    return $settings[$path] ?? null;
};
Mg::boot($dir . '/module', $conf);

function attempt(callable $f): array
{
    try {
        return ['ok' => true, 'result' => $f()];
    } catch (\Throwable $e) {
        return ['ok' => false, 'error' => \get_class($e) . ': ' . $e->getMessage(), 'at' => basename($e->getFile()) . ':' . $e->getLine()];
    }
}

$events = static fn () => Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class);
$out = [];
foreach ([['small', 20.0], ['large', 250.0]] as [$case, $gross]) {
    Mg::request(sample($gross));
    $out[$case]['totals'] = attempt(static fn () => Totals::collect());
    $out[$case]['payment'] = attempt(static fn () => Totals::paymentMethods());
    $out[$case]['shipping'] = attempt(static fn () => Totals::shippingRates());
    $out[$case]['check'] = attempt(static function () use ($events) {
        $events()->dispatch('checkout_submit_before', ['quote' => Mg::quote()]);
        $events()->dispatch('sales_model_service_quote_submit_before', ['quote' => Mg::quote(), 'order' => new \Magento\Sales\Model\Order(['entity_id' => null])]);

        return 'passed';
    });
    $out[$case]['messages'] = Mg::takeMessages();
}
$r = sample(20.0);
$r['order'] = ['entity_id' => 'o1', 'increment_id' => '10001', 'grand_total' => 24.99, 'subtotal' => 16.81, 'customer_email' => 'max@example.com', 'state' => 'new', 'status' => 'pending',
    'zx_items' => [['item_id' => 'a', 'sku' => 'SW10001', 'name' => 'Mug', 'qty_ordered' => 2, 'price' => 8.4, 'row_total' => 16.81, 'product_type' => 'simple']],
    'zx_payment' => $r['payment'], 'zx_shipping' => $r['shipping'], 'zx_billing' => $r['billing']];
Mg::request($r);
$out['order'] = attempt(static function () use ($events) {
    foreach (['sales_model_service_quote_submit_before', 'sales_order_place_before', 'sales_order_place_after', 'sales_order_save_after',
        'sales_model_service_quote_submit_success', 'checkout_submit_all_after', 'sales_order_save_commit_after'] as $e) {
        $events()->dispatch($e, ['order' => Mg::$order, 'quote' => Mg::quote()]);
    }

    return ['data' => Mg::$order->zxChanges(), 'comments' => Mg::$order->comments];
});
$out['notes'] = Mg::$notes;
echo json_encode($out, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_PARTIAL_OUTPUT_ON_ERROR), "\n";
