<?php declare(strict_types=1);

namespace Zx\Host;

use Shopware\Core\Framework\Api\Context\SystemSource;
use Shopware\Core\Defaults;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\EntityWriteResult;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityDeletedEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenContainerEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenEvent;

/**
 * A webhook is an event that happened in the shop. It is built again as the event object the plugin's
 * subscribers were written for, and dispatched to them.
 *
 * Entity events (product.written, order.deleted) are rebuilt. A placed order (checkout.order.placed) is
 * rebuilt with the order as the shop has it now, read through the Admin API with its associations. A sent
 * mail is replayed from the shop's log (see Mails). The event classes of Shopware's other flows are not
 * rebuilt yet.
 */
final class Events
{
    /** @param array<string, mixed> $payload */
    public static function webhook(ShopClient $shop, array $payload): void
    {
        $name = (string) ($payload['data']['event'] ?? '');
        $data = $payload['data']['payload'] ?? [];
        $dispatcher = Host::linker()->get('event_dispatcher');
        $context = new Context(new SystemSource());
        if (preg_match('/^([a-z0-9_]+)\.(written|deleted)$/', $name, $m) && \is_array($data)) {
            $results = [];
            foreach ($data as $row) {
                $operation = $m[2] === 'deleted' ? EntityWriteResult::OPERATION_DELETE : (($row['operation'] ?? 'update') === 'insert' ? EntityWriteResult::OPERATION_INSERT : EntityWriteResult::OPERATION_UPDATE);
                $fields = array_fill_keys((array) ($row['updatedFields'] ?? []), null);
                $results[] = new EntityWriteResult($row['primaryKey'] ?? '', $fields + (\is_string($row['primaryKey'] ?? null) ? ['id' => $row['primaryKey']] : []), $m[1], $operation);
            }
            $event = $m[2] === 'deleted' ? new EntityDeletedEvent($m[1], $results, $context) : new EntityWrittenEvent($m[1], $results, $context);
            $dispatcher->dispatch($event, $name);
            $container = $m[2] === 'deleted'
                ? EntityWrittenContainerEvent::createWithDeletedEvents([$m[1] => $results], $context, [])
                : EntityWrittenContainerEvent::createWithWrittenEvents([$m[1] => $results], $context, []);
            $dispatcher->dispatch($container);

            return;
        }
        if (\in_array($name, ['app.installed', 'app.updated', 'app.activated'], true)) {
            Remote\SchemaLink::forget($shop->id);
            if ($name !== 'app.installed' && Remote\Replica::configured()) {
                // as Shopware runs a plugin's migrations when it is installed or updated: the plugin's
                // tables here, its rows, columns and indexes in the shop (the app is active by now)
                $connection = Host::linker()->get(\Doctrine\DBAL\Connection::class);
                if ($connection instanceof Remote\Replica) {
                    $connection->ready();
                }
            }

            return;
        }
        if ($name === 'mail.sent' && Mails::wanted()) {
            // The webhook carries no contents; the shop's log does (see Mails). The shop writes its log when
            // its request is over, and it may be waiting for this answer: so the reading comes after it.
            Host::later(static function () use ($shop): void {
                Host::enter($shop);          // a process that serves many requests has left the shop by then
                $count = Mails::replay($shop, 5);
                Host::dev() && Host::log(sprintf('mail.sent arrived; %d mail(s) replayed.', $count));
            });

            return;
        }
        if ($name === 'checkout.order.placed' && \is_array($data)
            && ($dispatcher->hasListeners($name) || $dispatcher->hasListeners(\Shopware\Core\Checkout\Cart\Event\CheckoutOrderPlacedEvent::class))) {
            $event = self::orderPlaced((array) ($data['order'] ?? []), $context);
            if ($event !== null) {
                $dispatcher->dispatch($event, \Shopware\Core\Checkout\Cart\Event\CheckoutOrderPlacedEvent::class);
                if ($dispatcher->hasListeners($name)) {
                    $dispatcher->dispatch($event, $name);
                }
            }

            return;
        }
        if ($dispatcher->hasListeners($name)) {
            Host::log(sprintf('%s arrived; the plugin listens to it, but its event class is not rebuilt from a webhook yet.', $name));
        }
    }

    /**
     * The placed order, read again from the shop with what a subscriber of the event reads (lines, customer,
     * addresses, deliveries, transactions), and a sales channel context of its sales channel: its Context,
     * sales channel and currency. (The customer's full context of the checkout is not in a webhook.)
     *
     * @param array<string, mixed> $order the order as the webhook carries it
     */
    private static function orderPlaced(array $order, Context $context): ?\Shopware\Core\Checkout\Cart\Event\CheckoutOrderPlacedEvent
    {
        $id = (string) ($order['id'] ?? $order['_uniqueIdentifier'] ?? '');
        $salesChannelId = (string) ($order['salesChannelId'] ?? '');
        if ($id === '' || $salesChannelId === '') {
            return null;
        }
        $criteria = new \Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria([$id]);
        foreach (['lineItems', 'orderCustomer', 'currency', 'language.locale', 'billingAddress.country', 'deliveries.shippingOrderAddress.country',
            'deliveries.shippingMethod', 'transactions.paymentMethod', 'stateMachineState', 'salesChannel'] as $association) {
            $criteria->addAssociation($association);
        }
        $entity = Host::linker()->get('order.repository')->search($criteria, $context)->first();
        if (!$entity instanceof \Shopware\Core\Checkout\Order\OrderEntity) {
            Host::log(sprintf('checkout.order.placed arrived for order %s, which the shop does not give the app.', $id));

            return null;
        }
        $channel = $entity->getSalesChannel() ?? (new \Shopware\Core\System\SalesChannel\SalesChannelEntity());
        $channel->setId($salesChannelId);
        $source = new \Shopware\Core\Framework\Api\Context\SalesChannelApiSource($salesChannelId);
        $own = new Context($source, [], $entity->getCurrencyId(), [$entity->getLanguageId(), Defaults::LANGUAGE_SYSTEM], Defaults::LIVE_VERSION,
            $entity->getCurrencyFactor(), true, $entity->getTaxStatus() ?? 'gross');
        $sales = (new \ReflectionClass(\Shopware\Core\System\SalesChannel\SalesChannelContext::class))->newInstanceWithoutConstructor();
        $fill = \Closure::bind(static function (object $o, array $values): void {
            foreach ($values as $k => $v) {
                $o->$k = $v;
            }
        }, null, \Shopware\Core\System\SalesChannel\SalesChannelContext::class);
        $fill($sales, array_filter(['context' => $own, 'salesChannel' => $channel, 'currency' => $entity->getCurrency(),
            'token' => ''], static fn ($v) => $v !== null));

        return new \Shopware\Core\Checkout\Cart\Event\CheckoutOrderPlacedEvent($sales, $entity);
    }
}
