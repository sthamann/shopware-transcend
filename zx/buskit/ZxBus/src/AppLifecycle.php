<?php declare(strict_types=1);

namespace Zx\Bus;

use Shopware\Core\Framework\Adapter\Cache\CacheClearer;
use Shopware\Core\Framework\App\Event\AppDeletedEvent;
use Shopware\Core\Framework\App\Event\AppInstalledEvent;
use Shopware\Core\Framework\App\Event\AppUpdatedEvent;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;

/**
 * An app that carries bus hooks (Resources/zx-bus.json) is installed, updated or removed: the
 * container is built again on the next request, so that its hooks are where the plugin's code was.
 * Activating and deactivating need no rebuild: the bus asks only active apps (Client::active). Removed
 * without its data, an app's changes to tables of the shop go too (Schema).
 */
final class AppLifecycle implements EventSubscriberInterface
{
    public function __construct(private readonly CacheClearer $clearer, private readonly string $projectDir, private readonly ?Schema $schema = null)
    {
    }

    public static function getSubscribedEvents(): array
    {
        return [AppInstalledEvent::class => 'changed', AppUpdatedEvent::class => 'changed', AppDeletedEvent::class => 'deleted'];
    }

    public function changed(AppInstalledEvent|AppUpdatedEvent $event): void
    {
        $path = rtrim($this->projectDir, '/') . '/' . ltrim((string) $event->getApp()->getPath(), '/');
        if (is_file($path . '/Resources/zx-bus.json')) {
            $this->clearer->clearContainerCache();
        }
    }

    public function deleted(AppDeletedEvent $event): void
    {
        if (!$event->keepUserData()) {
            $this->schema?->drop($event->getAppId()); // the columns and indexes its plugin added to tables of the shop
        }
        $this->clearer->clearContainerCache();
    }
}
