<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * service.decorate: the plugin decorates a service of the shop. The shop's container puts a generated
 * proxy (ProxyWriter) where the plugin's decorator was; each method the decorator overrides goes to the
 * host, where the plugin's decorator runs with a stand-in for the inner service. When the decorator
 * calls the inner service, the host asks the shop, which runs its own service on its own objects.
 * Methods the decorator does not override go straight to the inner service.
 */
final class DecoratorHook
{
    private const ALLOW = ['**'];

    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus)
    {
    }

    /** @param list<mixed> $arguments */
    public function call(string $method, array $arguments, object $inner): mixed
    {
        $roots = [];
        $given = [];
        foreach ($arguments as $i => $argument) {
            // a context is read, never changed: it goes along, it is not one of the objects the plugin may change
            if ((\is_object($argument) || \is_array($argument)) && !$argument instanceof \Shopware\Core\System\SalesChannel\SalesChannelContext
                && !$argument instanceof \Shopware\Core\Framework\Context) {
                $roots['a' . $i] = $argument;
            } else {
                $given['a' . $i] = $argument;
            }
        }
        $ran = false;
        $result = null;
        $run = static function (string $m, array $args) use ($inner, &$ran, &$result): mixed {
            $ran = true;

            return $result = $inner->$m(...$args);
        };
        $registration = $this->registration;
        $registration['hook']['method'] = $method;
        $first = null;
        if (\in_array($method, (array) ($this->registration['hook']['innerFirst'] ?? []), true)) {
            // The plugin's method begins with the inner call, arguments unchanged (logic graph): the shop
            // runs its own service now and sends what came of it, instead of waiting to be asked.
            $first = ['method' => $method, 'result' => $run($method, $arguments)];
        }
        $outcome = $this->bus->run($registration, $roots, $given, Guard::of($this->registration, self::ALLOW), null, $run, $first);
        if ($outcome->ok) {
            return $outcome->returned;
        }

        // As if the plugin were not there. Fail-closed: the bus has marked the app, and until it answers
        // again the shop takes no orders (DegradedValidator).
        return $ran ? $result : $inner->$method(...$arguments);
    }
}
