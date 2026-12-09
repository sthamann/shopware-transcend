<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\DataAbstractionLayer\EntityTranslationDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Field\DateTimeField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\Field;
use Shopware\Core\Framework\DataAbstractionLayer\Field\FkField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\IdField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\JsonField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\ReferenceVersionField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\StorageAware;
use Shopware\Core\Framework\DataAbstractionLayer\Field\VersionField;
use Shopware\Core\Framework\DataAbstractionLayer\MappingEntityDefinition;
use Zx\Host\Host;
use Zx\Host\Unlinked;

/**
 * What a plugin's migration writes into tables of Shopware (a document type, a mail template, a flow,
 * a custom field set, a number range type, a tax provider), made in the shop through the Admin API, as
 * the app. The migration runs as written against the host's database; its statements on tables of
 * Shopware are taken aside and read here:
 *
 *   INSERT [IGNORE] INTO table (columns) VALUES (...), (...)   rows, upserted; IGNORE skips ids the shop has
 *   REPLACE INTO table ...                                      rows, upserted
 *   UPDATE table SET column = value, ... WHERE id = ...         the rows the WHERE names by id or by equal columns;
 *                                                               a value MySQL computes (JSON_MERGE_PATCH(...)) is
 *                                                               read back from the host's copy, where it ran too
 *   ALTER TABLE table ADD COLUMN ... | ADD INDEX ... | ADD CONSTRAINT ... FOREIGN KEY ...
 *                                                               made in the shop's table for the app (ZX bus)
 *
 * A value is a parameter, UNHEX(...), a literal, NULL or a time function. Rows of a translation table go
 * to their entity's translations. What does not have this shape (a DROP, INSERT ... SELECT, a
 * mapping table, a WHERE with other conditions) is refused with its text: the migration is noted as not
 * carried, and the rest of the plugin goes on.
 */
final class MigrationReplay
{
    /** @var list<array{entity: string, rows: list<array<string, mixed>>, ignore: bool}|array{schema: string}|array{computed: string, columns: list<string>, where: array<string, mixed>}> what is to be written, in order */
    private array $ops = [];

    /**
     * @param (\Closure(string, list<mixed>): list<array<string, mixed>>)|null $local reads the host's copy of
     *        a table of Shopware, after the migration's statement ran on it
     */
    public function __construct(private readonly ?\Closure $local = null)
    {
    }

    /**
     * A statement of the migration, read now (so that one that cannot be carried fails where it is
     * made) and written to the shop when the migration ends.
     *
     * @param array<int|string, mixed> $params
     */
    public function take(string $sql, array $params): void
    {
        $this->one($sql, $params);
    }

    /**
     * Everything taken, made in the shop. Rows for the same entity and id are one row (an entity and
     * then its translations, as a migration inserts them, are created together, so that a required
     * translated field is there).
     *
     * @return int rows written
     */
    public function apply(): int
    {
        // rows of one entity are written together, where it was first written to: a migration inserts
        // a mail template type, then a mail template, then the translations of both
        $merged = [];
        $written = 0;
        foreach ($this->ops as $op) {
            if (isset($op['schema'])) {
                // columns first: a row of the same migration may fill them
                $answer = Host::shop()->admin('POST', '/_action/zx-bus/schema', ['sql' => $op['schema']]);
                foreach ((array) ($answer['changes'] ?? []) as $change) {
                    Host::log(sprintf('replica: %s %s %s in the shop', $change['made'] ?? false ? 'added' : 'kept', $change['kind'] ?? '?', $change['name'] ?? '?'));
                    ++$written;
                }
                continue;
            }
            if (isset($op['computed'])) {
                $op = $this->computed($op);
                if ($op === null) {
                    continue;
                }
            }
            if (!isset($merged[$op['entity']])) {
                $merged[$op['entity']] = $op;
                continue;
            }
            foreach ($op['rows'] as $row) {
                $merged[$op['entity']]['rows'][] = $row;
            }
        }
        foreach ($merged as $op) {
            $written += $this->sync($op['entity'], self::byId($op['rows']), $op['ignore']);
        }
        $this->ops = [];

        return $written;
    }

