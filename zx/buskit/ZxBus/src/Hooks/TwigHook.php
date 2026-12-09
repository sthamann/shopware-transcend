<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Twig\Extension\AbstractExtension;
use Twig\TwigFilter;
use Twig\TwigFunction;
use Twig\TwigTest;
use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * twig.call: filters, functions and tests a Twig extension of the plugin adds, in the storefront, in
 * mails and in documents. The shop's Twig knows them by name; a call sends the arguments to the host,
 * where the plugin's method runs, and takes its return value. The same call within a request is
 * answered from memory. A call that cannot be answered renders as nothing (a test as false).
 */
final class TwigHook extends AbstractExtension
{
    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus)
    {
    }

    public function getFilters(): array
    {
        return array_map(fn (array $f) => new TwigFilter((string) $f['name'], $this->callable('filter', $f), self::options($f)), (array) ($this->registration['hook']['filters'] ?? []));
    }

    public function getFunctions(): array
    {
        return array_map(fn (array $f) => new TwigFunction((string) $f['name'], $this->callable('function', $f), self::options($f)), (array) ($this->registration['hook']['functions'] ?? []));
    }

    public function getTests(): array
    {
        return array_map(fn (array $f) => new TwigTest((string) $f['name'], $this->callable('test', $f), self::options($f)), (array) ($this->registration['hook']['tests'] ?? []));
    }

    /** @param array<string, mixed> $f */
    private function callable(string $kind, array $f): \Closure
    {
        return function (mixed ...$arguments) use ($kind, $f): mixed {
            $options = (array) ($f['options'] ?? []);
            if (!empty($options['needs_environment'])) {
                array_shift($arguments); // the host has a Twig of its own for the plugin's method
            }
            $given = [];
            foreach ($arguments as $i => $argument) {
                $given['a' . $i] = $argument;
            }
            $registration = $this->registration;
            $registration['hook']['method'] = (string) $f['method'];
            $registration['hook']['callable'] = ['kind' => $kind, 'name' => (string) $f['name'], 'needsEnvironment' => !empty($options['needs_environment'])];
            $outcome = $this->bus->run($registration, [], $given, Guard::of($this->registration, []));
            if (!$outcome->ok) {
                return $kind === 'test' ? false : null;
            }

            return $outcome->returned;
        };
    }

    /** @param array<string, mixed> $f @return array<string, mixed> */
    private static function options(array $f): array
    {
        $options = array_intersect_key((array) ($f['options'] ?? []), array_flip(['is_safe', 'pre_escape', 'preserves_safety', 'is_variadic', 'needs_environment', 'needs_context', 'needs_charset']));
        unset($options['needs_charset']);

        return $options;
    }
}
