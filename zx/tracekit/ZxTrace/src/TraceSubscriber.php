<?php declare(strict_types=1);

namespace Zx\Trace;

use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityLoadedEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntitySearchedEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenContainerEvent;
use Symfony\Component\Console\ConsoleEvents;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpKernel\KernelEvents;
use Symfony\Contracts\EventDispatcher\EventDispatcherInterface;

/**
 * Wraps every listener of a traced plugin once per process, so that each call becomes a frame, and
 * records the entity reads and writes that happen while a frame runs.
 */
final class TraceSubscriber implements EventSubscriberInterface
{
    private static bool $wrapped = false;

    public function __construct(private readonly EventDispatcherInterface $dispatcher, string $logs)
    {
        Recorder::$file = rtrim($logs, '/') . '/zx-trace.jsonl';
    }

    public static function getSubscribedEvents(): array
    {
        return [
            KernelEvents::REQUEST => ['wrap', 4096],
            ConsoleEvents::COMMAND => ['wrap', 4096],
            EntitySearchedEvent::class => ['searched', 4096],
            EntityWrittenContainerEvent::class => ['written', -4096],
        ];
    }

    public function wrap(): void
    {
        if (self::$wrapped || Recorder::namespaces() === []) {
            return;
        }
        self::$wrapped = true;
        foreach ($this->dispatcher->getListeners() as $event => $listeners) {
            foreach ($listeners as $listener) {
                $target = \is_array($listener) ? $listener[0] : $listener;
                if (!\is_object($target) || $target instanceof \Closure || !Recorder::traced($target::class)) {
                    continue;
                }
                $priority = $this->dispatcher->getListenerPriority($event, $listener) ?? 0;
                $frame = $target::class . '::' . (\is_array($listener) ? $listener[1] : '__invoke');
                $this->dispatcher->removeListener($event, $listener);
                $this->dispatcher->addListener($event, static function (object $e, string $name, $dispatcher) use ($listener, $frame): void {
                    Recorder::enter($frame, 'listener', ['event' => $name]);
                    try {
                        $listener($e, $name, $dispatcher);
                    } catch (\Throwable $error) {
                        Recorder::leave([], $error);
                        throw $error;
                    }
                    Recorder::leave();
                }, $priority);
            }
        }
    }

    public function searched(EntitySearchedEvent $event): void
    {
        if (!Recorder::active()) {
            return;
        }
        $criteria = $event->getCriteria();
        Recorder::read(['what' => 'entity', 'entity' => $event->getDefinition()->getEntityName(), 'op' => 'read',
            'fields' => array_values(array_unique(array_map(static fn (string $f): string => preg_replace('/^' . preg_quote($event->getDefinition()->getEntityName(), '/') . '\./', '', $f), $criteria->getAllFields()))),
            'associations' => array_keys($criteria->getAssociations())]);
    }

    public function written(EntityWrittenContainerEvent $event): void
    {
        if (!Recorder::active()) {
            return;
        }
        foreach ($event->getEvents() ?? [] as $written) {
            if (method_exists($written, 'getEntityName')) {
                Recorder::write(['what' => 'entity', 'entity' => $written->getEntityName(), 'op' => 'write']);
            }
        }
    }
}