    /** Rows of one entity with the same id as one row; translations joined. @param list<array<string, mixed>> $rows @return list<array<string, mixed>> */
    private static function byId(array $rows): array
    {
        $out = [];
        foreach ($rows as $row) {
            $id = $row['id'] ?? null;
            if (!\is_string($id)) {
                $out[] = $row;
                continue;
            }
            if (!isset($out[$id])) {
                $out[$id] = $row;
                continue;
            }
            $translations = array_merge((array) ($out[$id]['translations'] ?? []), (array) ($row['translations'] ?? []));
            $out[$id] = $row + $out[$id];
            if ($translations !== []) {
                $out[$id]['translations'] = $translations;
            }
        }

        return array_values($out);
    }

    /** @param array<int|string, mixed> $params */
    private function one(string $sql, array $params): int
    {
        $tokens = self::tokens($sql);
        $p = new Cursor($tokens, $params);
        $verb = strtoupper($p->word());
        if ($verb === 'INSERT' || $verb === 'REPLACE') {
            $ignore = false;
            while (\in_array(strtoupper($p->peek()), ['IGNORE', 'LOW_PRIORITY', 'DELAYED', 'HIGH_PRIORITY'], true)) {
                $ignore = $ignore || strtoupper($p->word()) === 'IGNORE';
            }
            if (strtoupper($p->peek()) === 'INTO') {
                $p->word();
            }
            $table = $p->name();
            $columns = [];
            $p->expect('(');
            do {
                $columns[] = $p->name();
            } while ($p->accept(','));
            $p->expect(')');
            if (!\in_array(strtoupper($p->word()), ['VALUES', 'VALUE'], true)) {
                throw new Unlinked('a migration inserts into ' . $table . ' from a SELECT: ' . self::short($sql));
            }
            $rows = [];
            do {
                $p->expect('(');
                $row = [];
                foreach ($columns as $i => $column) {
                    if ($i > 0) {
                        $p->expect(',');
                    }
                    $row[$column] = $p->value();
                }
                $p->expect(')');
                $rows[] = $row;
            } while ($p->accept(','));
            if (strtoupper($p->peek()) === 'ON') {
                $ignore = false; // ON DUPLICATE KEY UPDATE: the row as given wins, as an upsert
            }

            return $this->write($table, $rows, $ignore && $verb === 'INSERT');
        }
        if ($verb === 'UPDATE') {
            $table = $p->name();
            if (strtoupper($p->word()) !== 'SET') {
                throw new Unlinked('a migration updates ' . $table . ' in a way that is not read: ' . self::short($sql));
            }
            $set = [];
            $computed = [];
            do {
                $column = $p->name();
                $p->expect('=');
                $mark = $p->mark();
                try {
                    $set[$column] = $p->value();
                    if (!\in_array(strtoupper($p->peek()), [',', 'WHERE', ';', ''], true)) {
                        throw new Unlinked('an expression');
                    }
                } catch (Unlinked $e) {
                    // an expression (JSON_MERGE_PATCH(configuration_value, ?), CONCAT(...)): MySQL works it out
                    // on the host's copy, where the statement runs as well; the rows are read back from there
                    if ($this->local === null) {
                        throw $e;
                    }
                    $p->reset($mark);
                    $p->skip();
                    unset($set[$column]);
                    $computed[] = $column;
                }
            } while ($p->accept(','));
            $where = [];
            if (strtoupper($p->peek()) === 'WHERE') {
                $p->word();
                do {
                    $column = $p->name();
                    $p->expect('=');
                    $where[$column] = $p->value();
                } while (strtoupper($p->peek()) === 'AND' && $p->word() !== '');
            }
            if (!$p->done()) {
                throw new Unlinked('a migration updates ' . $table . ' with a condition that is not read: ' . self::short($sql));
            }
            if ($computed !== []) {
                $this->ops[] = ['computed' => $table, 'columns' => array_merge(array_keys($set), $computed), 'where' => $where];

                return 1;
            }

            return $this->update($table, $set, $where);
        }
        if ($verb === 'ALTER') {
            // a column, index or foreign key added to a table of the shop: made there by the bus for the
            // app (only what adds; the shop says what it does not take)
            $this->ops[] = ['schema' => $sql];

            return 0;
        }
        throw new Unlinked('a migration changes ' . self::short($sql) . ': only rows and added columns or indexes can be carried into the shop');
    }

