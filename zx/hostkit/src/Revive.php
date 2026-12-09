<?php declare(strict_types=1);

namespace Zx\Host;

use Shopware\Core\Checkout\Cart\Price\Struct\AbsolutePriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\CurrencyPriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\PercentagePriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\PriceDefinitionInterface;
use Shopware\Core\Checkout\Cart\Price\Struct\QuantityPriceDefinition;
use Shopware\Core\Framework\Api\Context\AdminApiSource;
use Shopware\Core\Framework\Api\Context\ContextSource;
use Shopware\Core\Framework\Api\Context\SalesChannelApiSource;
use Shopware\Core\Framework\Api\Context\SystemSource;
use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Field\AssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\ManyToManyAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\OneToManyAssociationField;
use Shopware\Core\Framework\Struct\ArrayStruct;
use Shopware\Core\Framework\Struct\Collection;
use Zx\Host\Remote\Registry;

/**
 * JSON back into the objects it was made from.
 *
 * Shopware sends its structs as JSON: entities over the API, the cart and the customer's context to the
 * gateway. The plugin's code expects the objects. The classes say what belongs where: a property typed
 * CalculatedPrice takes the array under that key, a collection knows the class of its elements. Where a
 * class leaves a property untyped, the entity's definition says which entity an association holds.
 */
final class Revive
{
    /** @var array<class-string, array<string, \ReflectionProperty>> */
    private static array $properties = [];

    /** Classes that cannot be built from their own name; the data says which one it is. */
    private static function concrete(string $class, array $data): ?string
    {
        if ($class === PriceDefinitionInterface::class) {
            return ['quantity' => QuantityPriceDefinition::class, 'absolute' => AbsolutePriceDefinition::class,
                'percentage' => PercentagePriceDefinition::class, 'currency-price' => CurrencyPriceDefinition::class][$data['type'] ?? ''] ?? null;
        }
        if ($class === ContextSource::class) {
            return ['sales-channel' => SalesChannelApiSource::class, 'system' => SystemSource::class, 'admin-api' => AdminApiSource::class][$data['type'] ?? ''] ?? null;
        }
        $reflection = new \ReflectionClass($class);

        return $reflection->isInterface() || $reflection->isAbstract() ? null : $class;
    }

    /** @return array<string, \ReflectionProperty> */
    private static function properties(string $class): array
    {
        if (!isset(self::$properties[$class])) {
            $found = [];
            for ($r = new \ReflectionClass($class); $r; $r = $r->getParentClass()) {
                foreach ($r->getProperties() as $p) {
                    if (!$p->isStatic() && !isset($found[$p->getName()])) {
                        $found[$p->getName()] = $p;
                    }
                }
            }
            self::$properties[$class] = $found;
        }

        return self::$properties[$class];
    }

    /**
     * @template T of object
     *
     * @param class-string<T> $class
     * @param array<mixed> $data
     *
     * @return T
     */
    public static function object(string $class, array $data, ?EntityDefinition $definition = null): object
    {
        if (is_a($class, Collection::class, true)) {
            return self::collection($class, $data, $definition);
        }
        $object = (new \ReflectionClass($class))->newInstanceWithoutConstructor();
        self::defaults($object);
        if ($definition === null && $object instanceof Entity) {
            $definition = Registry::instance()->byEntityClass($class);
        }
        $properties = self::properties($class);
        foreach ($data as $key => $value) {
            $property = $properties[$key] ?? null;
            if ($property === null || $key === 'apiAlias') {
                continue;
            }
            try {
                if ($key === 'extensions') {
                    $value = array_map(static fn ($v) => \is_array($v) ? new ArrayStruct($v) : $v, array_filter((array) $value, static fn ($v) => $v !== null));
                } elseif (\is_array($value) && $definition !== null && self::untyped($property)) {
                    $value = self::association($definition, (string) $key, $value);
                } else {
                    $value = self::value($value, $property->getType());
                }
                $property->setValue($object, $value);
            } catch (\TypeError|\ValueError|\ReflectionException) {
                // The class does not take this value; the property keeps its default.
            }
        }
        if ($object instanceof Entity && isset($data['id']) && \is_string($data['id'])) {
            $object->setUniqueIdentifier($data['_uniqueIdentifier'] ?? $data['id']);
        }
        self::derive($object, $data);

        return $object;
    }

    /**
     * What the shop works out when it loads an entity and its API does not send: a product's variation
     * (Shopware's ProductSubscriber builds it from the options), the units of a ConvertedUnitSet (sent as
     * its jsonSerialize, a map of value and unit). Made here the way Shopware makes it.
     *
     * @param array<mixed> $data
     */
    private static function derive(object $object, array $data): void
    {
        if ($object instanceof \Shopware\Core\Content\Product\ProductEntity && class_exists(\Shopware\Core\Content\Product\ProductVariationBuilder::class)) {
            try {
                (new \Shopware\Core\Content\Product\ProductVariationBuilder())->build($object);
            } catch (\Throwable) {
                // options of another shape: the variation stays as it came
            }
        }
        if (class_exists(\Shopware\Core\Content\MeasurementSystem\Unit\ConvertedUnitSet::class)
            && $object instanceof \Shopware\Core\Content\MeasurementSystem\Unit\ConvertedUnitSet) {
            foreach ($data as $name => $unit) {
                if (\is_array($unit) && isset($unit['value'], $unit['unit']) && is_numeric($unit['value'])) {
                    $object->addUnit((string) $name, new \Shopware\Core\Content\MeasurementSystem\Unit\ConvertedUnit((float) $unit['value'], (string) $unit['unit']));
                }
            }
        }
    }

