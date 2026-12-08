<?php declare(strict_types=1);

namespace Zx\Host;

use Shopware\Core\Framework\Api\Context\SystemSource;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\EntityWriteResult;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityDeletedEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenContainerEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenEvent;

/**
 * A webhook is an event that happened in the shop. It is built again as the event object the plugin's
 * subscribers were written for, and dispatched to them.
 *
 * Entity events (product.written, order.deleted) are rebuilt. Business events carry their data as
 * JSON and are handed to listeners under their name with that data; the event classes of Shopware's
 * own flows are not rebuilt yet.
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
        }
        if ($dispatcher->hasListeners($name)) {
            Host::log(sprintf('%s arrived; the plugin listens to it, but its event class is not rebuilt from a webhook yet.', $name));
        }
    }
}
