<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** The body of every Foreign class. */
trait ForeignData
{
    /** @var array<string, mixed> */
    private array $zxProps = [];

    private string $zxClass = '';

    private mixed $zxJson = null;

    public function zxClass(): string
    {
        return $this->zxClass;
    }

    public function zxSet(string $key, mixed $value): void
    {
        $this->zxProps[$key] = $value;
    }

    public function zxDescribe(string $class, mixed $json): void
    {
        $this->zxClass = $class;
        $this->zxJson = $json;
    }

    public function zxProperties(): array
    {
        $out = [];
        foreach (Classes::properties(self::class) as $key => $p) {
            if (!\in_array($p->getName(), ['zxProps', 'zxClass', 'zxJson'], true) && $p->isInitialized($this)) {
                $out[$key] = $p->getValue($this);
            }
        }

        return $out + $this->zxProps;
    }

    public function __get(string $name): mixed
    {
        if (\array_key_exists($name, $this->zxProps)) {
            return $this->zxProps[$name];
        }

        return property_exists($this, $name) ? $this->$name : null;
    }

    public function __isset(string $name): bool
    {
        return isset($this->zxProps[$name]) || (property_exists($this, $name) && isset($this->$name));
    }

    /** @param list<mixed> $arguments */
    public function __call(string $name, array $arguments): mixed
    {
        foreach (['get', 'is', 'has'] as $prefix) {
            if (str_starts_with($name, $prefix) && \strlen($name) > \strlen($prefix)) {
                $property = lcfirst(substr($name, \strlen($prefix)));
                if (\array_key_exists($property, $this->zxProps) || property_exists($this, $property)) {
                    return $this->__get($property);
                }
            }
        }
        throw new \BadMethodCallException(sprintf('%s::%s() is code of the plugin; its objects carry data in the shop, not methods.', $this->zxClass, $name));
    }

    public function offsetExists(mixed $offset): bool
    {
        return $this->__isset((string) $offset);
    }

    public function offsetGet(mixed $offset): mixed
    {
        return $this->__get((string) $offset);
    }

    public function offsetSet(mixed $offset, mixed $value): void
    {
        throw new \LogicException('An object of the plugin is read-only in the shop.');
    }

    public function offsetUnset(mixed $offset): void
    {
        throw new \LogicException('An object of the plugin is read-only in the shop.');
    }

    public function jsonSerialize(): array
    {
        return \is_array($this->zxJson) ? $this->zxJson : parent::jsonSerialize();
    }

    public function getApiAlias(): string
    {
        return \is_array($this->zxJson) && isset($this->zxJson['apiAlias']) ? (string) $this->zxJson['apiAlias'] : parent::getApiAlias();
    }
}
