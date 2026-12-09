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
        // On failure the event goes on as if the plugin were not there; a fail-closed hook also pauses
        // orders until the app answers again (Bus::degraded, DegradedValidator).
        $this->bus->run($this->registration, ['event' => $event], [], Guard::of($this->registration, self::ALLOW));
    }
}
