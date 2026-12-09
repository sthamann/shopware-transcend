<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Checkout\Cart\Price\AmountCalculator;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Bus\Bus;
use Zx\Bus\Cart\CartInvariants;
use Zx\Bus\Guard;

/**
 * cart.bundle: cart processors of one app that Shopware runs one right after the other (BusPass::bundle),
 * in one bus call instead of one each. The host runs them in their order and calculates the cart's
 * amount between them, as Shopware's Processor does; the shop checks the result of all of them as it
 * checks one (Guard, dry run, CartInvariants with the types of all of them).
 *
 * When the call does not go through (a host built before bundles, a refusal, the host down), each
 * processor is asked for on its own, as without the bundle: one that is fail-closed decides about
 * the cart for itself, and none is left out.
 */
final class CartBundleHook implements CartProcessorInterface
{
    private const ALLOW = ['*/lineItems/**', '*/errors/**', '*/extensions/**', '*/data/**'];

    /**
     * @param array{app: string, url: string, hook: array<string, mixed>} $bundle
     * @param list<array{app: string, url: string, hook: array<string, mixed>}> $members
     */
    public function __construct(
        private readonly array $bundle,
        private readonly array $members,
        private readonly Bus $bus,
        private readonly CartInvariants $invariants,
        private readonly AmountCalculator $amount
    ) {
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        $given = ['context' => $context, 'behavior' => $behavior];
        if (!empty($this->bundle['hook']['data'])) {
            $given['data'] = $data;
        }
        $types = array_values((array) ($this->bundle['hook']['types'] ?? []));
        $outcome = $this->bus->run($this->bundle, ['original' => $original, 'toCalculate' => $toCalculate], $given,
            Guard::of($this->bundle, self::ALLOW), fn (array $before, array $after): ?string => $this->invariants->check($before, $after, $types));
        if ($outcome->absent) {
            return;
        }
        if ($outcome->ok) {
            foreach ($this->members as $member) {
                if (($member['hook']['failure'] ?? 'closed') === 'closed') {
                    $this->bus->settle($member, $outcome);
                }
            }

            return;
        }
        foreach ($this->members as $i => $member) {
            if ($i > 0) {
                $toCalculate->setPrice($this->amount->calculate($toCalculate->getLineItems()->getPrices(), $toCalculate->getDeliveries()->getShippingCosts(), $context));
            }
            (new CartHook($member, $this->bus, $this->invariants))->process($data, $original, $toCalculate, $context, $behavior);
        }
    }
}
