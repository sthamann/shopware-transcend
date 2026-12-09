<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Field\AssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\Field;
use Shopware\Core\Framework\DataAbstractionLayer\Field\FkField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\IdField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\ManyToManyAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\ManyToOneAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\OneToManyAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\OneToOneAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\MappingEntityDefinition;
use Zx\Host\Host;
use Zx\Host\Unlinked;

/**
 * The plugin's entities are custom entities in the shop, and a custom entity is not laid out the way
 * the plugin's table was: Shopware names the reverse side of an association itself, and a mapping
 * table becomes a many-to-many. This links the two layouts.
 *
 * Nothing is configured. The plugin's definition says what it expects, the shop's own schema says
 * what is there; a field keeps its name when both have it, and an association is found by what it
 * connects. What has no counterpart is listed as lost and refused when the code uses it.
 */
final class SchemaLink
{
    /** @var array<string, array{entity: string, props: array<string, string>, back: array<string, string>, lost: array<string, string>, mapping: bool}|null> */
    private array $maps = [];

    /** @var array<string, mixed>|null */
    private ?array $schema = null;

    private static ?self $instance = null;

    public static function get(): self
    {
        return self::$instance ??= new self();
    }

    public function shopEntity(string $entity): string
    {
        return Host::$config['entities'][$entity] ?? $entity;
    }

    public function own(string $entity): bool
    {
        return isset(Host::$config['entities'][$entity]);
    }

    /** @return array<string, mixed> */
    private function schema(): array
    {
        if ($this->schema === null) {
            $shop = Host::shop();
            $file = Host::var('cache/schema-' . preg_replace('/[^A-Za-z0-9]/', '', $shop->id) . '.json');
            $fresh = is_file($file) && filemtime($file) > time() - (Host::dev() ? 60 : 86400);
            $schema = $fresh ? json_decode((string) file_get_contents($file), true) : null;
            if (!\is_array($schema)) {
                $all = $shop->admin('GET', '/_info/entity-schema.json');
                $schema = [];
                $wanted = array_flip(array_values(Host::$config['entities'] ?? []));
                foreach ($all as $name => $entity) {
                    // the plugin's entities and the mapping tables Shopware made for them
                    foreach ($wanted as $own => $_) {
                        if ($name === $own || str_starts_with($name, $own . '_')) {
                            $schema[$name] = $entity['properties'] ?? [];
                        }
                    }
                }
                file_put_contents($file, json_encode($schema));
            }
            $this->schema = $schema;
        }

        return $this->schema;
    }

    public static function forget(string $shopId): void
    {
        @unlink(Host::var('cache/schema-' . preg_replace('/[^A-Za-z0-9]/', '', $shopId) . '.json'));
    }

    private static function relation(AssociationField $field): string
    {
        return match (true) {
            $field instanceof ManyToManyAssociationField => 'many_to_many',
            $field instanceof OneToManyAssociationField => 'one_to_many',
            $field instanceof OneToOneAssociationField => 'one_to_one',
            default => 'many_to_one',
        };
    }

    public static function target(AssociationField $field): EntityDefinition
    {
        return $field instanceof ManyToManyAssociationField ? $field->getToManyReferenceDefinition() : $field->getReferenceDefinition();
    }

    /**
     * An association the plugin joins on a value (a product number) and not on an id. Shopware's own data
     * layer joins on any column; a custom entity only knows foreign keys. So the shop cannot make this join,
     * and the repository makes it: a second search for the other side, put into the rows.
     *
     * @return array{local: string, entity: string, remote: string, many: bool}|null
     */
    public function valueJoin(EntityDefinition $definition, AssociationField $field): ?array
    {
        if ($field instanceof ManyToManyAssociationField || !$this->own($definition->getEntityName())) {
            return null;
        }
        $local = $field instanceof OneToManyAssociationField ? $field->getLocalField() : $field->getStorageName();
        $here = $definition->getFields()->getByStorageName($local);
        $target = self::target($field);
        $there = $target->getFields()->getByStorageName($field->getReferenceField()) ?? $target->getFields()->get($field->getReferenceField());
        if ($here === null || $there === null) {
            return null;
        }
        if ($here instanceof FkField || $here instanceof IdField) {
            // A join on an id is the shop's, unless the custom entity holds the key as a plain value: an
            // association that could not be declared there (to its own entity), whose key was kept.
            $loose = $field instanceof OneToManyAssociationField ? $this->loose($target, $there) : $this->loose($definition, $here);
            if (!$loose) {
                return null;
            }
        }

        return ['local' => $here->getPropertyName(), 'entity' => $target->getEntityName(), 'remote' => $there->getPropertyName(),
            'many' => $field instanceof OneToManyAssociationField];
    }