    /** @param list<array<string, mixed>> $rows */
    private function write(string $table, array $rows, bool $ignore): int
    {
        $registry = Registry::instance();
        $definition = $registry->getByEntityName($table);
        if ($definition instanceof MappingEntityDefinition) {
            throw new Unlinked('a migration writes the mapping table ' . $table);
        }
        if ($definition instanceof EntityTranslationDefinition) {
            $parent = $definition->getParentDefinition();
            $key = $parent->getEntityName() . '_id';
            $payload = [];
            foreach ($rows as $row) {
                $id = self::hex($row[$key] ?? null);
                if ($id === null) {
                    continue;
                }
                $translation = $this->payload($definition, $row);
                unset($translation[(string) self::property($definition, $key)]);
                $payload[$id]['id'] = $id;
                $payload[$id]['translations'][] = $translation;
            }

            $this->ops[] = ['entity' => $parent->getEntityName(), 'rows' => array_values($payload), 'ignore' => false];

            return \count($payload);
        }
        $payload = array_map(fn (array $row): array => $this->payload($definition, $row), $rows);
        $this->ops[] = ['entity' => $table, 'rows' => $payload, 'ignore' => $ignore];

        return \count($payload);
    }

    /** @param array<string, mixed> $set @param array<string, mixed> $where */
    private function update(string $table, array $set, array $where): int
    {
        $definition = Registry::instance()->getByEntityName($table);
        unset($where['version_id']);
        if (isset($where['id']) && \count($where) === 1) {
            $ids = [self::hex($where['id'])];
        } else {
            $filter = [];
            foreach ($where as $column => $value) {
                $property = self::property($definition, $column) ?? throw new Unlinked('a migration updates ' . $table . ' where ' . $column . ', which is no field');
                $filter[] = ['type' => 'equals', 'field' => $property, 'value' => self::convert($definition->getFields()->get($property), $value)];
            }
            $ids = (array) (Host::shop()->admin('POST', '/search-ids/' . str_replace('_', '-', $table), ['filter' => $filter, 'limit' => 500])['data'] ?? []);
        }
        $changes = $this->payload($definition, $set);
        $payload = [];
        foreach (array_filter($ids) as $id) {
            $payload[] = ['id' => $id] + $changes;
        }
        $this->ops[] = ['entity' => $table, 'rows' => $payload, 'ignore' => false];

        return \count($payload);
    }

    /**
     * An UPDATE whose values MySQL computed: the rows it changed, read from the host's copy of the table.
     *
     * @param array{computed: string, columns: list<string>, where: array<string, mixed>} $op
     *
     * @return array{entity: string, rows: list<array<string, mixed>>, ignore: bool}|null
     */
    private function computed(array $op): ?array
    {
        $table = $op['computed'];
        $definition = Registry::instance()->getByEntityName($table);
        $conditions = [];
        $values = [];
        foreach ($op['where'] as $column => $value) {
            $conditions[] = '`' . str_replace('`', '', (string) $column) . '` = ?';
            $values[] = \is_array($value) && isset($value['unhex']) ? (string) hex2bin((string) $value['unhex']) : $value;
        }
        $columns = implode(', ', array_map(static fn (string $c): string => '`' . str_replace('`', '', $c) . '`', array_unique(['id', ...$op['columns']])));
        $rows = ($this->local)('SELECT ' . $columns . ' FROM `' . $table . '`' . ($conditions !== [] ? ' WHERE ' . implode(' AND ', $conditions) : ''), $values);
        if ($rows === []) {
            return null;
        }

        return ['entity' => $table, 'rows' => array_map(fn (array $row): array => $this->payload($definition, $row), $rows), 'ignore' => false];
    }

