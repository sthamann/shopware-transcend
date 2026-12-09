<?php

namespace Zx\Bus\Wire;

/**
 * The properties of a class as the wire sees them, and writing them from outside the class.
 *
 * No strict_types in this file on purpose: a value is assigned as the class's own code would assign it
 * in a file without them, so an integer goes into a float property.
 */
final class Classes
{
    /** @var array<class-string, array<string, \ReflectionProperty>> */
    private static array $properties = [];

    /** @var array<class-string, \Closure> */
    private static array $writers = [];

    /** @var array<class-string, \Closure> */
    private static array $erasers = [];

    /**
     * Every instance property, by its wire name: the name, or Parent::name for one private to a parent.
     *
     * @return array<string, \ReflectionProperty>
     */
    public static function properties(string $class): array
    {
        if (isset(self::$properties[$class])) {
            return self::$properties[$class];
        }
        $out = [];
        $r = new \ReflectionClass($class);
        foreach ($r->getProperties() as $p) {
            if (!$p->isStatic()) {
                $out[$p->getName()] = $p;
            }
        }
        for ($parent = $r->getParentClass(); $parent !== false; $parent = $parent->getParentClass()) {
            foreach ($parent->getProperties(\ReflectionProperty::IS_PRIVATE) as $p) {
                if (!$p->isStatic() && $p->getDeclaringClass()->getName() === $parent->getName()) {
                    $out[$parent->getName() . '::' . $p->getName()] = $p;
                }
            }
        }

        return self::$properties[$class] = $out;
    }

    /**
     * The properties that cross the wire: all, except the stack of an exception, which holds every
     * argument of every frame, and caches a class fills when they are first read.
     *
     * @return array<string, \ReflectionProperty>
     */
    public static function carried(object $object): array
    {
        $all = self::properties($object::class);
        if ($object instanceof \Throwable) {
            $all = array_filter($all, static fn (\ReflectionProperty $p) => $p->getName() !== 'trace');
        }

        return array_diff_key($all, self::CACHES);
    }

    /** Properties that only cache what can be worked out again, filled when they are first read. */
    private const CACHES = ['Shopware\Core\Framework\DataAbstractionLayer\Entity::_fieldVisibility' => true];

    public static function property(object $object, string $key): ?\ReflectionProperty
    {
        return self::properties($object::class)[$key] ?? null;
    }

    public static function assign(object $object, string $key, mixed $value): void
    {
        $p = self::property($object, $key);
        if ($p === null) {
            throw new WireError(sprintf('%s has no property %s', $object::class, $key));
        }
        $declaring = $p->getDeclaringClass()->getName();
        if ($p->getDeclaringClass()->isInternal()) {
            $p->setValue($object, $value); // a closure cannot take the scope of a class of PHP itself

            return;
        }
        $writer = self::$writers[$declaring] ??= \Closure::bind(static function (object $o, string $name, mixed $v): void {
            $o->$name = $v;
        }, null, $declaring);
        $writer($object, $p->getName(), $value);
    }

    public static function erase(object $object, string $key): void
    {
        $p = self::property($object, $key);
        if ($p === null) {
            return;
        }
        $declaring = $p->getDeclaringClass()->getName();
        $eraser = self::$erasers[$declaring] ??= \Closure::bind(static function (object $o, string $name): void {
            unset($o->$name);
        }, null, $declaring);
        $eraser($object, $p->getName());
    }
}
