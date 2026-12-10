<?php declare(strict_types=1);

/** A request of the shop as the bridge makes it (Zx\Mg\Shop), for the tests: a cart of `$gross` in Germany. */
function sample(float $gross, string $country = 'DE', string $payment = 'cashondelivery', bool $loggedIn = false): array
{
    $pay = ['cashondelivery' => 'Cash on delivery', 'banktransfer' => 'Paid in advance', 'checkmo' => 'Invoice'];
    $methods = [];
    foreach ($pay as $code => $title) {
        $methods[] = ['id' => 'id-' . $code, 'code' => $code, 'title' => $title];
    }
    $ships = [['id' => 'id-standard', 'code' => 'standard_standard', 'carrier' => 'standard', 'method' => 'standard', 'title' => 'Standard', 'price' => 4.99],
        ['id' => 'id-express', 'code' => 'express_express', 'carrier' => 'express', 'method' => 'express', 'title' => 'Express', 'price' => 9.99]];
    $net = round($gross / 1.19, 2);

    return [
        'store' => ['id' => 'sc', 'code' => 'default', 'name' => 'Demo', 'currency' => 'EUR', 'symbol' => '€', 'decimals' => 2, 'locale' => 'de_DE', 'country' => 'DE', 'url' => 'http://localhost/'],
        'customer' => ['id' => $loggedIn ? 'c1' : null, 'email' => 'max@example.com', 'firstname' => 'Max', 'lastname' => 'Mustermann', 'loggedIn' => $loggedIn, 'group' => $loggedIn ? '1' : '0'],
        'quoteId' => 'q' . substr(md5((string) $gross), 0, 8),
        'taxState' => 'gross',
        'payment' => ['id' => 'id-' . $payment, 'code' => $payment, 'title' => $pay[$payment]],
        'paymentMethods' => $methods, 'paymentCodes' => array_column($methods, 'code', 'id'),
        'shippingMethod' => $ships[0], 'shippingMethods' => $ships, 'shippingCodes' => array_column($ships, 'code', 'id'),
        'shipping' => ['country' => $country, 'postcode' => '48624', 'city' => 'Schöppingen', 'street' => ['Ebbinghoff 10'], 'firstname' => 'Max', 'lastname' => 'Mustermann'],
        'billing' => ['country' => $country, 'postcode' => '48624', 'city' => 'Schöppingen', 'street' => ['Ebbinghoff 10'], 'firstname' => 'Max', 'lastname' => 'Mustermann'],
        'items' => [['id' => 'i1', 'productId' => 'p1', 'sku' => 'SW10001', 'name' => 'Mug', 'qty' => 2, 'price' => round($net / 2, 2), 'priceInclTax' => round($gross / 2, 2),
            'rowTotal' => $net, 'rowTotalInclTax' => $gross, 'taxPercent' => 19, 'taxAmount' => round($gross - $net, 2), 'weight' => 1.5, 'type' => 'simple', 'attributes' => ['shipping_surcharge' => 1.25, 'color' => 'blue']]],
        'totals' => ['subtotal' => $net, 'subtotalInclTax' => $gross, 'shipping' => 4.19, 'shippingInclTax' => 4.99, 'tax' => round($gross - $net + 0.8, 2), 'discount' => 0, 'grand' => $gross + 4.99, 'taxRate' => 19],
    ];
}
