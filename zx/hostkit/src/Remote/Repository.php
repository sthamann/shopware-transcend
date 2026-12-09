<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityCollection;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\EntityWriteResult;
use Shopware\Core\Framework\DataAbstractionLayer\Field\AssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenContainerEvent;
use Shopware\Core\Framework\DataAbstractionLayer\MappingEntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Bucket\TermsAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Metric\AvgAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Metric\CountAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Metric\MaxAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Metric\MinAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Metric\StatsAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Aggregation\Metric\SumAggregation;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\AggregationResultCollection;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Bucket\Bucket;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Bucket\TermsResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Metric\AvgResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Metric\CountResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Metric\MaxResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Metric\MinResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Metric\StatsResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\Metric\SumResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\CriteriaArrayConverter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\EntitySearchResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsAnyFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\IdSearchResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Parser\AggregationParser;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityDeleteEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Field\StorageAware;
use Shopware\Core\Framework\DataAbstractionLayer\Write\CloneBehavior;
use Shopware\Core\Framework\DataAbstractionLayer\Write\Command\DeleteCommand;
use Shopware\Core\Framework\DataAbstractionLayer\Write\Command\InsertCommand;
use Shopware\Core\Framework\DataAbstractionLayer\Write\Command\UpdateCommand;
use Shopware\Core\Framework\DataAbstractionLayer\Write\Command\WriteCommand;
use Shopware\Core\Framework\DataAbstractionLayer\Write\EntityExistence;
use Shopware\Core\Framework\DataAbstractionLayer\Write\Validation\PreWriteValidationEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Write\WriteContext;
use Shopware\Core\Framework\Uuid\Uuid;
use Zx\Host\Host;
use Zx\Host\Revive;
use Zx\Host\Unlinked;

/**
 * An entity repository whose table is in the shop.
 *
 * It is the class the plugin's code asks for, with the same methods. A search becomes a search of the
 * Admin API and comes back as the plugin's own entity classes; a write becomes a sync call.
 *
 * Two things differ from the database, because the sync API only knows "upsert": create() does not fail
 * for a row that exists, and update() creates a row that does not.
 *
 * Before a write, the plugin's listeners see it as Shopware's writer would show it (PreWriteValidationEvent,
 * EntityDeleteEvent), with the commands built from the rows, and may refuse it. That holds for writes
 * made here; a write the shop makes itself does not pass by.
 */
class Repository extends EntityRepository
{
    private ?EntityDefinition $remoteDefinition = null;

    public function __construct(private readonly string $entityName)
    {
        // The parent's collaborators (reader, searcher, version manager) are the database; they stay unset.
    }

    public function getDefinition(): EntityDefinition
    {
        return $this->remoteDefinition ??= Registry::instance()->getByEntityName($this->entityName);
    }

    /** @return array<string, string> */
    public static function headers(Context $context): array
    {
        $headers = ['sw-language-id' => $context->getLanguageId(), 'sw-currency-id' => $context->getCurrencyId()];
        if ($context->considerInheritance()) {
            $headers['sw-inheritance'] = '1';
        }
        if ($context->getVersionId() !== \Shopware\Core\Defaults::LIVE_VERSION) {
            $headers['sw-version-id'] = $context->getVersionId();
        }

        return $headers;
    }

    private function path(): string
    {
        $map = SchemaLink::get()->map($this->getDefinition());

        return str_replace('_', '-', $map['entity'] ?? $this->entityName);
    }

    /**
     * @param list<array{0: list<string>, 1: string, 2: array{local: string, entity: string, remote: string, many: bool}}> $joins
     *        out: associations the shop cannot join, taken out of the request (see SchemaLink::valueJoin)
     *
     * @return array<string, mixed>
     */
    private function body(Criteria $criteria, array &$joins = []): array
    {
        $body = (new CriteriaArrayConverter(new AggregationParser()))->convert($criteria);
        if ($criteria->getIds()) {
            $body['ids'] = array_values($criteria->getIds());
        }
        self::detach($this->getDefinition(), $body, [], $joins);

        return SchemaLink::get()->criteria($this->getDefinition(), $body);
    }

