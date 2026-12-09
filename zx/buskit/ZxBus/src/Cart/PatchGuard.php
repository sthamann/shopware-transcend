<?php declare(strict_types=1);

namespace Zx\Bus\Cart;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\Error\Error;
use Shopware\Core\Checkout\Cart\Error\GenericCartError;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\AbsolutePriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\CalculatedPrice;
use Shopware\Core\Checkout\Cart\Price\Struct\PercentagePriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\PriceDefinitionInterface;
use Shopware\Core\Checkout\Cart\Price\Struct\QuantityPriceDefinition;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTax;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTaxCollection;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRule;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRuleCollection;
use Shopware\Core\Framework\Util\FloatComparator;
use Shopware\Core\System\SalesChannel\SalesChannelContext;

/**
 * Checks a patch from an app's host before the cart takes it, and applies it.
 *
 * The shop stays in charge of the cart. A host may propose line items that are not goods (discounts,
 * credits, custom lines), remove such items, and add errors. What it may not do:
 *
 *   - add, change or remove a product line item: stock, prices and taxes of goods are the shop's
 *   - make a discount, credit or promotion that adds money (total above 0)
 *   - take off more than the goods are worth, or more than a percentage definition allows on all goods
 *   - send taxes that do not add up to the price, or tax rates the cart does not have
 *   - leave the cart with a negative total
 *
 * Every rule is checked before anything is applied: a refused patch changes nothing.
 */
class PatchGuard
{
    private const OWNED_TYPES = [LineItem::DISCOUNT_LINE_ITEM, LineItem::CREDIT_LINE_ITEM_TYPE, LineItem::CUSTOM_LINE_ITEM_TYPE, LineItem::PROMOTION_LINE_ITEM_TYPE];

    /**
     * @param array<string, mixed> $patch
     *
     * @return array{add: int, replace: int, remove: int, errors: int} what was applied
     */
    public function apply(array $patch, Cart $original, Cart $toCalculate, SalesChannelContext $context): array
    {
        $goods = $toCalculate->getLineItems()->filterGoods()->getPrices()->sum()->getTotalPrice();
        $rates = [];
        foreach ($toCalculate->getLineItems()->filterGoods() as $item) {
            foreach ($item->getPrice()?->getTaxRules() ?? [] as $rule) {
                $rates[(string) $rule->getTaxRate()] = true;
            }
        }
        $plan = [];
        foreach (['toCalculate' => $toCalculate, 'original' => $original] as $which => $cart) {
            $part = (array) ($patch[$which] ?? []);
            foreach ((array) ($part['remove'] ?? []) as $id) {
                $existing = $cart->getLineItems()->get((string) $id);
                if ($existing !== null && !\in_array($existing->getType(), self::OWNED_TYPES, true)) {
                    throw new PatchRefused(sprintf('%s: line item %s of type %s may not be removed by an app', $which, $id, $existing->getType()));
                }
                $plan[] = [$cart, 'remove', (string) $id];
            }
            foreach (['add', 'replace'] as $op) {
                foreach ((array) ($part[$op] ?? []) as $data) {
                    $item = $this->lineItem((array) $data);
                    $this->check($item, $goods, $rates, $which);
                    if ($op === 'replace') {
                        $existing = $cart->getLineItems()->get($item->getId());
                        if ($existing !== null && !\in_array($existing->getType(), self::OWNED_TYPES, true)) {
                            throw new PatchRefused(sprintf('%s: line item %s of type %s may not be changed by an app', $which, $item->getId(), $existing->getType()));
                        }
                    }
                    $plan[] = [$cart, $op, $item];
                }
            }
        }
        // the total after the patch, on the cart being calculated
        $total = $toCalculate->getLineItems()->getPrices()->sum()->getTotalPrice();
        foreach ($plan as [$cart, $op, $x]) {
            if ($cart !== $toCalculate) {
                continue;
            }
            $before = $op === 'remove' ? $toCalculate->getLineItems()->get($x) : ($op === 'replace' ? $toCalculate->getLineItems()->get($x->getId()) : null);
            $total -= $before?->getPrice()?->getTotalPrice() ?? 0.0;
            $total += $op === 'remove' ? 0.0 : ($x->getPrice()?->getTotalPrice() ?? 0.0);
        }
        if (FloatComparator::lessThan($total, 0.0)) {
            throw new PatchRefused(sprintf('the cart would end with a negative total (%.2f)', $total));
        }

        $applied = ['add' => 0, 'replace' => 0, 'remove' => 0, 'errors' => 0];
        foreach ($plan as [$cart, $op, $x]) {
            if ($op === 'remove') {
                $cart->getLineItems()->remove($x);
            } elseif ($op === 'replace') {
                $cart->getLineItems()->remove($x->getId());
                $cart->getLineItems()->add($x);
            } else {
                $cart->getLineItems()->add($x);
            }
            ++$applied[$op];
        }
        foreach ((array) ($patch['errors'] ?? []) as $error) {
            $toCalculate->addErrors(new GenericCartError((string) ($error['id'] ?? 'zx-bus'), (string) ($error['messageKey'] ?? 'zx-bus-error'),
                (array) ($error['parameters'] ?? []), (int) ($error['level'] ?? Error::LEVEL_WARNING), (bool) ($error['blockOrder'] ?? false),
                (bool) ($error['persistent'] ?? false), false));
            ++$applied['errors'];
        }

        return $applied;
    }