    /** A foreign key of the plugin's definition that the custom entity has as a plain field, with no association on it. */
    private function loose(EntityDefinition $definition, Field $field): bool
    {
        if (!$field instanceof FkField || !$this->own($definition->getEntityName())) {
            return false;
        }
        $there = $this->schema()[$this->shopEntity($definition->getEntityName())] ?? null;
        $name = $field->getPropertyName();
        if ($there === null || !isset($there[$name]) || ($there[$name]['type'] ?? '') === 'association') {
            return false;
        }
        foreach ($there as $property) {
            if (($property['type'] ?? '') === 'association' && ($property['localField'] ?? null) === $name) {
                return false;
            }
        }

        return true;
    }

    /** @return array{entity: string, props: array<string, string>, back: array<string, string>, lost: array<string, string>, mapping: bool}|null null: one of Shopware's entities, nothing to link */
    public function map(EntityDefinition $definition): ?array
    {
        $name = $definition->getEntityName();
        if (\array_key_exists($name, $this->maps)) {
            return $this->maps[$name];
        }
        if ($definition instanceof MappingEntityDefinition) {
            return $this->maps[$name] = $this->mapping($definition);
        }
        if (!$this->own($name)) {
            return $this->maps[$name] = null;
        }
        $entity = $this->shopEntity($name);
        $there = $this->schema()[$entity] ?? null;
        if ($there === null) {
            throw new Unlinked("The shop has no entity '$entity'. Is the app installed in this shop, and up to date?");
        }
        $props = $lost = $joined = [];
        $fields = iterator_to_array($definition->getFields(), false);
        foreach ($fields as $field) {
            if ($field instanceof AssociationField && $this->valueJoin($definition, $field) !== null) {
                $joined[$field->getPropertyName()] = true;      // not the shop's to resolve, whatever it has of that name
                continue;
            }
            if (isset($there[$field->getPropertyName()])) {
                $props[$field->getPropertyName()] = $field->getPropertyName();
            }
        }
        foreach ($fields as $field) {
            $p = $field->getPropertyName();
            if (isset($props[$p]) || isset($joined[$p]) || !$field instanceof AssociationField) {
                continue;
            }
            $target = $this->shopEntity(self::target($field)->getEntityName());
            $candidates = [];
            foreach ($there as $q => $property) {
                if (($property['type'] ?? '') === 'association' && ($property['relation'] ?? '') === self::relation($field)
                    && ($property['entity'] ?? '') === $target && !\in_array($q, $props, true)) {
                    $candidates[] = $q;
                }
            }
            if (\count($candidates) === 1) {
                $props[$p] = $candidates[0];
            } else {
                $lost[$p] = $candidates ? "the custom entity has several associations to $target" : "the custom entity has no " . self::relation($field) . " association to $target";
            }
        }
        foreach ($fields as $field) {
            $p = $field->getPropertyName();
            if (isset($props[$p]) || !$field instanceof FkField) {
                continue;
            }
            foreach ($fields as $owner) {
                if (($owner instanceof ManyToOneAssociationField || $owner instanceof OneToOneAssociationField)
                    && $owner->getStorageName() === $field->getStorageName() && isset($props[$owner->getPropertyName()])) {
                    $props[$p] = $there[$props[$owner->getPropertyName()]]['localField'] ?? $p;
                }
            }
            if (!isset($props[$p])) {
                $lost[$p] = 'the custom entity has no such foreign key';
            }
        }
        foreach ($fields as $field) {
            $p = $field->getPropertyName();
            if (!isset($props[$p]) && !isset($lost[$p]) && !isset($joined[$p]) && !\in_array($p, ['translated', 'extensions'], true)) {
                $lost[$p] = 'the custom entity has no such field';
            }
        }

        return $this->maps[$name] = ['entity' => $entity, 'props' => $props, 'back' => array_flip($props), 'lost' => $lost, 'mapping' => false];
    }

    /** A mapping table of the plugin is the mapping Shopware made for a many-to-many of the custom entity. */
    private function mapping(MappingEntityDefinition $definition): ?array
    {
        $keys = [];
        $own = false;
        foreach ($definition->getFields() as $field) {
            if ($field instanceof FkField) {
                $reference = $field->getReferenceDefinition()->getEntityName();
                $keys[$field->getPropertyName()] = $this->shopEntity($reference);
                $own = $own || $this->own($reference);
            }
        }
        if (\count($keys) !== 2 || !$own) {
            return null;
        }
        [$pa, $pb] = array_keys($keys);
        foreach ([[$pa, $pb], [$pb, $pa]] as [$local, $reference]) {
            foreach ($this->schema()[$keys[$local]] ?? [] as $property) {
                if (($property['relation'] ?? '') === 'many_to_many' && ($property['entity'] ?? '') === $keys[$reference]) {
                    $props = [$local => $property['local'], $reference => $property['reference']];

                    return ['entity' => $property['mapping'], 'props' => $props, 'back' => array_flip($props), 'lost' => [], 'mapping' => true];
                }
            }
        }

        throw new Unlinked(sprintf("The plugin's table %s connects %s and %s; the shop has no many-to-many between them.",
            $definition->getEntityName(), $keys[$pa], $keys[$pb]));
    }

