<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Twig\Extension\AbstractExtension;

/**
 * The Twig extension of the bus: the filters, functions and tests of every app's plugin (TwigHook),
 * as one extension, because Twig takes an extension of a class only once.
 */
final class TwigHooks extends AbstractExtension
{
    /** @param list<TwigHook> $hooks */
    public function __construct(private readonly iterable $hooks)
    {
    }

    public function getFilters(): array
    {
        return $this->all(static fn (TwigHook $hook) => $hook->getFilters());
    }

    public function getFunctions(): array
    {
        return $this->all(static fn (TwigHook $hook) => $hook->getFunctions());
    }

    public function getTests(): array
    {
        return $this->all(static fn (TwigHook $hook) => $hook->getTests());
    }

    /** @param \Closure(TwigHook): array<mixed> $of @return list<mixed> */
    private function all(\Closure $of): array
    {
        $out = [];
        foreach ($this->hooks as $hook) {
            array_push($out, ...array_values($of($hook)));
        }

        return $out;
    }
}
