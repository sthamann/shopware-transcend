<?php declare(strict_types=1);

namespace Zx\Trace;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartDataCollectorInterface;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\System\SalesChannel\SalesChannelContext;

/** Stands in for a traced plugin's cart processor or collector and records each call. */
final class TracingCartProcessor implements CartProcessorInterface, CartDataCollectorInterface
{
    public function __construct(private readonly object $inner, private readonly string $class)
    {
    }

    public function collect(CartDataCollection $data, Cart $original, SalesChannelContext $context, CartBehavior $behavior): void
    {
        if (!$this->inner instanceof CartDataCollectorInterface) {
            return;
        }
        $keys = array_keys($data->getElements());
        Recorder::enter($this->class . '::collect', 'cart.collect');
        try {
            $this->inner->collect($data, $original, $context, $behavior);
        } catch (\Throwable $e) {
            Recorder::leave([], $e);
            throw $e;
        }
        foreach (array_diff(array_keys($data->getElements()), $keys) as $key) {
            Recorder::write(['what' => 'cart-data', 'key' => (string) $key]);
        }
        Recorder::leave(['lineItems' => $original->getLineItems()->count()]);
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        if (!$this->inner instanceof CartProcessorInterface) {
            return;
        }
        $before = self::items($toCalculate);
        $errors = $toCalculate->getErrors()->count();
        Recorder::enter($this->class . '::process', 'cart.process');
        try {
            $this->inner->process($data, $original, $toCalculate, $context, $behavior);
        } catch (\Throwable $e) {
            Recorder::leave([], $e);
            throw $e;
        }
        $after = self::items($toCalculate);
        foreach (array_diff_key($after, $before) as $id => $item) {
            Recorder::write(['what' => 'cart', 'op' => 'add', 'lineItemType' => $item['type'], 'priceDefinition' => $item['definition'], 'total' => $item['total']]);
        }
        foreach (array_diff_key($before, $after) as $id => $item) {
            Recorder::write(['what' => 'cart', 'op' => 'remove', 'lineItemType' => $item['type']]);
        }
        foreach (array_intersect_key($after, $before) as $id => $item) {
            if ($item['total'] !== $before[$id]['total'] || $item['quantity'] !== $before[$id]['quantity']) {
                Recorder::write(['what' => 'cart', 'op' => 'change', 'lineItemType' => $item['type']]);
            }
        }
        if ($toCalculate->getErrors()->count() !== $errors) {
            Recorder::write(['what' => 'cart', 'op' => 'addErrors']);
        }
        Recorder::leave(['lineItems' => \count($after), 'goodsTotal' => $toCalculate->getLineItems()->filterGoods()->getPrices()->sum()->getTotalPrice()]);
    }

    /** @return array<string, array{type: string, definition: ?string, total: ?float, quantity: int}> */
    private static function items(Cart $cart): array
    {
        $out = [];
        foreach ($cart->getLineItems() as $item) {
            /** @var LineItem $item */
            $definition = $item->getPriceDefinition();
            $out[$item->getId()] = ['type' => (string) $item->getType(), 'definition' => $definition ? (new \ReflectionClass($definition))->getShortName() : null,
                'total' => $item->getPrice()?->getTotalPrice(), 'quantity' => $item->getQuantity()];
        }

        return $out;
    }
}