    /**
     * @param array<string, mixed> $body
     * @param list<string> $path
     * @param list<array{0: list<string>, 1: string, 2: array<string, mixed>}> $joins
     */
    private static function detach(EntityDefinition $definition, array &$body, array $path, array &$joins): void
    {
        foreach (array_keys($body['associations'] ?? []) as $name) {
            $field = $definition->getFields()->get((string) $name);
            if ($field !== null && !$field instanceof AssociationField) {
                // a field that is no association ('language.translationCode.code'): Shopware's reader
                // passes over it, its API refuses the criteria
                unset($body['associations'][$name]);
                continue;
            }
            if (!$field instanceof AssociationField) {
                continue;   // not known here: an association another extension adds in the shop
            }
            $join = SchemaLink::get()->valueJoin($definition, $field);
            if ($join !== null) {
                $joins[] = [$path, (string) $name, $join];
                unset($body['associations'][$name]);
            } elseif (\is_array($body['associations'][$name])) {
                self::detach(SchemaLink::target($field), $body['associations'][$name], [...$path, (string) $name], $joins);
            }
        }
        if (($body['associations'] ?? null) === []) {
            unset($body['associations']);
        }
    }

    /** @var \WeakMap<Entity, array<string, mixed>>|null */
    private static ?\WeakMap $asked = null;

    /**
     * The associations an entity was loaded with, as a criteria names them.
     *
     * @return array<string, mixed>
     */
    public static function asked(Entity $entity): array
    {
        return (self::$asked ??= new \WeakMap())[$entity] ?? [];
    }

    /**
     * @param iterable<Entity> $entities
     * @param array<string, mixed> $associations of a criteria, as an array: {name: {associations: {...}}}
     */
    public static function remember(iterable $entities, array $associations): void
    {
        self::$asked ??= new \WeakMap();
        $tree = self::tree($associations);
        foreach ($entities as $entity) {
            self::$asked[$entity] = $tree;
            foreach ($associations as $name => $sub) {
                $child = self::read($entity, (string) $name);
                $children = $child instanceof Entity ? [$child] : ($child instanceof EntityCollection ? $child->getElements() : []);
                if ($children !== []) {
                    self::remember($children, \is_array($sub) && \is_array($sub['associations'] ?? null) ? $sub['associations'] : []);
                }
            }
        }
    }

    /**
     * Only the names: {name: {associations: {...}}}, without filters and sortings.
     *
     * @param array<string, mixed> $associations
     *
     * @return array<string, mixed>
     */
    private static function tree(array $associations): array
    {
        $out = [];
        foreach ($associations as $name => $sub) {
            $below = \is_array($sub) && \is_array($sub['associations'] ?? null) ? self::tree($sub['associations']) : [];
            $out[$name] = $below === [] ? [] : ['associations' => $below];
        }

        return $out;
    }

    private static function read(object $entity, string $property): mixed
    {
        try {
            return $entity instanceof Entity ? $entity->get($property) : null;
        } catch (\Throwable) {
            return null;
        }
    }

    /**
     * Make the joins the shop could not: search the other side by the values found, and put it into the rows.
     *
     * @param iterable<Entity> $entities
     * @param list<array{0: list<string>, 1: string, 2: array{local: string, entity: string, remote: string, many: bool}}> $joins
     */
    private static function join(iterable $entities, Criteria $criteria, Context $context, array $joins): void
    {
        foreach ($joins as [$path, $name, $join]) {
            $parents = [...$entities];
            $asked = $criteria;
            foreach ($path as $step) {
                $asked = $asked->getAssociation($step);
                $next = [];
                foreach ($parents as $parent) {
                    $value = self::read($parent, $step);
                    $next = [...$next, ...($value instanceof Entity ? [$value] : ($value instanceof EntityCollection ? $value->getElements() : []))];
                }
                $parents = array_values($next);
            }
            $values = [];
            foreach ($parents as $parent) {
                $value = self::read($parent, $join['local']);
                if (\is_scalar($value) && $value !== '') {
                    $values[(string) $value] = $value;
                }
            }
            $found = [];
            $repository = Registry::instance()->getRepository($join['entity']);
            if ($values !== []) {
                $other = clone $asked->getAssociation($name);
                $other->addFilter(new EqualsAnyFilter($join['remote'], array_values($values)));
                foreach ($repository->search($other, $context)->getEntities() as $entity) {
                    $found[(string) self::read($entity, $join['remote'])][] = $entity;
                }
            }
            foreach ($parents as $parent) {
                $hits = $found[(string) self::read($parent, $join['local'])] ?? [];
                $class = $repository->getDefinition()->getCollectionClass();
                $parent->assign([$name => $join['many'] ? new $class($hits) : ($hits[0] ?? null)]);
            }
        }
    }

