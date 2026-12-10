<?php declare(strict_types=1);

/**
 * The port contract without Shopware: a bridge plugin's runtimes (port/ports.json), every platform of it,
 * on hand-made requests of the request schema. Run by tests/test_zx.py:
 *
 *   php zx/portkit/tests/ports.php <plugin dir> <settings.json> [request.json]
 *
 * request.json: what to change in every request (merged into it), e.g. {"checkout": {"fields": {...}}}.
 * settings.json: the plugin's configuration by key (as SystemConfigService has it, without "<Plugin>.config.").
 * Prints one JSON object: each place's result for a small cart (below the minimums) and a large one.
 */

require __DIR__ . '/../Port.php';

use Zx\Port\Port;

[$_, $plugin, $settingsFile, $overlayFile] = $argv + [null, null, null, null];
$overlay = $overlayFile !== null ? (array) json_decode((string) file_get_contents($overlayFile), true) : [];
$settings = (array) json_decode((string) file_get_contents((string) $settingsFile), true);
$config = static fn (string $key) => $settings[$key] ?? null;

/** A request of the shop as Zx\Port\Shop makes it: a cart of `$gross` (gross prices) in Germany. */
function request(float $gross, int $qty = 1, string $payment = 'payment_cashpayment'): array
{
    $pay = [['id' => 'p-cash', 'technicalName' => 'payment_cashpayment', 'title' => 'Cash on delivery'],
        ['id' => 'p-pre', 'technicalName' => 'payment_prepayment', 'title' => 'Paid in advance'],
        ['id' => 'p-inv', 'technicalName' => 'payment_invoicepayment', 'title' => 'Invoice']];
    $ship = [['id' => 's-std', 'technicalName' => 'shipping_standard', 'title' => 'Standard', 'price' => 4.99],
        ['id' => 's-exp', 'technicalName' => 'shipping_express', 'title' => 'Express', 'price' => 9.99]];
    $net = round($gross / 1.19, 2);

    return [
        'store' => ['id' => 'sc', 'name' => 'Demo', 'currency' => 'EUR', 'symbol' => '€', 'decimals' => 2, 'locale' => 'de_DE', 'country' => 'DE', 'url' => 'http://localhost/', 'customerGroupId' => 'g-default'],
        'customer' => ['id' => null, 'email' => 'max@example.com', 'firstname' => 'Max', 'lastname' => 'Mustermann', 'loggedIn' => false, 'groupId' => 'g-default', 'groupName' => 'Standard', 'defaultGroup' => true, 'orderCount' => 0, 'attributes' => []],
        'taxState' => 'gross',
        'payment' => array_values(array_filter($pay, static fn ($m) => $m['technicalName'] === $payment))[0],
        'shippingMethod' => $ship[0], 'paymentMethods' => $pay, 'shippingMethods' => $ship, 'countries' => ['c-de' => 'DE', 'c-at' => 'AT'],
        'shipping' => ['country' => 'DE', 'postcode' => (getenv('ZX_PORT_POSTCODE') ?: '48624'), 'city' => 'Schöppingen', 'street' => ['Ebbinghoff 10'], 'firstname' => 'Max', 'lastname' => 'Mustermann'],
        'billing' => ['country' => 'DE', 'postcode' => '48624', 'city' => 'Schöppingen', 'street' => ['Ebbinghoff 10'], 'firstname' => 'Max', 'lastname' => 'Mustermann'],
        'cartId' => 'cart-' . $qty . '-' . $gross,
        'items' => [['id' => 'i1', 'type' => 'product', 'productId' => 'p1', 'parentId' => null, 'sku' => 'SW10001', 'name' => 'Mug', 'qty' => $qty,
            'price' => round($net / $qty, 4), 'priceInclTax' => round($gross / $qty, 4), 'rowTotal' => $net, 'rowTotalInclTax' => $gross, 'taxPercent' => 19.0,
            'taxAmount' => round($gross - $net, 2), 'listPrice' => null, 'weight' => 0.5, 'stock' => 100, 'freeShipping' => false, 'virtual' => false, 'bundle' => false,
            'categories' => ['cat-1'], 'tags' => [], 'minPurchase' => 1, 'maxPurchase' => null, 'purchaseSteps' => 1, 'attributes' => ['color' => 'blue']]],
        'lines' => [],
        'totals' => ['subtotal' => $net, 'subtotalInclTax' => $gross, 'discount' => 0.0, 'shipping' => 4.19, 'shippingInclTax' => 4.99, 'shippingTax' => 0.8,
            'tax' => round($gross - $net + 0.8, 2), 'taxes' => ['19' => round($gross - $net, 2)], 'grand' => $gross + 4.99, 'taxRate' => 19.0],
        'coupons' => [],
        'checkout' => ['comment' => 'Please ring twice.', 'fields' => []],
    ];
}

