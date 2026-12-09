<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Symfony\Component\DependencyInjection\Container;
use Zx\Host\Host;
use Zx\Host\Unlinked;

/**
 * Shopware's entity definitions without Shopware's container.
 *
 * The definition classes are plain PHP; what they need is a registry to find each other. Which classes
 * there are is read from the service files Shopware ships, once, and kept in var/cache.
 */
final class Registry extends DefinitionInstanceRegistry
{
    private static ?self $instance = null;

    /** @var array<string, array{class: string, entity: string, salesChannel?: string}> entity name -> classes */
    private array $known;

    /** @var array<string, string> entity class -> entity name */
    private array $byEntity = [];

    /** @var array<string, EntityDefinition> */
    private array $instances = [];

    /** @var array<string, EntityRepository> */
    private array $repositories = [];

    /** @var array<string, EntityDefinition> definitions built from attributes that nobody asked for yet */
    private array $pending = [];

    public static function instance(): self
    {
        return self::$instance ??= new self();
    }

    private function __construct()
    {
        parent::__construct(new Container(), [], []);
        $file = Host::var('cache/definitions.json');
        $known = json_decode((string) @file_get_contents($file), true);
        if (!\is_array($known)) {
            $known = self::scan();
            file_put_contents($file, json_encode($known));
        }
        $this->known = $known;
    }

    /** @return array<string, array{class: string, entity: string, salesChannel?: string}> */
    private static function scan(): array
    {
        $found = [];
        $scratch = \Zx\Host\Shopware::definitions();
        foreach (['shopware.entity.definition' => false, 'shopware.sales_channel.entity.definition' => true] as $tag => $sales) {
            foreach ($scratch->findTaggedServiceIds($tag) as $id => $_) {
                $class = $scratch->getDefinition($id)->getClass() ?: $id;
                if (!class_exists($class) || !is_subclass_of($class, EntityDefinition::class)) {
                    continue;
                }
                try {
                    $definition = new $class();
                    $name = $definition->getEntityName();
                } catch (\Throwable) {
                    continue;       // a definition that needs constructor arguments is not one a plugin can reach
                }
                if ($sales) {
                    if (isset($found[$name])) {
                        $found[$name]['salesChannel'] = $class;
                    }
                } else {
                    $found[$name] = ['class' => $class, 'entity' => self::entityClass($definition)];
                }
            }
        }
        ksort($found);

        return $found;
    }

    private static function entityClass(EntityDefinition $definition): string
    {
        try {
            return $definition->getEntityClass();
        } catch (\Throwable) {
            return \Shopware\Core\Framework\DataAbstractionLayer\Entity::class;      // a mapping table has no class of its own
        }
    }

    /** The plugin's own definitions join Shopware's. */
    public function add(string $class): void
    {
        $definition = new $class();
        $this->known[$definition->getEntityName()] = ['class' => $class, 'entity' => self::entityClass($definition)];
        $this->byEntity = [];
    }

    /**
     * An entity the plugin declares with attributes (#[Entity('name')] on the entity class): Shopware builds
     * its definition from the attributes, and so does the host, with Shopware's own compiler. A many-to-many
     * field brings a mapping along, a translated field a translation.
     *
     * @return list<string> the entity names that joined
     */
    public function addAttribute(string $class): array
    {
        $names = [];
        foreach ((new \Shopware\Core\Framework\DataAbstractionLayer\AttributeEntityCompiler())->compile($class) as $meta) {
            $made = $meta['type'] === 'entity'
                ? [new \Shopware\Core\Framework\DataAbstractionLayer\AttributeEntityDefinition($meta)]
                : [new \Shopware\Core\Framework\DataAbstractionLayer\AttributeMappingDefinition($meta)];
            if ($meta['type'] === 'entity' && array_filter($meta['fields'], static fn (array $f): bool => (bool) ($f['translated'] ?? false)) !== []) {
                $made[] = new \Shopware\Core\Framework\DataAbstractionLayer\AttributeTranslationDefinition($meta);
            }
            foreach ($made as $definition) {
                $name = $definition->getEntityName();
                // every such definition is of the same class: the registry keeps it by its entity name
                $this->pending['attribute:' . $name] = $definition;
                $this->known[$name] = ['class' => 'attribute:' . $name, 'entity' => $definition instanceof \Shopware\Core\Framework\DataAbstractionLayer\AttributeEntityDefinition ? $class : Entity::class];
                $names[] = $name;
            }
        }
        $this->byEntity = [];

        return $names;
    }

    /** @return list<string> */
    public function names(): array
    {
        return array_keys($this->known);
    }

    /** @return list<string> */
    public function salesChannelNames(): array
    {
        return array_keys(array_filter($this->known, static fn (array $k): bool => isset($k['salesChannel'])));
    }

    public function get(string $class): EntityDefinition
    {
        if (isset($this->pending[$class])) {
            $this->instances[$class] = $this->pending[$class];
            unset($this->pending[$class]);
            $this->instances[$class]->compile($this);
        }
        if (!isset($this->instances[$class])) {
            if (!class_exists($class) || !is_subclass_of($class, EntityDefinition::class)) {
                throw new Unlinked("$class is not an entity definition the host knows.");
            }
            $definition = new $class();
            $this->instances[$class] = $definition;
            $definition->compile($this);
        }

        return $this->instances[$class];
    }

    public function getByClassOrEntityName(string $key): EntityDefinition
    {
        return isset($this->known[$key]) ? $this->getByEntityName($key) : $this->get($key);
    }

    public function has(string $name): bool
    {
        return isset($this->known[$name]);
    }

    public function getByEntityName(string $entityName): EntityDefinition
    {
        if (!isset($this->known[$entityName])) {
            throw new Unlinked("There is no entity '$entityName' in this Shopware version or in the plugin.");
        }

        return $this->get($this->known[$entityName]['class']);
    }

    public function salesChannel(string $entityName): EntityDefinition
    {
        return $this->get($this->known[$entityName]['salesChannel'] ?? $this->known[$entityName]['class'] ?? $entityName);
    }

    public function getDefinitions(): array
    {
        return array_map(fn (array $k): EntityDefinition => $this->get($k['class']), $this->known);
    }

    public function getRepository(string $entityName): EntityRepository
    {
        return $this->repositories[$entityName] ??= new Repository($entityName);
    }

    public function getByEntityClass(Entity $entity): ?EntityDefinition
    {
        return $this->byEntityClass($entity::class);
    }

    public function byEntityClass(string $class): ?EntityDefinition
    {
        if ($this->byEntity === []) {
            foreach ($this->known as $name => $k) {
                $this->byEntity[$k['entity']] ??= $name;
            }
        }
        for ($c = $class; $c; $c = get_parent_class($c)) {
            if (isset($this->byEntity[$c]) && $c !== Entity::class && !str_ends_with($c, '\\ArrayEntity')) {
                return $this->getByEntityName($this->byEntity[$c]);
            }
        }

        return null;
    }

    public function register(EntityDefinition $definition, ?string $serviceId = null): void
    {
        $this->instances[$definition::class] = $definition;
        $this->known[$definition->getEntityName()] = ['class' => $definition::class, 'entity' => self::entityClass($definition)];
    }

    public function getSerializer(string $serializerClass): never
    {
        throw new Unlinked('Field serializers write to the database; the host writes through the Admin API.');
    }

    public function getResolver(string $resolverClass): never
    {
        throw new Unlinked('Field resolvers build SQL; the host reads through the Admin API.');
    }

    public function getAccessorBuilder(string $accessorBuilderClass): never
    {
        throw new Unlinked('Field accessors build SQL; the host reads through the Admin API.');
    }
}