    public function search(Criteria $criteria, Context $context): EntitySearchResult
    {
        $definition = $this->getDefinition();
        if ($definition instanceof MappingEntityDefinition) {
            throw new Unlinked(sprintf("%s is a mapping table; the Admin API reads it only through the entities it connects.", $this->entityName));
        }
        $joins = [];
        $reply = Host::shop()->admin('POST', '/search/' . $this->path(), $this->body($criteria, $joins), self::headers($context));
        $class = $definition->getCollectionClass();
        $entities = new $class();
        foreach ($reply['data'] ?? [] as $row) {
            $entities->add(Revive::object($definition->getEntityClass(), SchemaLink::get()->row($definition, $row), $definition));
        }
        self::remember($entities, (new CriteriaArrayConverter(new AggregationParser()))->convert($criteria)['associations'] ?? []);
        self::join($entities, $criteria, $context, $joins);

        return new EntitySearchResult($this->entityName, (int) ($reply['total'] ?? $entities->count()), $entities,
            self::aggregations($criteria, $reply['aggregations'] ?? []), $criteria, $context);
    }

    public function aggregate(Criteria $criteria, Context $context): AggregationResultCollection
    {
        $body = $this->body($criteria) + ['limit' => 1];
        $reply = Host::shop()->admin('POST', '/search/' . $this->path(), $body, self::headers($context));

        return self::aggregations($criteria, $reply['aggregations'] ?? []);
    }

    /** @param array<string, mixed> $raw */
    public static function aggregations(Criteria $criteria, array $raw): AggregationResultCollection
    {
        $results = new AggregationResultCollection();
        foreach ($criteria->getAggregations() as $aggregation) {
            $name = $aggregation->getName();
            $data = $raw[$name] ?? null;
            if (!\is_array($data)) {
                continue;
            }
            $result = match (true) {
                $aggregation instanceof CountAggregation => new CountResult($name, (int) ($data['count'] ?? 0)),
                $aggregation instanceof SumAggregation => new SumResult($name, (float) ($data['sum'] ?? 0)),
                $aggregation instanceof AvgAggregation => new AvgResult($name, (float) ($data['avg'] ?? 0)),
                $aggregation instanceof MaxAggregation => new MaxResult($name, $data['max'] ?? null),
                $aggregation instanceof MinAggregation => new MinResult($name, $data['min'] ?? null),
                $aggregation instanceof StatsAggregation => new StatsResult($name, $data['min'] ?? null, $data['max'] ?? null, isset($data['avg']) ? (float) $data['avg'] : null, isset($data['sum']) ? (float) $data['sum'] : null),
                $aggregation instanceof TermsAggregation => new TermsResult($name, array_map(
                    static fn (array $b): Bucket => new Bucket((string) ($b['key'] ?? ''), (int) ($b['count'] ?? 0), null), $data['buckets'] ?? [])),
                default => null,
            };
            if ($result !== null) {
                $results->add($result);
            }
        }

        return $results;
    }

    public function searchIds(Criteria $criteria, Context $context): IdSearchResult
    {
        $reply = Host::shop()->admin('POST', '/search-ids/' . $this->path(), $this->body($criteria), self::headers($context));
        $rows = [];
        foreach ($reply['data'] ?? [] as $id) {
            $key = \is_array($id) ? implode('-', $id) : $id;
            $rows[$key] = ['primaryKey' => $id, 'data' => \is_array($id) ? $id : ['id' => $id]];
        }

        return new IdSearchResult((int) ($reply['total'] ?? \count($rows)), $rows, $criteria, $context);
    }

    public function update(array $data, Context $context): EntityWrittenContainerEvent
    {
        return $this->write($data, $context, EntityWriteResult::OPERATION_UPDATE, []);
    }