    private function prop(EntityDefinition $definition, string $prop): string
    {
        $map = $this->map($definition);
        if ($map === null) {
            return $prop;
        }
        if (isset($map['lost'][$prop])) {
            throw new Unlinked(sprintf("%s.%s is not available in the app: %s.", $definition->getEntityName(), $prop, $map['lost'][$prop]));
        }

        return $map['props'][$prop] ?? $prop;
    }

    /** 'lineItems.product.name' as the shop spells it. */
    public function path(EntityDefinition $definition, string $path): string
    {
        $out = [];
        $segments = explode('.', $path);
        if ($segments[0] === $definition->getEntityName()) {
            array_shift($segments);
        }
        foreach ($segments as $i => $segment) {
            $out[] = $definition !== null ? $this->prop($definition, $segment) : $segment;
            $field = $definition?->getFields()->get($segment);
            $definition = $field instanceof AssociationField ? self::target($field) : null;
        }

        return implode('.', $out);
    }

    /**
     * @param array<string, mixed> $criteria as Shopware's CriteriaArrayConverter writes it
     *
     * @return array<string, mixed>
     */
    public function criteria(EntityDefinition $definition, array $criteria): array
    {
        $filters = function (array $list) use (&$filters, $definition): array {
            foreach ($list as &$filter) {
                if (isset($filter['field']) && \is_string($filter['field'])) {
                    $filter['field'] = $this->path($definition, $filter['field']);
                }
                foreach (['queries', 'filter'] as $nested) {
                    if (isset($filter[$nested]) && \is_array($filter[$nested])) {
                        $filter[$nested] = $filters($filter[$nested]);
                    }
                }
                if (isset($filter['query']) && \is_array($filter['query'])) {
                    $filter['query'] = $filters([$filter['query']])[0];
                }
                if (isset($filter['aggregation']) && \is_array($filter['aggregation'])) {
                    $filter['aggregation'] = $filters([$filter['aggregation']])[0];
                }
            }

            return $list;
        };
        foreach (['filter', 'post-filter', 'sort', 'aggregations', 'query'] as $key) {
            if (isset($criteria[$key]) && \is_array($criteria[$key])) {
                $criteria[$key] = $filters($criteria[$key]);
            }
        }
        foreach (['grouping', 'fields'] as $key) {
            if (isset($criteria[$key]) && \is_array($criteria[$key])) {
                $criteria[$key] = array_map(fn ($f) => \is_string($f) ? $this->path($definition, $f) : $f, $criteria[$key]);
            }
        }
        if (isset($criteria['associations']) && \is_array($criteria['associations'])) {
            $mapped = [];
            foreach ($criteria['associations'] as $name => $sub) {
                $field = $definition->getFields()->get($name);
                $mapped[$this->prop($definition, (string) $name)] = $field instanceof AssociationField && \is_array($sub)
                    ? $this->criteria(self::target($field), $sub) : $sub;
            }
            $criteria['associations'] = $mapped;
        }

        return $criteria;
    }

    /**
     * A row the code writes, as the shop takes it.
     *
     * @param array<string, mixed> $row
     *
     * @return array<string, mixed>
     */
    public function payload(EntityDefinition $definition, array $row): array
    {
        $map = $this->map($definition);
        $out = [];
        foreach ($row as $key => $value) {
            $field = \is_string($key) ? $definition->getFields()->get($key) : null;
            if ($map !== null && \is_string($key) && isset($map['lost'][$key])) {
                Host::log(sprintf('%s.%s was written and dropped: %s', $definition->getEntityName(), $key, $map['lost'][$key]));
                continue;
            }
            if ($field instanceof AssociationField && \is_array($value)) {
                $target = self::target($field);
                $value = array_is_list($value) ? array_map(fn ($v) => \is_array($v) ? $this->payload($target, $v) : $v, $value) : $this->payload($target, $value);
            }
            $out[$map['props'][$key] ?? $key] = $value;
        }

        return $out;
    }

    /**
     * A row the shop answered, as the plugin's classes expect it.
     *
     * @param array<string, mixed> $row
     *
     * @return array<string, mixed>
     */
    public function row(EntityDefinition $definition, array $row): array
    {
        $map = $this->map($definition);
        if ($map === null) {
            return $row;
        }
        $out = [];
        foreach ($row as $key => $value) {
            $name = $map['back'][$key] ?? $key;
            $field = $definition->getFields()->get((string) $name);
            if ($field instanceof AssociationField && \is_array($value)) {
                $target = self::target($field);
                $value = array_is_list($value) ? array_map(fn ($v) => \is_array($v) ? $this->row($target, $v) : $v, $value) : $this->row($target, $value);
            }
            $out[$name] = $value;
        }

        return $out;
    }
}
