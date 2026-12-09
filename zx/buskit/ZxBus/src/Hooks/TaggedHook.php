<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * service.tagged: the shop calls a service of the plugin that it found under a tag (a document
 * renderer, a flow action, a payment handler, a CMS resolver, a cart validator, a tax provider, ...).
 * The stand-in (StandInWriter) sends each call here; the host runs the plugin's service on the
 * arguments and answers with what it changed on them and what it returned.
 *
 * When the host cannot be asked, a method that returns nothing does nothing, as if the plugin were not
 * installed; a method that has to return something fails with the reason, where the shop called it.
 */
final class TaggedHook
{
    private const ALLOW = ['**'];

    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus)
    {
    }

    /** @param list<mixed> $arguments */
    public function call(string $method, array $arguments): mixed
    {
        $roots = [];
        $given = [];
        foreach ($arguments as $i => $argument) {
            if ((\is_object($argument) || \is_array($argument)) && !$argument instanceof \Shopware\Core\System\SalesChannel\SalesChannelContext
                && !$argument instanceof \Shopware\Core\Framework\Context) {
                $roots['a' . $i] = $argument;
            } else {
                $given['a' . $i] = $argument;
            }
        }
        $registration = $this->registration;
        $registration['hook']['method'] = $method;
        $outcome = $this->bus->run($registration, $roots, $given, Guard::of($this->registration, self::ALLOW));
        if ($outcome->ok) {
            return $outcome->returned;
        }
        $type = (new \ReflectionMethod((string) ($this->registration['hook']['class'] ?? ''), $method))->getReturnType();
        if ($type instanceof \ReflectionNamedType && $type->getName() === 'void') {
            return null;
        }
        if ($type === null || $type->allowsNull()) {
            return null;
        }

        throw new \RuntimeException(sprintf('%s::%s of the app %s did not answer: %s', $this->registration['hook']['class'] ?? '?', $method,
            $this->registration['app'], $outcome->problem ?? 'absent'));
    }
}