    /** @var array<class-string, array<string, mixed>> promoted constructor parameters with a default, by class */
    private static array $defaults = [];

    /**
     * A class whose properties are its constructor's parameters (`__construct(private array $units = [])`)
     * has their defaults only when the constructor runs. Made without it, from what the API sent, a
     * property the JSON does not name (a struct that serializes otherwise) gets that default, as it would
     * have in the shop, instead of staying uninitialized.
     */
    private static function defaults(object $object): void
    {
        $class = $object::class;
        if (!isset(self::$defaults[$class])) {
            self::$defaults[$class] = [];
            for ($c = new \ReflectionClass($class); $c !== false; $c = $c->getParentClass()) {
                $ctor = $c->getConstructor();
                if ($ctor === null || $ctor->getDeclaringClass()->getName() !== $c->getName()) {
                    continue;
                }
                foreach ($ctor->getParameters() as $param) {
                    if ($param->isPromoted() && $param->isDefaultValueAvailable() && !isset(self::$defaults[$class][$param->getName()])) {
                        try {
                            self::$defaults[$class][$param->getName()] = [$c->getName(), $param->getDefaultValue()];
                        } catch (\ReflectionException) {
                        }
                    }
                }
            }
        }
        foreach (self::$defaults[$class] as $name => [$declaring, $value]) {
            $property = new \ReflectionProperty($declaring, $name);
            if (!$property->isInitialized($object) && !$property->isReadOnly()) {
                $property->setValue($object, $value);
            }
        }
    }

    private static function untyped(\ReflectionProperty $property): bool
    {
        $type = $property->getType();

        return $type === null || ($type instanceof \ReflectionNamedType && \in_array($type->getName(), ['array', 'mixed', 'iterable'], true));
    }

    /** An association whose property carries no class: the definition names the entity. */
    private static function association(EntityDefinition $definition, string $key, array $value): mixed
    {
        $field = $definition->getFields()->get($key);
        if (!$field instanceof AssociationField) {
            return $value;
        }
        $reference = $field instanceof ManyToManyAssociationField ? $field->getToManyReferenceDefinition() : $field->getReferenceDefinition();
        if ($field instanceof OneToManyAssociationField || $field instanceof ManyToManyAssociationField) {
            return self::collection($reference->getCollectionClass(), $value, $reference);
        }

        return self::object($reference->getEntityClass(), $value, $reference);
    }

    /** @param class-string<Collection<mixed>> $class */
    private static function collection(string $class, array $data, ?EntityDefinition $definition = null): Collection
    {
        $collection = new $class();
        $expected = (fn () => $this->getExpectedClass())->call($collection);
        if ($definition !== null && ($expected === null || $expected === Entity::class)) {
            $expected = $definition->getEntityClass();
        }
        foreach ($data as $key => $element) {
            if (\is_array($element) && $expected !== null && ($concrete = self::concrete($expected, $element)) !== null) {
                $element = self::object($concrete, $element, $definition);
            }
            try {
                \is_string($key) && !($element instanceof Entity) ? $collection->set($key, $element) : $collection->add($element);
            } catch (\Throwable) {
                // not an element this collection takes
            }
        }

        return $collection;
    }

    public static function value(mixed $value, ?\ReflectionType $type): mixed
    {
        if ($value === null || $type === null) {
            return $value;
        }
        $names = [];
        foreach ($type instanceof \ReflectionNamedType ? [$type] : ($type instanceof \ReflectionUnionType ? $type->getTypes() : []) as $named) {
            if ($named instanceof \ReflectionNamedType) {
                $names[] = $named->getName();
            }
        }
        foreach ($names as $name) {
            if (\in_array($name, ['int', 'float', 'string', 'bool', 'array', 'mixed', 'iterable', 'null', 'false', 'true', 'object', 'callable'], true)) {
                continue;
            }
            if (!class_exists($name) && !interface_exists($name) && !enum_exists($name)) {
                continue;
            }
            if (is_a($name, \DateTimeInterface::class, true)) {
                if (\is_string($value)) {
                    return $name === \DateTime::class ? new \DateTime($value) : new \DateTimeImmutable($value);
                }
                if (\is_array($value) && isset($value['date'])) {
                    return new \DateTimeImmutable($value['date'], isset($value['timezone']) ? new \DateTimeZone($value['timezone']) : null);
                }
                continue;
            }
            if (enum_exists($name)) {
                if (\is_string($value) || \is_int($value)) {
                    return is_a($name, \BackedEnum::class, true) ? $name::tryFrom($value) : (\defined("$name::$value") ? \constant("$name::$value") : null);
                }
                continue;
            }
            if (\is_array($value)) {
                $concrete = self::concrete($name, $value);
                if ($concrete !== null) {
                    return self::object($concrete, $value);
                }
            }
        }
        if (\in_array('float', $names, true) && (\is_int($value) || (\is_string($value) && is_numeric($value)))) {
            return (float) $value;
        }
        if (\in_array('int', $names, true) && \is_string($value) && preg_match('/^-?\d+$/', $value)) {
            return (int) $value;
        }
        if (\is_array($value) && !array_intersect($names, ['array', 'mixed', 'iterable']) && $names !== []) {
            // An object was expected and none could be built: null says so more honestly than an array.
            return $type->allowsNull() ? null : $value;
        }

        return $value;
    }
}
