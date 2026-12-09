<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Psr\Cache\CacheItemPoolInterface;
use Shopware\Core\Framework\Rule\RuleConfig;
use Shopware\Core\Framework\Rule\RuleScope;
use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * rule.match: a rule condition of the plugin. Wherever the shop evaluates rules (the cart's rules on
 * every calculation, a flow's conditions, shipping and payment availability), the stand-in asks the
 * host, where the plugin's rule class matches the same scope. The answer is true or false; nothing is
 * changed. A rule that cannot be asked does not match.
 *
 * Its fields and the form of the administration's rule builder (getConstraints, getConfig) are asked
 * once and kept.
 */
final class RuleHook
{
    /** Constraints the shop builds for a rule's fields: Symfony's and Shopware's, nothing else. */
    private const CONSTRAINTS = ['Symfony\\Component\\Validator\\Constraints\\', 'Shopware\\Core\\Framework\\Validation\\Constraint\\',
        'Shopware\\Core\\Framework\\Rule\\'];

    /** @var array<string, mixed> */
    private array $meta = [];

    /** @param array{app: string, url: string, hook: array<string, mixed>} $registration */
    public function __construct(private readonly array $registration, private readonly Bus $bus, private readonly ?CacheItemPoolInterface $cache = null)
    {
    }

    public function match(BusRule $rule, RuleScope $scope): bool
    {
        $registration = $this->registration;
        $registration['hook']['method'] = 'match';
        $outcome = $this->bus->run($registration, [], ['values' => $rule->zxValues(), 'scope' => $scope], Guard::of($this->registration, []));

        return $outcome->ok && $outcome->returned === true;
    }

    /** @param list<mixed> $arguments */
    public function call(BusRule $rule, string $method, array $arguments): mixed
    {
        $registration = $this->registration;
        $registration['hook']['method'] = $method;
        $given = ['values' => $rule->zxValues()];
        foreach (array_values($arguments) as $i => $argument) {
            $given['a' . $i] = $argument;
        }
        $outcome = $this->bus->run($registration, [], $given, Guard::of($this->registration, []));

        return $outcome->ok ? $outcome->returned : null;
    }

    /** @return array<string, list<object>> */
    public function constraints(): array
    {
        $out = [];
        foreach ((array) $this->meta('getConstraints') as $field => $list) {
            foreach ((array) $list as $c) {
                $class = (string) ($c['class'] ?? '');
                $allowed = false;
                foreach (self::CONSTRAINTS as $prefix) {
                    $allowed = $allowed || str_starts_with($class, $prefix);
                }
                if (!$allowed || !class_exists($class)) {
                    continue;
                }
                $constraint = self::constraint($class, (array) ($c['props'] ?? []));
                if ($constraint !== null) {
                    $out[(string) $field][] = $constraint;
                }
            }
        }

        return $out;
    }

    /**
     * A constraint made as the plugin made it: by its constructor, with the values it holds as named
     * arguments (groups, payload and messages included). Where the constructor takes none of them,
     * the values are set on it after.
     *
     * @param array<string, mixed> $props
     */
    private static function constraint(string $class, array $props): ?object
    {
        $reflection = new \ReflectionClass($class);
        $constructor = $reflection->getConstructor();
        $named = [];
        foreach ($constructor?->getParameters() ?? [] as $parameter) {
            if (\array_key_exists($parameter->getName(), $props) && $parameter->getName() !== 'options') {
                $named[$parameter->getName()] = $props[$parameter->getName()];
            }
        }
        try {
            $constraint = $reflection->newInstanceArgs($named);
        } catch (\Throwable) {
            return null;
        }
        foreach ($props as $name => $value) {
            if (!isset($named[$name]) && property_exists($constraint, (string) $name)) {
                try {
                    $constraint->$name = $value;
                } catch (\Throwable) {
                }
            }
        }

        return $constraint;
    }

    public function config(): ?RuleConfig
    {
        $data = $this->meta('getConfig');
        if (!\is_array($data)) {
            return null;
        }
        // as RuleConfig::getData() gives it: operatorSet {operators, isMatchAny} or null, and fields by name
        $config = new RuleConfig();
        $set = $data['operatorSet'] ?? null;
        if (\is_array($set) && \is_array($set['operators'] ?? null) && $set['operators'] !== []) {
            $config->operatorSet(array_values(array_filter($set['operators'], 'is_string')), false, (bool) ($set['isMatchAny'] ?? false));
        }
        $fields = \is_array($data['fields'] ?? null) ? $data['fields'] : [];
        (fn () => $this->fields = $fields)->call($config);

        return $config;
    }

    private function meta(string $method): mixed
    {
        if (\array_key_exists($method, $this->meta)) {
            return $this->meta[$method];
        }
        $key = 'zx_bus.rule.' . sha1((string) json_encode([$this->registration['app'], $this->registration['hook']['class'] ?? '', $method]));
        $item = $this->cache?->getItem($key);
        if ($item !== null && $item->isHit()) {
            return $this->meta[$method] = $item->get();
        }
        $registration = $this->registration;
        $registration['hook']['method'] = $method;
        $outcome = $this->bus->run($registration, [], [], Guard::of($this->registration, []));
        if (!$outcome->ok) {
            return null;
        }
        if ($item !== null) {
            $this->cache->save($item->set($outcome->returned)->expiresAfter(3600));
        }

        return $this->meta[$method] = $outcome->returned;
    }
}
