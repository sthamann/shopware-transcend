<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\Error\Error;
use Shopware\Core\Checkout\Cart\Error\GenericCartError;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Bus\Bus;
use Zx\Bus\Cart\CartInvariants;
use Zx\Bus\Guard;

/**
 * cart.process: at the plugin processor's priority. The plugin may change both carts (the one being
 * calculated and the one kept between calculations): line items, errors, extensions. CartInvariants
 * checks the result before the shop takes it.
 */
final class CartHook implements CartProcessorInterface
{
    private const ALLOW = ['*/lineItems/**', '*/errors/**', '*/extensions/**', '*/data/**'];

    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus, private readonly CartInvariants $invariants)
    {
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        $given = ['context' => $context, 'behavior' => $behavior];
        if (!empty($this->registration['hook']['data'])) {
            $given['data'] = $data;
        }
        $outcome = $this->bus->run($this->registration, ['original' => $original, 'toCalculate' => $toCalculate], $given,
            Guard::of($this->registration, self::ALLOW), fn (array $before, array $after): ?string => $this->invariants->check($before, $after, array_values((array) ($this->registration['hook']['types'] ?? []))));
        if (!$outcome->ok && !$outcome->absent && ($this->registration['hook']['failure'] ?? 'closed') === 'closed') {
            // The plugin decides about this cart. Without its answer the total may be wrong: no order.
            $toCalculate->addErrors(new GenericCartError('zx-bus-' . md5((string) $this->registration['hook']['service']), 'zx-bus-hook-failed',
                ['app' => $this->registration['app'], 'problem' => $outcome->problem], Error::LEVEL_ERROR, true, false, false));
        }
    }
}