/** The placed order of a cart and the lines the ports added to it. */
function placed(array $r, array $lines): array
{
    $all = [];
    foreach ($r['items'] as $i) {
        $all[] = ['id' => $i['id'], 'type' => 'product', 'productId' => $i['productId'], 'sku' => $i['sku'], 'name' => $i['name'], 'qty' => $i['qty'],
            'price' => $i['price'], 'priceInclTax' => $i['priceInclTax'], 'rowTotal' => $i['rowTotal'], 'rowTotalInclTax' => $i['rowTotalInclTax'],
            'taxAmount' => $i['taxAmount'], 'good' => true, 'port' => null, 'code' => null];
    }
    foreach ($lines as $n => $l) {
        $all[] = ['id' => 'l' . $n, 'type' => 'zx-port', 'productId' => null, 'sku' => $l['code'], 'name' => $l['label'], 'qty' => 1, 'price' => $l['amount'],
            'priceInclTax' => $l['amount'], 'rowTotal' => $l['amount'], 'rowTotalInclTax' => $l['amount'], 'taxAmount' => 0.0, 'good' => false, 'port' => $l['port'], 'code' => $l['code'], 'gift' => \is_array($l['gift'] ?? null)];
    }
    $total = array_sum(array_column($all, 'rowTotalInclTax')) + 4.99;
    $r['lines'] = array_values(array_filter($all, static fn ($l) => !$l['good']));
    $r['order'] = ['id' => 'o-' . substr(md5(json_encode($all)), 0, 8), 'number' => '10001', 'createdAt' => '2026-12-10 10:00:00', 'state' => 'open',
        'comment' => $r['checkout']['comment'], 'deepLinkCode' => 'dl', 'customFields' => [], 'amountNet' => round($total / 1.19, 2), 'amountTotal' => $total,
        'positionPrice' => array_sum(array_column($all, 'rowTotalInclTax')), 'shippingTotal' => 4.99, 'lines' => $all];

    return $r;
}

$out = ['platforms' => []];
foreach (Port::platforms($plugin . '/port', $config) as $platform) {
    $out['platforms'][] = $platform::class;
}
foreach (['small' => request(30.0), 'large' => request(120.0, 12)] as $case => $r) {
    $r = array_replace_recursive($r, $overlay);
    $lines = [];
    $messages = [];
    $payments = null;
    $shipping = null;
    foreach (Port::platforms($plugin . '/port', $config) as $platform) {
        $cart = $platform->cart($r);
        $lines = array_merge($lines, $cart['lines']);
        $check = $platform->check($r);
        $messages = array_merge($messages, $cart['messages'], $check['messages']);
        // what every platform leaves: the shop blocks a method any of them removed
        $payments = $check['payments'] === null ? $payments : ($payments === null ? $check['payments'] : array_values(array_intersect($payments, $check['payments'])));
        $shipping = $check['shipping'] === null ? $shipping : ($shipping === null ? $check['shipping'] : array_values(array_intersect($shipping, $check['shipping'])));
    }
    $ports = [];
    foreach (Port::platforms($plugin . '/port', $config) as $platform) {
        $ports += $platform->order(placed($r, $lines))['ports'];
    }
    $limits = null;
    foreach (Port::platforms($plugin . '/port', $config) as $platform) {
        $limits = $platform->product($r, $r['items'][0]) ?? $limits;
    }
    $out[$case] = ['lines' => $lines, 'messages' => $messages, 'payments' => $payments, 'shipping' => $shipping, 'order' => $ports, 'product' => $limits];
}
$out['notes'] = Port::$notes;
echo json_encode($out, JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE), "\n";