    public function upsert(array $data, Context $context): EntityWrittenContainerEvent
    {
        // Which of these rows are new? Shopware looks, because only a new row gets the definition's defaults.
        $given = array_values(array_filter(array_map(static fn ($row) => \is_array($row) ? ($row['id'] ?? null) : null, array_values($data))));
        $known = [];
        if ($given !== [] && !$this->getDefinition() instanceof MappingEntityDefinition
            && ($this->getDefinition()->getDefaults() !== [] || Host::linker()->get('event_dispatcher')->hasListeners(PreWriteValidationEvent::class))) {
            $known = $this->searchIds(new Criteria($given), $context)->getIds();
        }

        return $this->write($data, $context, EntityWriteResult::OPERATION_INSERT, $known);
    }

    public function create(array $data, Context $context): EntityWrittenContainerEvent
    {
        return $this->write($data, $context, EntityWriteResult::OPERATION_INSERT, []);
    }

    /**
     * What Shopware's writer adds to a new row: the defaults its definition names, for the row and for the
     * rows written below it. The shop cannot do it; it knows the custom entity, not the plugin's definition.
     *
     * @param array<string, mixed> $row
     *
     * @return array<string, mixed>
     */
    private static function defaults(EntityDefinition $definition, array $row, bool $new): array
    {
        if ($new) {
            $row += $definition->getDefaults();
        }
        foreach ($row as $name => $value) {
            $field = \is_array($value) ? $definition->getFields()->get((string) $name) : null;
            if (!$field instanceof AssociationField) {
                continue;
            }
            $target = SchemaLink::target($field);
            $row[$name] = array_is_list($value)
                ? array_map(static fn ($child) => \is_array($child) ? self::defaults($target, $child, $new || !isset($child['id'])) : $child, $value)
                : self::defaults($target, $value, $new || !isset($value['id']));
        }

        return $row;
    }

    /**
     * @param array<array<string, mixed>> $data
     * @param list<string|array<string, string>> $known ids of rows that exist already
     */
    private function write(array $data, Context $context, string $operation, array $known): EntityWrittenContainerEvent
    {
        $definition = $this->getDefinition();
        $link = SchemaLink::get();
        $map = $link->map($definition);
        $rows = $results = $written = [];
        foreach (array_values($data) as $row) {
            $new = $operation === EntityWriteResult::OPERATION_INSERT && !(isset($row['id']) && \in_array($row['id'], $known, true));
            if (!$definition instanceof MappingEntityDefinition && !isset($row['id'])) {
                $row['id'] = Uuid::randomHex();
            }
            $row = self::defaults($definition, $row, $new);
            $rows[] = $link->payload($definition, $row);
            $key = $definition instanceof MappingEntityDefinition ? array_intersect_key($row, $map['props'] ?? $row) : $row['id'];
            $results[] = new EntityWriteResult($key, $row, $this->entityName, $operation);
            $written[] = [$row, $new];
        }
        $dispatcher = Host::linker()->get('event_dispatcher');
        if ($rows !== [] && !$definition instanceof MappingEntityDefinition && $dispatcher->hasListeners(PreWriteValidationEvent::class)) {
            $commands = [];
            foreach ($written as $i => [$row, $new]) {
                self::commands($definition, $row, $new, '/' . $i, $commands);
            }
            self::validate($commands, $context);
        }
        if ($rows !== []) {
            Host::shop()->admin('POST', '/_action/sync', [
                ['key' => 'write', 'action' => 'upsert', 'entity' => $map['entity'] ?? $this->entityName, 'payload' => $rows],
            ], self::headers($context) + ['fail-on-error' => 'true']);
        }

        return EntityWrittenContainerEvent::createWithWrittenEvents([$this->entityName => $results], $context, []);
    }

    /**
     * The rows of a write as the commands Shopware's writer would make of them: one per row, and one per
     * row written below it. Values are as given, not as the database would hold them.
     *
     * @param array<string, mixed> $row
     * @param list<WriteCommand> $commands
     */
    private static function commands(EntityDefinition $definition, array $row, bool $new, string $path, array &$commands): void
    {
        $payload = [];
        foreach ($row as $name => $value) {
            $field = $definition->getFields()->get((string) $name);
            if ($field instanceof AssociationField) {
                foreach (\is_array($value) ? (array_is_list($value) ? $value : [$value]) : [] as $i => $child) {
                    if (\is_array($child) && !SchemaLink::target($field) instanceof MappingEntityDefinition) {
                        self::commands(SchemaLink::target($field), $child, $new || !isset($child['id']), $path . '/' . $name . '/' . $i, $commands);
                    }
                }
            } elseif ($field instanceof StorageAware && $name !== 'id') {
                $payload[$field->getStorageName()] = $value;
            }
        }
        $id = \is_string($row['id'] ?? null) && Uuid::isValid($row['id']) ? $row['id'] : Uuid::randomHex();
        $existence = new EntityExistence($definition->getEntityName(), ['id' => $id], !$new, false, false, []);
        $key = ['id' => Uuid::fromHexToBytes($id)];
        $commands[] = $new ? new InsertCommand($definition, $payload + $key, $key, $existence, $path) : new UpdateCommand($definition, $payload, $key, $existence, $path);
    }