    /** @param list<array<string, mixed>> $payload */
    private function sync(string $entity, array $payload, bool $ignore): int
    {
        if ($payload === []) {
            return 0;
        }
        if ($ignore) {
            $ids = array_values(array_filter(array_map(static fn (array $row) => $row['id'] ?? null, $payload)));
            if ($ids !== []) {
                $have = (array) (Host::shop()->admin('POST', '/search-ids/' . str_replace('_', '-', $entity), ['ids' => $ids, 'limit' => \count($ids)])['data'] ?? []);
                $payload = array_values(array_filter($payload, static fn (array $row) => !\in_array($row['id'] ?? null, $have, true)));
            }
        }
        if ($payload === []) {
            return 0;
        }
        Host::shop()->admin('POST', '/_action/sync', [['action' => 'upsert', 'entity' => $entity, 'payload' => $payload]], ['single-operation' => '1']);

        return \count($payload);
    }

    /** A row by its columns, as the Admin API takes it by fields. @param array<string, mixed> $row @return array<string, mixed> */
    private function payload(\Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition $definition, array $row): array
    {
        $out = [];
        foreach ($row as $column => $value) {
            if (\in_array($column, ['created_at', 'updated_at', 'version_id'], true) || str_ends_with($column, '_version_id')) {
                continue;
            }
            $property = self::property($definition, $column);
            if ($property === null) {
                throw new Unlinked(sprintf('a migration writes %s.%s, which is no field of the entity', $definition->getEntityName(), $column));
            }
            $out[$property] = self::convert($definition->getFields()->get($property), $value);
        }

        return $out;
    }

    private static function property(\Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition $definition, string $column): ?string
    {
        foreach ($definition->getFields() as $field) {
            if ($field instanceof StorageAware && $field->getStorageName() === $column) {
                return $field->getPropertyName();
            }
        }

        return null;
    }

    private static function convert(?Field $field, mixed $value): mixed
    {
        if ($value === null) {
            return null;
        }
        if ($field instanceof IdField || $field instanceof FkField || $field instanceof ReferenceVersionField || $field instanceof VersionField) {
            return self::hex($value);
        }
        if ($field instanceof JsonField && \is_string($value)) {
            $decoded = json_decode($value, true) ?? $value;
            if ($field instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\ConfigJsonField && \is_array($decoded) && \array_key_exists('_value', $decoded)) {
                return $decoded['_value'];   // stored as {"_value": ...}; the field wraps what it is given
            }

            return $decoded;
        }
        if ($field instanceof DateTimeField && $value instanceof \DateTimeInterface) {
            return $value->format(\DateTimeInterface::ATOM);
        }
        if ($field instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\BoolField) {
            return (bool) $value;
        }
        if ($field instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\IntField) {
            return (int) $value;
        }
        if ($field instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\FloatField) {
            return (float) $value;
        }

        return $value;
    }

    /** An id as the Admin API takes it: 32 hex digits, from bytes, a hex string or a value of UNHEX. */
    private static function hex(mixed $value): ?string
    {
        if (\is_array($value) && isset($value['unhex'])) {
            return strtolower((string) $value['unhex']);
        }
        if (!\is_string($value)) {
            return null;
        }
        if (\strlen($value) === 16 && !ctype_print($value)) {
            return bin2hex($value);
        }

        return preg_match('/^[0-9a-f]{32}$/i', $value) ? strtolower($value) : bin2hex($value);
    }

