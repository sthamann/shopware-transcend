<?php declare(strict_types=1);

namespace Zx\Bus\Cart;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\PercentagePriceDefinition;
use Shopware\Core\Framework\Util\FloatComparator;
use Zx\Bus\Wire\Tree;

/**
 * What a cart must still be after an app changed it. Checked on a dry run, before the shop's cart is
 * touched.
 *
 *   - a product line item is the shop's: added, removed or changed by an app it is not (its payload and
 *     extensions excepted);
 *   - a discount, credit or promotion takes money off, never more than the goods are worth, and a
 *     percentage definition no more than its percentage of all goods;
 *   - the taxes of a line item add up to its price and use rates the goods of the cart have;
 *   - the cart's total stays at or above 0;
 *   - a line item of a type the app brings itself (a surcharge, a fee: `types` of its hook) is the app's
 *     to add, change and remove, as a discount is; it is no good, adds what it costs and takes off no
 *     more than the goods are worth.
 */
class CartInvariants
{
    private const OWNED = [LineItem::DISCOUNT_LINE_ITEM, LineItem::CREDIT_LINE_ITEM_TYPE, LineItem::CUSTOM_LINE_ITEM_TYPE, LineItem::PROMOTION_LINE_ITEM_TYPE];

    /**
     * @param array<string, mixed> $before
     * @param array<string, mixed> $after
     * @param list<string> $own the line item types the app brings
     */
    public function check(array $before, array $after, array $own = []): ?string
    {
        $shop = array_values(array_filter((new \ReflectionClass(LineItem::class))->getConstants(), 'is_string'));
        $own = array_values(array_diff(array_filter($own, 'is_string'), $shop));
        foreach (['toCalculate', 'original'] as $which) {
            $old = $before[$which] ?? null;
            $new = $after[$which] ?? null;
            if (!$old instanceof Cart || !$new instanceof Cart) {
                continue;
            }
            $problem = $this->cart($which, $old, $new, [...self::OWNED, ...$own], $own);
            if ($problem !== null) {
                return $problem;
            }
        }

        return null;
    }

    /** @param list<string> $owned types an app may add @param list<string> $own the app's own types among them */
    private function cart(string $which, Cart $old, Cart $new, array $owned, array $own): ?string
    {
        foreach ($old->getLineItems() as $id => $item) {
            if (\in_array($item->getType(), $owned, true)) {
                continue;
            }
            $now = $new->getLineItems()->get((string) $id);
            if ($now === null) {
                return sprintf('%s: line item %s of type %s was removed', $which, $id, $item->getType());
            }
            if (self::essence($item) !== self::essence($now)) {
                return sprintf('%s: line item %s of type %s was changed', $which, $id, $item->getType());
            }
        }
        // the goods: what the shop sells, not what an app takes off (a discount marked as good included)
        $sold = $new->getLineItems()->filterGoods()->filter(static fn (LineItem $i) => !\in_array($i->getType(), $owned, true));
        $goods = $sold->getPrices()->sum()->getTotalPrice();
        $rates = [];
        foreach ($sold as $item) {
            foreach ($item->getPrice()?->getTaxRules() ?? [] as $rule) {
                $rates[(string) $rule->getTaxRate()] = true;
            }
        }
        foreach ($new->getLineItems() as $id => $item) {
            if ($old->getLineItems()->has((string) $id) && self::essence($old->getLineItems()->get((string) $id)) === self::essence($item)) {
                continue;
            }
            if (!\in_array($item->getType(), $owned, true)) {
                return sprintf('%s: an app may not add line items of type %s (%s)', $which, $item->getType(), $id);
            }
            $mine = \in_array($item->getType(), $own, true);
            if ($mine && $item->isGood()) {
                return sprintf('%s %s of the app\'s own type is marked as a good', $item->getType(), $id);
            }
            $price = $item->getPrice();
            if ($price === null) {
                if ($which === 'toCalculate') {
                    return sprintf('line item %s has no price', $id);
                }
                continue;
            }
            $total = $price->getTotalPrice();
            if ($item->getType() !== LineItem::CUSTOM_LINE_ITEM_TYPE && !$mine && FloatComparator::greaterThan($total, 0.0)) {
                return sprintf('%s %s would add %.2f to the cart', $item->getType(), $id, $total);
            }
            if (FloatComparator::greaterThan(-$total, $goods)) {
                return sprintf('%s takes off %.2f, the goods are worth %.2f', $id, -$total, $goods);
            }
            $definition = $item->getPriceDefinition();
            if ($definition instanceof PercentagePriceDefinition && FloatComparator::greaterThan(abs($total), abs($definition->getPercentage()) / 100 * $goods + 0.01)) {
                return sprintf('%s takes off %.2f, more than %s %% of the goods (%.2f)', $id, -$total, $definition->getPercentage(), $goods);
            }
            $taxes = 0.0;
            foreach ($price->getCalculatedTaxes() as $tax) {
                $taxes += $tax->getPrice();
                if ($rates !== [] && !isset($rates[(string) $tax->getTaxRate()])) {
                    return sprintf('%s uses the tax rate %s, which no good of the cart has', $id, $tax->getTaxRate());
                }
            }
            if ($price->getCalculatedTaxes()->count() > 0 && abs($taxes - $total) > 0.011 * max(1, $price->getCalculatedTaxes()->count())) {
                return sprintf('the taxes of %s are on %.2f, its price is %.2f', $id, $taxes, $total);
            }
        }
        $total = $new->getLineItems()->getPrices()->sum()->getTotalPrice();
        if (FloatComparator::lessThan($total, 0.0)) {
            return sprintf('%s: the cart would end with a negative total (%.2f)', $which, $total);
        }

        return null;
    }

    /** A line item without what an app may change on any item: payload, extensions. */
    private static function essence(LineItem $item): string
    {
        $node = (new Tree())->node($item, []);
        unset($node['p']['payload'], $node['p']['extensions'], $node['id']);

        return (string) json_encode(self::strip($node));
    }

    private static function strip(mixed $node): mixed
    {
        if (!\is_array($node)) {
            return $node;
        }
        unset($node['id']);
        if (isset($node['r'])) {
            return ['r' => true];
        }

        return array_map([self::class, 'strip'], $node);
    }
}
