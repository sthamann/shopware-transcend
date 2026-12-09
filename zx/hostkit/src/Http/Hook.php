<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartDataCollectorInterface;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Checkout\Cart\SalesChannel\CartService;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Zx\Host\Host;
use Zx\Host\Refused;
use Zx\Host\Revive;
use Zx\Host\ShopClient;

/**
 * Synchronous hooks: the shop calls the host in the middle of its own work (the ZX bus, see
 * zx/buskit) and waits for the answer.
 *
 * cart.process: the shop is calculating a cart. It sends the cart as it stands at the plugin's priority
 * (`cart`), the cart it keeps between calculations (`original`), the customer's context and what the
 * logic graph said the plugin will read (`prefetch`). The host runs the plugin's own collector and
 * processor on those objects, unchanged, and answers with what they changed: a patch. The shop checks
 * the patch and applies it; it never takes the host's cart as a whole.
 */
final class Hook
{
    /** @param array<string, mixed> $payload */
    public static function cart(ShopClient $shop, array $payload): array
    {
        $started = hrtime(true);
        $hook = (array) ($payload['hook'] ?? []);
        $service = (string) ($hook['service'] ?? '');
        $linker = Host::linker();
        if ($service === '' || !$linker->has($service)) {
            throw new Refused(404, 'The plugin has no service ' . $service . '.');
        }
        $processor = $linker->get($service);
        if (!$processor instanceof CartProcessorInterface) {
            throw new Refused(422, $service . ' is not a cart processor.');
        }

        $context = Revive::object(SalesChannelContext::class, (array) $payload['salesChannelContext']);
        $shop->accessKey = $context->getSalesChannel()->getAccessKey();
        $shop->contextToken = $context->getToken();
        /** @var Cart $toCalculate */
        $toCalculate = Revive::object(Cart::class, (array) $payload['cart']);
        /** @var Cart $original */
        $original = Revive::object(Cart::class, (array) $payload['original']);
        $behavior = new CartBehavior((array) ($payload['behavior']['permissions'] ?? []), (bool) ($payload['behavior']['hookAware'] ?? true),
            (bool) ($payload['behavior']['isRecalculation'] ?? false));
        $cartService = $linker->has(CartService::class) ? $linker->get(CartService::class) : null;
        if ($cartService !== null && method_exists($cartService, 'seed')) {
            $cartService->seed((array) $payload['original']);
        }
        $config = $linker->has(SystemConfigService::class) ? $linker->get(SystemConfigService::class) : null;
        foreach ((array) ($payload['prefetch']['config'] ?? []) as $domain => $values) {
            if ($config !== null && method_exists($config, 'seed')) {
                $config->seed((string) $domain, $context->getSalesChannelId(), (array) $values);
            }
        }

        \Zx\Host\Remote\Prefetched::seed((array) ($payload['prefetch']['entities'] ?? []));
        $answered = \Zx\Host\Remote\Prefetched::$answered;

        $before = ['toCalculate' => self::items($toCalculate), 'original' => self::items($original)];
        $errors = array_keys($toCalculate->getErrors()->getElements());
        $calls = \count($shop->calls);
        $ran = hrtime(true);
        $data = new CartDataCollection();
        if (!empty($hook['collect']) && $processor instanceof CartDataCollectorInterface) {
            $processor->collect($data, $original, $context, $behavior);
        }
        $processor->process($data, $original, $toCalculate, $context, $behavior);
        $pluginMs = (hrtime(true) - $ran) / 1e6;

        $patch = [
            'toCalculate' => self::diff($before['toCalculate'], self::items($toCalculate)),
            'original' => self::diff($before['original'], self::items($original)),
            'errors' => [],
        ];
        foreach ($toCalculate->getErrors() as $key => $error) {
            if (!\in_array($key, $errors, true)) {
                $patch['errors'][] = ['id' => $error->getId(), 'messageKey' => $error->getMessageKey(), 'parameters' => $error->getParameters(),
                    'level' => $error->getLevel(), 'blockOrder' => $error->blockOrder(), 'persistent' => $error->isPersistent(), 'message' => $error->getMessage()];
            }
        }

        return ['patch' => $patch, 'ms' => round((hrtime(true) - $started) / 1e6, 3), 'pluginMs' => round($pluginMs, 3),
            'shopCalls' => \array_slice($shop->calls, $calls), 'answeredFromPrefetch' => \Zx\Host\Remote\Prefetched::$answered - $answered];
    }

    /** @return array<string, array<string, mixed>> line items by id, as plain data */
    private static function items(Cart $cart): array
    {
        $out = [];
        foreach ($cart->getLineItems() as $item) {
            $out[$item->getId()] = json_decode((string) json_encode($item, \JSON_PRESERVE_ZERO_FRACTION), true);
        }

        return $out;
    }

    /**
     * @param array<string, array<string, mixed>> $before
     * @param array<string, array<string, mixed>> $after
     */
    private static function diff(array $before, array $after): array
    {
        $patch = ['add' => [], 'replace' => [], 'remove' => []];
        foreach ($after as $id => $item) {
            if (!isset($before[$id])) {
                $patch['add'][] = $item;
            } elseif ($before[$id] != $item) {
                $patch['replace'][] = $item;
            }
        }
        foreach (array_keys($before) as $id) {
            if (!isset($after[$id])) {
                $patch['remove'][] = (string) $id;
            }
        }

        return $patch;
    }
}