    /** @return list<string> */
    private static function tokens(string $sql): array
    {
        preg_match_all('/\'(?:[^\'\\\\]|\\\\.|\'\')*\'|"(?:[^"\\\\]|\\\\.)*"|`[^`]*`|:[A-Za-z_][A-Za-z0-9_]*|\?|-?\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_.]*|[(),=]|\S/s', $sql, $m);

        return $m[0];
    }

    private static function short(string $sql): string
    {
        return substr(trim((string) preg_replace('/\s+/', ' ', $sql)), 0, 100);
    }
}

/** Reads a statement's tokens, with its parameters by position and by name. @internal */
final class Cursor
{
    private int $at = 0;

    private int $positional = 0;

    /** @param list<string> $tokens @param array<int|string, mixed> $params */
    public function __construct(private readonly array $tokens, private readonly array $params)
    {
    }

    public function peek(): string
    {
        return $this->tokens[$this->at] ?? '';
    }

    public function word(): string
    {
        return $this->tokens[$this->at++] ?? '';
    }

    public function done(): bool
    {
        return $this->at >= \count($this->tokens) || $this->peek() === ';';
    }

    /** @return array{0: int, 1: int} */
    public function mark(): array
    {
        return [$this->at, $this->positional];
    }

    /** @param array{0: int, 1: int} $mark */
    public function reset(array $mark): void
    {
        [$this->at, $this->positional] = $mark;
    }

    /** Past one expression: to the next ',' or WHERE outside of parentheses, counting its '?'. */
    public function skip(): void
    {
        $depth = 0;
        while (!$this->done()) {
            $t = $this->peek();
            if ($depth === 0 && ($t === ',' || strtoupper($t) === 'WHERE')) {
                return;
            }
            $depth += $t === '(' ? 1 : ($t === ')' ? -1 : 0);
            if ($t === '?') {
                ++$this->positional;
            }
            ++$this->at;
        }
    }

    public function accept(string $token): bool
    {
        if ($this->peek() === $token) {
            ++$this->at;

            return true;
        }

        return false;
    }

    public function expect(string $token): void
    {
        if (!$this->accept($token)) {
            throw new Unlinked(sprintf('a migration statement is not read: "%s" where "%s" was expected', $this->peek(), $token));
        }
    }

    public function name(): string
    {
        return trim($this->word(), '`');
    }

    public function value(): mixed
    {
        $t = $this->word();
        $upper = strtoupper($t);
        if ($t === '?') {
            return $this->params[$this->positional++] ?? null;
        }
        if (str_starts_with($t, ':')) {
            return $this->params[substr($t, 1)] ?? null;
        }
        if ($upper === 'NULL') {
            return null;
        }
        if ($upper === 'TRUE' || $upper === 'FALSE') {
            return $upper === 'TRUE';
        }
        if (\in_array($upper, ['UTC_TIMESTAMP', 'NOW', 'CURRENT_TIMESTAMP', 'CURRENT_TIMESTAMP3'], true)) {
            if ($this->accept('(')) {
                while (!$this->accept(')')) {
                    $this->word();
                }
            }

            return (new \DateTimeImmutable('now', new \DateTimeZone('UTC')))->format('Y-m-d H:i:s.v');
        }
        if ($upper === 'UNHEX') {
            $this->expect('(');
            $inner = $this->value();
            $this->expect(')');

            return ['unhex' => \is_string($inner) ? $inner : ''];
        }
        if ($t !== '' && ($t[0] === '\'' || $t[0] === '"')) {
            return stripcslashes(str_replace("''", "'", substr($t, 1, -1)));
        }
        if (is_numeric($t)) {
            return str_contains($t, '.') ? (float) $t : (int) $t;
        }
        throw new Unlinked('a migration statement has a value that is not read: ' . $t);
    }
}
