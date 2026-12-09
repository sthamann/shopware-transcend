<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * event.sync: a listener of the plugin on an event the shop dispatches inside the request (an entity
 * loaded, a page loaded, a criteria being built, ...), at the listener's priority. The plugin may change
 * the event object: what it carries (entities, the page, the criteria) and whether it propagates.
 */
final class EventHook
{
    private const ALLOW = ['event/**'];

    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus)
    {
    }

    public function handle(object $event): void
    {
        if (self::plumbing($event)) {
            // an event of a request the bus made itself, to answer a host (an Admin API read): natively the
            // plugin would have read without a request, so no plugin sees one. It also keeps a listener on
            // every response from calling itself again through its own reads.
            return;
        }
        if (!self::wanted((array) ($this->registration['hook']['when'] ?? []), $event)) {
            return; // the plugin's own first lines would leave here: no call
        }
        // On failure the event goes on as if the plugin were not there; a fail-closed hook also pauses
        // orders until the app answers again (Bus::degraded, DegradedValidator).
        $this->bus->run($this->registration, ['event' => $event], [], Guard::of($this->registration, self::ALLOW));
    }

    private static function plumbing(object $event): bool
    {
        if (!method_exists($event, 'getRequest')) {
            return false;
        }
        try {
            $request = $event->getRequest();
        } catch (\Throwable) {
            return false;
        }

        return $request instanceof \Symfony\Component\HttpFoundation\Request && $request->attributes->get(\Zx\Bus\Channel::OWN) === true;
    }

    /**
     * The requirements the logic graph read from the listener's leading `if (...) return;` (main
     * request, route name, path, path prefix, the response's content type), checked here, so that a listener on every request of
     * the shop costs a call only where it does something.
     *
     * @param list<array{kind: string, value?: string}> $when
     */
    public static function wanted(array $when, object $event): bool
    {
        if ($when === [] || !method_exists($event, 'getRequest')) {
            return true;
        }
        $request = $event->getRequest();
        if (!$request instanceof \Symfony\Component\HttpFoundation\Request) {
            return true;
        }
        foreach ($when as $need) {
            $ok = match ($need['kind'] ?? '') {
                'main' => !method_exists($event, 'isMainRequest') || $event->isMainRequest(),
                'route' => $request->attributes->get('_route') === ($need['value'] ?? null),
                'path' => $request->getPathInfo() === ($need['value'] ?? null),
                'pathPrefix' => str_starts_with($request->getPathInfo(), (string) ($need['value'] ?? '')),
                'contentType' => method_exists($event, 'getResponse') && $event->getResponse() instanceof \Symfony\Component\HttpFoundation\Response
                    && str_contains((string) $event->getResponse()->headers->get('Content-Type'), (string) ($need['value'] ?? '')),
                default => true,
            };
            if (!$ok) {
                return false;
            }
        }

        return true;
    }
}
