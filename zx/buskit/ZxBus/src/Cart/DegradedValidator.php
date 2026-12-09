<?php declare(strict_types=1);

namespace Zx\Bus\Cart;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartValidatorInterface;
use Shopware\Core\Checkout\Cart\Error\Error;
use Shopware\Core\Checkout\Cart\Error\ErrorCollection;
use Shopware\Core\Checkout\Cart\Error\GenericCartError;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Bus\Bus;

/**
 * Fail-closed, for every kind of hook: while an app whose hook may not be skipped could not take part
 * (Bus::degraded), carts carry a blocking error, so that no order is placed on what the app would have
 * changed. Pages, listings and the API keep working without the app.
 */
final class DegradedValidator implements CartValidatorInterface
{
    public function __construct(private readonly Bus $bus)
    {
    }

    public function validate(Cart $cart, ErrorCollection $errors, SalesChannelContext $context): void
    {
        foreach ($this->bus->degraded() as $what => $d) {
            $errors->add(new GenericCartError('zx-bus-degraded-' . md5($what), 'zx-bus-app-unavailable',
                ['app' => $d['app'], 'hook' => $what, 'problem' => $d['problem']], Error::LEVEL_ERROR, true, false, false));
        }
    }
}