    /** @param array<string, bool> $rates */
    private function check(LineItem $item, float $goods, array $rates, string $which): void
    {
        if (!\in_array($item->getType(), self::OWNED_TYPES, true)) {
            throw new PatchRefused(sprintf('%s: an app may not add or change line items of type %s', $which, $item->getType()));
        }
        $price = $item->getPrice();
        if ($price === null) {
            if ($which === 'toCalculate') {
                throw new PatchRefused(sprintf('line item %s has no price', $item->getId()));
            }

            return;
        }
        $total = $price->getTotalPrice();
        if ($item->getType() !== LineItem::CUSTOM_LINE_ITEM_TYPE && FloatComparator::greaterThan($total, 0.0)) {
            throw new PatchRefused(sprintf('%s %s would add %.2f to the cart', $item->getType(), $item->getId(), $total));
        }
        if (FloatComparator::greaterThan(-$total, $goods)) {
            throw new PatchRefused(sprintf('%s takes off %.2f, the goods are worth %.2f', $item->getId(), -$total, $goods));
        }
        $definition = $item->getPriceDefinition();
        if ($definition instanceof PercentagePriceDefinition
            && FloatComparator::greaterThan(abs($total), abs($definition->getPercentage()) / 100 * $goods + 0.01)) {
            throw new PatchRefused(sprintf('%s takes off %.2f, more than %s %% of the goods (%.2f)', $item->getId(), -$total, $definition->getPercentage(), $goods));
        }
        $taxes = 0.0;
        foreach ($price->getCalculatedTaxes() as $tax) {
            $taxes += $tax->getPrice();
            if ($rates !== [] && !isset($rates[(string) $tax->getTaxRate()])) {
                throw new PatchRefused(sprintf('%s uses the tax rate %s, which no good of the cart has', $item->getId(), $tax->getTaxRate()));
            }
        }
        if ($price->getCalculatedTaxes()->count() > 0 && abs($taxes - $total) > 0.011 * max(1, $price->getCalculatedTaxes()->count())) {
            throw new PatchRefused(sprintf('the taxes of %s are on %.2f, its price is %.2f', $item->getId(), $taxes, $total));
        }
    }

    /** A line item from the JSON Shopware wrote for it. @param array<string, mixed> $d */
    private function lineItem(array $d): LineItem
    {
        if (!isset($d['id'], $d['type'])) {
            throw new PatchRefused('a line item without id or type');
        }
        $item = new LineItem((string) $d['id'], (string) $d['type'], isset($d['referencedId']) ? (string) $d['referencedId'] : null, max(1, (int) ($d['quantity'] ?? 1)));
        $item->setLabel(isset($d['label']) ? (string) $d['label'] : null);
        $item->setDescription(isset($d['description']) ? (string) $d['description'] : null);
        $item->setGood((bool) ($d['good'] ?? false));
        $item->setRemovable((bool) ($d['removable'] ?? false));
        $item->setStackable((bool) ($d['stackable'] ?? false));
        $item->setPayload(\is_array($d['payload'] ?? null) ? $d['payload'] : []);
        if (\is_array($d['priceDefinition'] ?? null)) {
            $item->setPriceDefinition($this->definition($d['priceDefinition']));
        }
        if (\is_array($d['price'] ?? null)) {
            $item->setPrice($this->price($d['price']));
        }

        return $item;
    }

    /** @param array<string, mixed> $d */
    private function definition(array $d): ?PriceDefinitionInterface
    {
        // a filter rule does not travel; the guard checks percentages against all goods
        return match ($d['type'] ?? null) {
            'percentage' => new PercentagePriceDefinition((float) $d['percentage']),
            'absolute' => new AbsolutePriceDefinition((float) $d['price']),
            'quantity' => new QuantityPriceDefinition((float) $d['price'], $this->rules((array) ($d['taxRules'] ?? [])), (int) ($d['quantity'] ?? 1)),
            default => throw new PatchRefused('price definition of type ' . ($d['type'] ?? '?') . ' is not taken from apps yet'),
        };
    }

    /** @param array<string, mixed> $d */
    private function price(array $d): CalculatedPrice
    {
        $taxes = new CalculatedTaxCollection();
        foreach ((array) ($d['calculatedTaxes'] ?? []) as $t) {
            $taxes->add(new CalculatedTax((float) $t['tax'], (float) $t['taxRate'], (float) $t['price']));
        }

        return new CalculatedPrice((float) $d['unitPrice'], (float) $d['totalPrice'], $taxes, $this->rules((array) ($d['taxRules'] ?? [])), (int) ($d['quantity'] ?? 1));
    }

    /** @param list<array<string, mixed>> $rules */
    private function rules(array $rules): TaxRuleCollection
    {
        $out = new TaxRuleCollection();
        foreach ($rules as $r) {
            $out->add(new TaxRule((float) $r['taxRate'], (float) ($r['percentage'] ?? 100)));
        }

        return $out;
    }
}
