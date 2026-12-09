<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\Struct\Struct;

/**
 * What the shop builds from a host's tree. The host runs code the shop does not trust, so only data
 * classes are built: Shopware's structs (entities, collections, prices, line items), its cart errors and dates.
 * No other class of the shop, whatever its constructor or destructor does. A class the shop does not
 * have (the plugin's own) becomes the nearest one it has: see ForeignOf.
 */
final class ShopPolicy implements Policy
{
    /** @param \Closure(string, ?string): ?EntityDefinition $definitions */
    public function __construct(private readonly \Closure $definitions)
    {
    }

    public function build(string $class, array $types, array $path): string
    {
        if (class_exists($class)) {
            if (!is_subclass_of($class, Struct::class) && !self::value($class)) {
                throw WireError::at($path, $class . ' is not a data class; the shop builds structs only');
            }
            if (is_subclass_of($class, Foreign::class)) {
                throw WireError::at($path, $class . ' is the shop\'s own stand-in');
            }

            return $class;
        }
        return ForeignOf::nearest($types) ?? throw WireError::at($path, $class . ' is unknown in the shop and no struct');
    }

    /**
     * A value class of Shopware that is no Struct (StockDataCollection, a price definition, a rule
     * scope's data): Shopware's own code, built without its constructor, holding data only. Not a class
     * the container builds, nothing with a destructor or a handle in it.
     */
    private static function value(string $class): bool
    {
        static $known = [];
        if (!isset($known[$class])) {
            $r = new \ReflectionClass($class);
            $known[$class] = str_starts_with($class, 'Shopware\\') && !$r->isAbstract() && !$r->isInterface()
                && !Opaque::classIs($class) && !$r->hasMethod('__invoke')
                && (!is_a($class, \Throwable::class, true) || self::cartError($class));
        }

        return $known[$class];
    }

    /**
     * A cart error of Shopware (GenericCartError, ProductNotFoundError, ...): an exception by its class, data
     * by what it is: an id, a snippet key, its parameters and a level. Built without its constructor, no
     * code of it runs; the host's stack is not carried (Classes::carried), its own is where the shop built it.
     */
    private static function cartError(string $class): bool
    {
        return is_subclass_of($class, \Shopware\Core\Checkout\Cart\Error\Error::class) && !(new \ReflectionClass($class))->hasMethod('__destruct');
    }

    public function definition(string $entity, ?string $class = null): ?EntityDefinition
    {
        return ($this->definitions)($entity, $class);
    }
}
