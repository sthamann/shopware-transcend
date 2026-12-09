<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityCollection;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\Struct\Collection;
use Shopware\Core\Framework\Struct\Struct;

/**
 * What the shop builds from a host's tree. The host runs code the shop does not trust, so only data
 * classes are built: Shopware's structs (entities, collections, prices, line items, errors) and dates.
 * No other class of the shop, whatever its constructor or destructor does. A class the shop does not
 * have (the plugin's own) becomes the nearest of Foreign*.
 */
final class ShopPolicy implements Policy
{
    private const FOREIGN = [
        EntityCollection::class => ForeignEntityCollection::class,
        Collection::class => ForeignCollection::class,
        Entity::class => ForeignEntity::class,
        Struct::class => ForeignStruct::class,
    ];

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
        foreach (self::FOREIGN as $base => $foreign) {
            if (\in_array($base, $types, true)) {
                return $foreign;
            }
        }
        throw WireError::at($path, $class . ' is unknown in the shop and no struct');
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
                && !Opaque::classIs($class) && !$r->hasMethod('__invoke') && !is_a($class, \Throwable::class, true);
        }

        return $known[$class];
    }

    public function definition(string $entity, ?string $class = null): ?EntityDefinition
    {
        return ($this->definitions)($entity, $class);
    }
}
