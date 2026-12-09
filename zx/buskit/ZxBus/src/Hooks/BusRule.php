<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Shopware\Core\Framework\Rule\Rule;
use Shopware\Core\Framework\Rule\RuleConfig;
use Shopware\Core\Framework\Rule\RuleScope;

/**
 * The base of a rule condition of an app's plugin (StandInWriter::rule). The shop builds such a rule
 * from a stored payload, without its container; the hook of its name is found through the resolver
 * the bus plugin sets when it boots.
 */
abstract class BusRule extends Rule
{
    /** @var (\Closure(string): ?RuleHook)|null */
    public static ?\Closure $hooks = null;

    public function match(RuleScope $scope): bool
    {
        $hook = self::hook();

        return $hook !== null && $hook->match($this, $scope);
    }

    public function getConstraints(): array
    {
        return self::hook()?->constraints() ?? [];
    }

    public function getConfig(): ?RuleConfig
    {
        return self::hook()?->config();
    }

    /**
     * Another method of the plugin's rule (one of its own interfaces declares it): asked of the host
     * with the condition's values. Without an answer: null.
     *
     * @param list<mixed> $arguments
     */
    protected function zxCall(string $method, array $arguments): mixed
    {
        return self::hook()?->call($this, $method, $arguments);
    }

    /** The values the merchant gave the condition, by field. @return array<string, mixed> */
    public function zxValues(): array
    {
        $values = [];
        foreach ((new \ReflectionObject($this))->getProperties() as $property) {
            if ($property->getDeclaringClass()->getName() === static::class && $property->isInitialized($this)) {
                $values[$property->getName()] = $property->getValue($this);
            }
        }
        if (isset($this->operator)) {
            $values['operator'] = $this->operator;
        }

        return $values;
    }

    private static function hook(): ?RuleHook
    {
        return self::$hooks !== null ? (self::$hooks)((string) static::RULE_NAME) : null;
    }
}
