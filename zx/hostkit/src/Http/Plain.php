<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\MappingEntityDefinition;
use Zx\Host\Remote\Registry;
use Zx\Host\Remote\Repository;
use Zx\Host\Remote\SchemaLink;

/**
 * The variables of a template, for the way to the shop.
 *
 * The template is rendered in the shop, and what travels there is JSON. Data survives that. Shopware's own
 * entities do not: its templates hand a product or a media to Twig filters that insist on the object. So
 * such an entity travels as a reference, and the script in the shop loads it there, with the associations
 * it had here. The plugin's own objects travel as what their JSON is.
 */
final class Plain
{
    private const DEPTH = 24;

    /** @var array<string, array{via: string, entity: string, ids: array<string, true>, associations: array<string, mixed>}> */
    private array $loads = [];

    /** @var \SplObjectStorage<object, true> */
    private \SplObjectStorage $open;

    public function __construct()
    {
        $this->open = new \SplObjectStorage();
    }

    /** @return list<array{via: string, entity: string, criteria: array<string, mixed>}> */
    public function loads(): array
    {
        $out = [];
        foreach ($this->loads as $load) {
            $criteria = ['ids' => array_keys($load['ids']), 'limit' => \count($load['ids'])];
            if ($load['associations'] !== []) {
                $criteria['associations'] = $load['associations'];
            }
            $out[] = ['via' => $load['via'], 'entity' => $load['entity'], 'criteria' => $criteria];
        }

        return $out;
    }

    public function value(mixed $value, int $depth = 0): mixed
    {
        if ($value === null || \is_scalar($value)) {
            return \is_float($value) && !is_finite($value) ? null : $value;
        }
        if ($depth > self::DEPTH) {
            return null;
        }
        if (\is_array($value)) {
            $out = [];
            foreach ($value as $key => $item) {
                $out[$key] = $this->value($item, $depth + 1);
            }

            return $out;
        }
        if (!\is_object($value) || $value instanceof \Closure) {
            return null;
        }
        if ($value instanceof \DateTimeInterface) {
            return $value->format(\DATE_RFC3339_EXTENDED);
        }
        if ($value instanceof \BackedEnum) {
            return $value->value;
        }
        if ($value instanceof \UnitEnum) {
            return $value->name;
        }
        if ($this->open->contains($value)) {
            return null;                                   // an object inside itself
        }
        if ($value instanceof Entity && ($reference = $this->reference($value)) !== null) {
            return ['@zx' => $reference];
        }
        $this->open->attach($value);
        try {
            $data = match (true) {
                $value instanceof \JsonSerializable => $value->jsonSerialize(),
                $value instanceof \Traversable => iterator_to_array($value),
                $value instanceof \Stringable => (string) $value,
                default => get_object_vars($value),
            };

            return $this->value($data, $depth + 1);
        } catch (\Throwable) {
            return null;
        } finally {
            $this->open->detach($value);
        }
    }

    private static function definition(Entity $entity): ?EntityDefinition
    {
        for ($class = $entity::class; $class !== false && $class !== Entity::class; $class = get_parent_class($class)) {
            $definition = Registry::instance()->byEntityClass($class);
            if ($definition !== null) {
                return $definition;
            }
        }

        return null;
    }

    /** 'repository:product:<id>' for one of Shopware's entities, null for anything that has to travel as data. */
    private function reference(Entity $entity): ?string
    {
        $definition = self::definition($entity);
        if ($definition === null || $definition instanceof MappingEntityDefinition || SchemaLink::get()->own($definition->getEntityName())) {
            return null;
        }
        try {
            $id = $entity->get('id');
        } catch (\Throwable) {
            return null;
        }
        if (!\is_string($id) || $id === '') {
            return null;
        }
        $name = $definition->getEntityName();
        // read through the sales channel: prices are calculated and visibility applies, as in the storefront
        $via = str_contains($entity::class, '\\SalesChannel\\') && \in_array($name, Registry::instance()->salesChannelNames(), true) ? 'store' : 'repository';
        $key = "$via:$name";
        $this->loads[$key] ??= ['via' => $via, 'entity' => $name, 'ids' => [], 'associations' => []];
        $this->loads[$key]['ids'][$id] = true;
        // with the associations the plugin asked for when it loaded the entity: the shop loads the same again
        $this->loads[$key]['associations'] = array_replace_recursive($this->loads[$key]['associations'], Repository::asked($entity));

        return "$key:$id";
    }
}
