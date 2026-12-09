<?php declare(strict_types=1);

namespace Zx\Bus\Cart;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\Error\Error;
use Shopware\Core\Checkout\Cart\Error\GenericCartError;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Zx\Bus\Client;

/**
 * The place of a plugin's cart processor, taken by a call to the app's host.
 *
 * Sent: the cart at this priority, the cart Shopware keeps between calculations, the customer's context,
 * and the configuration domains the logic graph says the handler reads (so the host does not have to ask
 * for them). Received: a patch. The patch is checked (PatchGuard) and applied; the host's cart is never
 * taken as a whole.
 */
final class BusCartProcessor implements CartProcessorInterface
{
    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(
        private readonly array $registration,
        private readonly Client $client,
        private readonly PatchGuard $guard,
        private readonly SystemConfigService $config,
        private readonly DefinitionInstanceRegistry $definitions
    ) {
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        $hook = $this->registration['hook'];
        $started = hrtime(true);
        $prefetch = ['config' => []];
        foreach ((array) ($hook['prefetch']['config'] ?? []) as $domain) {
            $prefetch['config'][$domain] = $this->config->getDomain((string) $domain, $context->getSalesChannelId(), true);
        }
        $prefetch['entities'] = $this->entities((array) ($hook['callbacks'] ?? []), $original, $toCalculate, $context);
        $payload = [
            'hook' => ['name' => 'cart.process', 'service' => $hook['service'], 'collect' => (bool) ($hook['collect'] ?? false)],
            'salesChannelContext' => $context,
            'cart' => $toCalculate,
            'original' => $original,
            'behavior' => ['permissions' => (array) (json_decode((string) json_encode($behavior), true)['permissions'] ?? []), 'hookAware' => $behavior->hookAware(), 'isRecalculation' => $behavior->isRecalculation()],
            'prefetch' => $prefetch,
        ];
        $prepared = hrtime(true);
        $answer = $this->client->call($this->registration['app'], $this->registration['url'] . '/bus/cart', $payload, (int) ($hook['budgetMs'] ?? 250));
        $called = hrtime(true);

        $problem = $answer['error'];
        $applied = null;
        if ($problem === null) {
            try {
                $applied = $this->guard->apply((array) ($answer['body']['patch'] ?? []), $original, $toCalculate, $context);
            } catch (PatchRefused $e) {
                $problem = 'patch refused: ' . $e->getMessage();
            }
        }
        if ($problem !== null) {
            $this->fail($toCalculate, $problem);
        }
        $this->client->log([
            'hook' => 'cart.process', 'app' => $this->registration['app'], 'service' => $hook['service'],
            'ok' => $problem === null, 'problem' => $problem, 'failure' => $hook['failure'] ?? 'closed',
            'ms' => round(($called - $started) / 1e6 + (hrtime(true) - $called) / 1e6, 3),
            'prepareMs' => round(($prepared - $started) / 1e6, 3), 'callMs' => round($answer['ms'], 3),
            'hostMs' => $answer['body']['ms'] ?? null, 'pluginMs' => $answer['body']['pluginMs'] ?? null,
            'shopCalls' => \count((array) ($answer['body']['shopCalls'] ?? [])), 'fromPrefetch' => $answer['body']['answeredFromPrefetch'] ?? null, 'bytesOut' => $answer['bytesOut'], 'bytesIn' => $answer['bytesIn'],
            'applied' => $applied, 'recalculation' => $behavior->isRecalculation(),
        ]);
    }

    /**
     * Rows the handler will ask the shop for, read here in the shop before the call. Only where the ids
     * are known in advance: the products of the cart. Only the fields the handler's criteria name.
     *
     * @param list<array<string, mixed>> $callbacks
     *
     * @return array<string, array{fields: list<string>, rows: array<string, array<string, mixed>>}>
     */
    private function entities(array $callbacks, Cart $original, Cart $toCalculate, SalesChannelContext $context): array
    {
        $out = [];
        foreach ($callbacks as $callback) {
            $entity = rtrim((string) ($callback['entity'] ?? ''), '?');
            $fields = array_values(array_filter((array) ($callback['fields'] ?? []), 'is_string'));
            if ($entity !== 'product' || $fields === [] || !empty($callback['associations'])) {
                continue;
            }
            $ids = array_values(array_unique(array_filter(array_merge(
                $original->getLineItems()->filterType(LineItem::PRODUCT_LINE_ITEM_TYPE)->getReferenceIds(),
                $toCalculate->getLineItems()->filterType(LineItem::PRODUCT_LINE_ITEM_TYPE)->getReferenceIds()
            ), 'is_string')));
            if ($ids === []) {
                continue;
            }
            $rows = [];
            foreach ($this->definitions->getRepository($entity)->search(new Criteria($ids), $context->getContext())->getEntities() as $id => $row) {
                foreach ($fields as $field) {
                    $rows[$id][$field] = $row->get($field);
                }
            }
            $known = $out[$entity]['fields'] ?? [];
            $out[$entity] = ['fields' => array_values(array_unique(array_merge($known, $fields))), 'rows' => ($out[$entity]['rows'] ?? []) + $rows];
        }

        return $out;
    }

    private function fail(Cart $cart, string $problem): void
    {
        if (($this->registration['hook']['failure'] ?? 'closed') !== 'closed') {
            return;
        }
        // The plugin decided about money here. Without its answer the total may be wrong: no order.
        $cart->addErrors(new GenericCartError('zx-bus-' . md5((string) $this->registration['hook']['service']), 'zx-bus-hook-failed',
            ['app' => $this->registration['app'], 'problem' => $problem], Error::LEVEL_ERROR, true, false, false));
    }
}
