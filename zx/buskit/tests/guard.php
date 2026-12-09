<?php declare(strict_types=1);

/*
 * PatchGuard against patches it must refuse and patches it must take. Needs Shopware's classes:
 *
 *   php zx/buskit/tests/guard.php /path/to/shopware/vendor/autoload.php
 *
 * Exit code 0 when every case behaves as stated.
 */

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\CalculatedPrice;
use Shopware\Core\Checkout\Cart\Price\Struct\QuantityPriceDefinition;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTax;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTaxCollection;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRule;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRuleCollection;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Bus\Cart\PatchGuard;
use Zx\Bus\Cart\PatchRefused;

require $argv[1] ?? 'vendor/autoload.php';
spl_autoload_register(static function (string $class): void {
    if (str_starts_with($class, 'Zx\\Bus\\')) {
        require __DIR__ . '/../ZxBus/src/' . str_replace('\\', '/', substr($class, 7)) . '.php';
    }
});

function price(float $total, float $rate = 19.0): CalculatedPrice
{
    $tax = round($total - $total / (1 + $rate / 100), 2);

    return new CalculatedPrice($total, $total, new CalculatedTaxCollection([new CalculatedTax($tax, $rate, $total)]), new TaxRuleCollection([new TaxRule($rate)]));
}

function cart(): Cart
{
    $cart = new Cart('t');
    foreach ([['a', 60.0], ['b', 40.0]] as [$id, $total]) {
        $item = new LineItem($id, LineItem::PRODUCT_LINE_ITEM_TYPE, $id, 1);
        $item->setGood(true);
        $item->setPriceDefinition(new QuantityPriceDefinition($total, new TaxRuleCollection([new TaxRule(19)])));
        $item->setPrice(price($total));
        $cart->add($item);
    }

    return $cart;
}

/** @return array<string, mixed> */
function item(string $id, string $type, float $total, ?array $definition = null, float $rate = 19.0): array
{
    $tax = round($total - $total / (1 + $rate / 100), 2);

    return ['id' => $id, 'type' => $type, 'quantity' => 1, 'label' => $id, 'good' => false, 'removable' => false, 'stackable' => false, 'payload' => [],
        'priceDefinition' => $definition, 'price' => ['unitPrice' => $total, 'totalPrice' => $total, 'quantity' => 1,
            'calculatedTaxes' => [['tax' => $tax, 'taxRate' => $rate, 'price' => $total]], 'taxRules' => [['taxRate' => $rate, 'percentage' => 100]]]];
}

$context = (new ReflectionClass(SalesChannelContext::class))->newInstanceWithoutConstructor();
$cases = [
    'a 5 % discount'                     => [true,  ['toCalculate' => ['add' => [item('d', 'discount', -5.0, ['type' => 'percentage', 'percentage' => -5])]]]],
    'a credit of 10'                     => [true,  ['toCalculate' => ['add' => [item('c', 'credit', -10.0, ['type' => 'absolute', 'price' => -10])]]]],
    'an error only'                      => [true,  ['errors' => [['id' => 'e', 'messageKey' => 'k', 'level' => 10, 'blockOrder' => false]]]],
    'a discount that adds money'         => [false, ['toCalculate' => ['add' => [item('d', 'discount', 5.0, ['type' => 'absolute', 'price' => 5])]]]],
    'a product line item'                => [false, ['toCalculate' => ['add' => [item('p', 'product', 1.0)]]]],
    'removing a product'                 => [false, ['toCalculate' => ['remove' => ['a']]]],
    'changing a product'                 => [false, ['toCalculate' => ['replace' => [item('a', 'product', 1.0)]]]],
    'more off than the goods are worth'  => [false, ['toCalculate' => ['add' => [item('d', 'discount', -150.0, ['type' => 'absolute', 'price' => -150])]]]],
    'more than the percentage allows'    => [false, ['toCalculate' => ['add' => [item('d', 'discount', -20.0, ['type' => 'percentage', 'percentage' => -5])]]]],
    'a tax rate the cart does not have'  => [false, ['toCalculate' => ['add' => [item('d', 'discount', -5.0, ['type' => 'percentage', 'percentage' => -5], 7.0)]]]],
    'taxes that do not add up'           => [false, ['toCalculate' => ['add' => [array_replace_recursive(item('d', 'discount', -5.0, ['type' => 'percentage', 'percentage' => -5]), ['price' => ['calculatedTaxes' => [['tax' => -8, 'taxRate' => 19, 'price' => -50]]]])]]]],
    'an unknown price definition'        => [false, ['toCalculate' => ['add' => [item('d', 'discount', -5.0, ['type' => 'currency-price'])]]]],
    'a negative cart, item by item'      => [false, ['toCalculate' => ['add' => [item('d1', 'discount', -60.0, ['type' => 'absolute', 'price' => -60]), item('d2', 'credit', -60.0, ['type' => 'absolute', 'price' => -60])]]]],
];
$failed = 0;
foreach ($cases as $name => [$accepted, $patch]) {
    $cart = cart();
    $before = $cart->getLineItems()->count();
    try {
        (new PatchGuard())->apply($patch, new Cart('o'), $cart, $context);
        $ok = $accepted;
        $note = 'applied, ' . $cart->getLineItems()->count() . ' line items';
    } catch (PatchRefused $e) {
        $ok = !$accepted && $cart->getLineItems()->count() === $before;
        $note = 'refused: ' . $e->getMessage();
    }
    $failed += $ok ? 0 : 1;
    printf("%s %-36s %s\n", $ok ? 'ok  ' : 'FAIL', $name, $note);
}
exit($failed === 0 ? 0 : 1);