    /** @param list<WriteCommand> $commands */
    private static function validate(array $commands, Context $context): void
    {
        $writeContext = WriteContext::createFromContext($context);
        Host::linker()->get('event_dispatcher')->dispatch(new PreWriteValidationEvent($writeContext, $commands));
        $writeContext->getExceptions()->tryToThrow();
    }

    public function delete(array $ids, Context $context): EntityWrittenContainerEvent
    {
        $definition = $this->getDefinition();
        $link = SchemaLink::get();
        $map = $link->map($definition);
        $rows = $results = [];
        foreach (array_values($ids) as $row) {
            $rows[] = $link->payload($definition, $row);
            $results[] = new EntityWriteResult($definition instanceof MappingEntityDefinition ? $row : ($row['id'] ?? $row), [], $this->entityName, EntityWriteResult::OPERATION_DELETE);
        }
        $dispatcher = Host::linker()->get('event_dispatcher');
        $deleting = null;
        if ($rows !== [] && !$definition instanceof MappingEntityDefinition
            && ($dispatcher->hasListeners(PreWriteValidationEvent::class) || $dispatcher->hasListeners(EntityDeleteEvent::class))) {
            $commands = [];
            foreach (array_values($ids) as $row) {
                $id = \is_array($row) ? ($row['id'] ?? null) : $row;
                if (\is_string($id) && Uuid::isValid($id)) {
                    $commands[] = new DeleteCommand($definition, ['id' => Uuid::fromHexToBytes($id)], new EntityExistence($this->entityName, ['id' => $id], true, false, false, []));
                }
            }
            self::validate($commands, $context);
            $deleting = EntityDeleteEvent::create(WriteContext::createFromContext($context), $commands);
            $dispatcher->dispatch($deleting);
        }
        if ($rows !== []) {
            try {
                Host::shop()->admin('POST', '/_action/sync', [
                    ['key' => 'delete', 'action' => 'delete', 'entity' => $map['entity'] ?? $this->entityName, 'payload' => $rows],
                ], self::headers($context) + ['fail-on-error' => 'true']);
            } catch (\Throwable $e) {
                $deleting?->error();

                throw $e;
            }
            $deleting?->success();
        }

        return EntityWrittenContainerEvent::createWithDeletedEvents([$this->entityName => $results], $context, []);
    }

    public function createVersion(string $id, Context $context, ?string $name = null, ?string $versionId = null): string
    {
        $reply = Host::shop()->admin('POST', sprintf('/_action/version/%s/%s', $this->path(), $id), array_filter(['versionName' => $name, 'versionId' => $versionId]));

        return (string) ($reply['versionId'] ?? '');
    }

    public function merge(string $versionId, Context $context): void
    {
        Host::shop()->admin('POST', sprintf('/_action/version/merge/%s/%s', $this->path(), $versionId), []);
    }

    public function clone(string $id, Context $context, ?string $newId = null, ?CloneBehavior $behavior = null): EntityWrittenContainerEvent
    {
        $newId ??= Uuid::randomHex();
        Host::shop()->admin('POST', sprintf('/_action/clone/%s/%s', $this->path(), $id), ['overwrites' => ['id' => $newId] + ($behavior?->getOverwrites() ?? []), 'cloneChildren' => $behavior?->cloneChildren() ?? true], self::headers($context));

        return EntityWrittenContainerEvent::createWithWrittenEvents([$this->entityName => [new EntityWriteResult($newId, ['id' => $newId], $this->entityName, EntityWriteResult::OPERATION_INSERT)]], $context, [], true);
    }
}
