<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityCollection;
use Shopware\Core\Framework\Struct\Collection;
use Shopware\Core\Framework\Struct\Struct;

/**
 * The class the receiver builds for an object of a class it does not have (the plugin's own), from
 * the classes that class extends: the nearest one it has and may build.
 *
 * Shopware's four bases become the fixed Foreign* classes. Any other data class of Shopware the
 * plugin's class extends (a LineItem, a price, a cart error) becomes a class of its own,
 * Zx\Bus\Wire\Of\<that class>, which extends it and keeps the rest as Foreign does: the cart then
 * holds a real LineItem, and the shop's code that asks `instanceof LineItem` gets one. The name says
 * which class it extends, so the class is defined again when a stored cart is read back.
 */
final class ForeignOf
{
    public const PREFIX = __NAMESPACE__ . '\\Of\\';

    private const FIXED = [
        EntityCollection::class => ForeignEntityCollection::class,
        Collection::class => ForeignCollection::class,
        Entity::class => ForeignEntity::class,
        Struct::class => ForeignStruct::class,
    ];

    /** methods Foreign's body has; a base that declares one of them is not extended */
    private const OWN = ['__get', '__isset', '__call', 'offsetExists', 'offsetGet', 'offsetSet', 'offsetUnset'];

    private static bool $registered = false;

    /** @param list<string> $types the classes and interfaces of the plugin's class, nearest first */
    public static function nearest(array $types): ?string
    {
        foreach ($types as $type) {
            $type = ltrim((string) $type, '\\');
            if (isset(self::FIXED[$type])) {
                return self::FIXED[$type];
            }
            if (self::extendable($type)) {
                return self::define($type);
            }
        }

        return null;
    }

    /** A class of Shopware that holds data, that the receiver has and that can be extended. */
    public static function extendable(string $base): bool
    {
        if (!str_starts_with($base, 'Shopware\\') || !preg_match('/^[A-Za-z_][\w\\\\]*$/', $base) || !class_exists($base)
            || !is_subclass_of($base, Struct::class) || is_subclass_of($base, Foreign::class)) {
            return false;
        }
        $r = new \ReflectionClass($base);
        if ($r->isFinal() || $r->isAbstract() || $r->isInternal() || Opaque::classIs($base)) {
            return false;
        }
        foreach (self::OWN as $method) {
            if ($r->hasMethod($method)) {
                return false;
            }
        }
        foreach (['jsonSerialize', 'getApiAlias'] as $method) {
            if ($r->hasMethod($method) && $r->getMethod($method)->isFinal()) {
                return false;
            }
        }

        return true;
    }

    /** @return class-string the class Of\<base> */
    public static function define(string $base): string
    {
        self::register();
        $class = self::PREFIX . $base;
        if (!class_exists($class, false)) {
            self::load($class);
        }
        if (!class_exists($class, false)) {
            throw new \LogicException($base . ' cannot be extended for an object of the plugin');
        }

        return $class;
    }

    /** Defines Of\<base> when it is asked for: by define(), and by unserialize() of a stored cart. */
    public static function register(): void
    {
        if (self::$registered) {
            return;
        }
        self::$registered = true;
        spl_autoload_register(self::load(...));
    }

    private static function load(string $class): void
    {
        if (!str_starts_with($class, self::PREFIX) || class_exists($class, false)) {
            return;
        }
        $base = substr($class, \strlen(self::PREFIX));
        if (!self::extendable($base)) {
            return;
        }
        $at = strrpos($class, '\\');
        $namespace = substr($class, 0, (int) $at);
        $short = substr($class, (int) $at + 1);
        // the name is that of a class the shop has (checked above), so the code is fixed
        eval('namespace ' . $namespace . '; #[\AllowDynamicProperties] class ' . $short . ' extends \\' . $base
            . ' implements \\' . Foreign::class . ' { use \\' . ForeignData::class . '; }');
    }
}
