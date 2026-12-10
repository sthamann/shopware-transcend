<?php declare(strict_types=1);

/**
 * The Magento runtime without Shopware: the fixture module Acme_MinimumOrder (tests/fixtures/magento) on
 * hand-made requests. Run by tests/test_zx.py:  php zx/mgkit/tests/runtime.php <module dir> <mg-config.json>
 * Prints one JSON object of what the module did.
 */

use Zx\Mg\Mg;
use Zx\Mg\Totals;

require __DIR__ . '/../Mg.php';

[$_, $dir, $confFile] = $argv + [null, null, null];
$conf = json_decode((string) file_get_contents($confFile), true);
$settings = [];
Mg::$config = static function (string $path) use (&$settings) { return $settings[$path] ?? null; };
Mg::boot($dir, $conf);

function cart(float $subtotal, string $payment = 'cashondelivery'): array
{
    $methods = [['id' => 'p1', 'code' => 'cashondelivery', 'title' => 'Cash on delivery'], ['id' => 'p2', 'code' => 'banktransfer', 'title' => 'Paid in advance']];

    return [
        'store' => ['id' => 's1', 'code' => 'default', 'currency' => 'EUR', 'decimals' => 2, 'locale' => 'de_DE', 'country' => 'DE'],
        'customer' => ['id' => null, 'loggedIn' => false, 'group' => 'g1'],
        'taxState' => 'gross',
        'payment' => array_values(array_filter($methods, static fn ($m) => $m['code'] === $payment))[0],
        'paymentMethods' => $methods, 'paymentCodes' => ['p1' => 'cashondelivery', 'p2' => 'banktransfer'],
        'shippingMethod' => ['id' => 'm1', 'code' => 'standard_standard', 'carrier' => 'standard', 'method' => 'standard', 'title' => 'Standard'],
        'shippingMethods' => [['id' => 'm1', 'code' => 'standard_standard', 'carrier' => 'standard', 'method' => 'standard', 'title' => 'Standard', 'price' => 4.99]],
        'shipping' => ['country' => 'DE', 'postcode' => '48624', 'city' => 'Schöppingen', 'street' => ['Ebbinghoff 10']],
        'items' => [['id' => 'i1', 'productId' => 'x', 'sku' => 'SW1', 'name' => 'Mug', 'qty' => 1, 'price' => round($subtotal / 1.19, 2),
            'priceInclTax' => $subtotal, 'rowTotal' => round($subtotal / 1.19, 2), 'rowTotalInclTax' => $subtotal, 'taxPercent' => 19, 'taxAmount' => round($subtotal - $subtotal / 1.19, 2), 'type' => 'simple']],
        'totals' => ['subtotal' => round($subtotal / 1.19, 2), 'subtotalInclTax' => $subtotal, 'shipping' => 4.19, 'shippingInclTax' => 4.99, 'tax' => 0, 'discount' => 0, 'grand' => $subtotal + 4.99, 'taxRate' => 19],
    ];
}

$out = [];
// below the minimum (50), surcharge mode: the collector adds the fee and cash on delivery is not offered
Mg::request(cart(20.0));
$out['below'] = Totals::collect();
$out['belowPayments'] = Totals::paymentMethods();
// above it: nothing
Mg::request(cart(80.0));
$out['above'] = Totals::collect();
$out['abovePayments'] = Totals::paymentMethods();
// the shop's settings: block mode stops the order below the minimum; the shop stores the methods by id
$settings = ['acme_minimum_order/general/mode' => 'block', 'acme_minimum_order/general/blocked_payments' => ['p2']];
Mg::request(cart(20.0, 'banktransfer'));
$out['blockPayments'] = Totals::paymentMethods();
try {
    Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class)->dispatch('sales_model_service_quote_submit_before', ['quote' => Mg::quote()]);
    $out['blocked'] = null;
} catch (\Magento\Framework\Exception\LocalizedException $e) {
    $out['blocked'] = $e->getMessage();
}
// a placed order with the surcharge line: the observer notes it on the order
$settings = [];
$r = cart(20.0);
$r['order'] = ['entity_id' => 'o1', 'increment_id' => '10001', 'grand_total' => 29.94, 'zx_items' => [
    ['item_id' => 'a', 'sku' => 'SW1', 'name' => 'Mug', 'qty_ordered' => 1, 'price' => 16.81, 'row_total' => 16.81],
    ['item_id' => 'b', 'sku' => 'acme_surcharge', 'name' => 'Minimum order surcharge', 'qty_ordered' => 1, 'price' => 4.95, 'row_total' => 4.95, 'row_total_incl_tax' => 4.95],
]];
Mg::request($r);
Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class)->dispatch('sales_order_place_after', ['order' => Mg::$order]);
$out['order'] = Mg::$order->zxChanges();
$out['comments'] = Mg::$order->comments;
$out['notes'] = Mg::$notes;
echo json_encode($out, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE), "\n";
