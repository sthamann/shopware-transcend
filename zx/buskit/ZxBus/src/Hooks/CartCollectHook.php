<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartDataCollectorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * cart.collect: a collector of the plugin that is no processor, at its priority. It reads the cart and
 * puts what the calculation will need into the cart's data or onto the cart (extensions, line items'
 * payload). It decides no price: what it may change does not include one (Guard).
 */
final class CartCollectHook implements CartDataCollectorInterface
{
    private const ALLOW = ['data/**', 'original/extensions/**', 'original/lineItems/**'];

    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus)
    {
    }

    public function collect(CartDataCollection $data, Cart $original, SalesChannelContext $context, CartBehavior $behavior): void
    {
        $this->bus->run($this->registration, ['original' => $original, 'data' => $data], ['context' => $context, 'behavior' => $behavior],
            Guard::of($this->registration, self::ALLOW));
    }
}
