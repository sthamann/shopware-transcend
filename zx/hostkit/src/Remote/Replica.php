<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Doctrine\DBAL\Cache\QueryCacheProfile;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\DriverManager;
use Doctrine\DBAL\Result;
use Doctrine\DBAL\Statement;
use Doctrine\DBAL\Tools\DsnParser;
use Shopware\Core\Framework\DataAbstractionLayer\Dbal\SchemaBuilder;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Field\BoolField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\Field;
use Shopware\Core\Framework\DataAbstractionLayer\Field\Flag\Runtime;
use Shopware\Core\Framework\DataAbstractionLayer\Field\FloatField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\IntField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\JsonField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\StorageAware;
use Shopware\Core\Framework\DataAbstractionLayer\MappingEntityDefinition;
use Zx\Host\Host;
use Zx\Host\Unlinked;

/**
 * SQL of the plugin.
 *
 * A cloud shop gives no SQL to anyone. But the plugin's SQL does not have to run in the shop: it has
 * to run on the tables it names, with what is in them now. So the host has a database of its own, one
 * per shop, and this connection to it. Before a statement runs, the tables it names are brought up to
 * date from the shop through the Admin API: all rows the first time, the changed ones after that.
 * Then the statement runs as the plugin wrote it, on MySQL.
 *
 *  - A table of Shopware: mirrored, read only. A statement that writes to one is refused: the rows are
 *    the shop's, and the way to them is a repository.
 *  - A table of an entity of the plugin: mirrored, and written through. The statement runs on the copy
 *    as it is; the rows it deleted, added or changed there are then written to the shop, where they
 *    live in a custom entity. Inside a transaction that happens when it commits.
 *  - A table only the plugin knows (its migrations make it, no entity describes it): it lives here,
 *    and is read and written here.
 */
class Replica extends Connection
{
    /** Rows per call. Shopware's Admin API gives 100 at most unless the shop is configured otherwise. */
    private const PAGE = 100;

    private const WRITES = ['INSERT', 'UPDATE', 'DELETE', 'REPLACE', 'TRUNCATE', 'ALTER', 'DROP', 'CREATE', 'RENAME'];

    /** Writes that change rows, and so can be carried to the shop row by row. */
    private const ROWS = ['INSERT', 'UPDATE', 'DELETE', 'REPLACE'];

    private ?string $database = null;

    private bool $quiet = false;

    /** While a migration runs: its writes to tables of Shopware, for the shop */
    private ?MigrationReplay $replay = null;

    /** @var array<string, true> tables brought up to date in this process */
    private array $fresh = [];

    /** @var list<array{0: string, 1: int, 2: int}> entity, rows fetched, calls */
    public array $synced = [];

    /**
     * What the plugin's SQL changed in tables of its entities and the shop does not have yet.
     *
     * @var array<string, array{gone: array<string, true>, new: array<string, true>, set: array<string, array<string, true>>}>
     */
    private array $pending = [];

    public static function configured(): bool
    {
        return (string) getenv('ZX_DATABASE_URL') !== '';
    }

    /** The connection of this process, once opened (the plugin's Connection service). */
    private static ?self $current = null;

    private ?Connection $sideConnection = null;

    /** Inside a synchronous hook: the plugin's statements of one round form one transaction. */
    private bool $scoped = false;

    /**
     * A hook begins: what the plugin writes to its tables from now on is kept only if the round ends
     * with an answer. A round that stops to ask the shop (Pending) runs again from the start, and must
     * not have written twice.
     */
    public static function beginRound(): void
    {
        if (self::$current !== null) {
            self::$current->scoped = true;
        }
    }

    /** The round ended: kept when it answered, undone when it asked or failed. */
    public static function endRound(bool $keep): void
    {
        $c = self::$current;
        if ($c === null) {
            return;
        }
        $c->scoped = false;
        if ($c->isTransactionActive()) {
            $keep ? $c->commit() : $c->rollBack();
        }
    }

    /**
     * A second session on the same database, for the mirror's own work (creating a table, copying
     * rows): MySQL commits an open transaction at a CREATE TABLE, and the plugin's round must not be
     * committed by the mirror.
     */
    private function side(): Connection
    {
        if ($this->sideConnection === null) {
            $params = $this->getParams();
            unset($params['wrapperClass']);
            $this->sideConnection = DriverManager::getConnection($params);
            // never wait long for a lock a transaction of the plugin holds on the first session: say so instead
            $this->sideConnection->executeStatement('SET SESSION lock_wait_timeout = 15, innodb_lock_wait_timeout = 15');
            if ($this->database !== null) {
                $this->sideConnection->executeStatement('USE `' . $this->database . '`');
            }
        }

        return $this->sideConnection;
    }

    public static function open(): self
    {
        $params = (new DsnParser(['mysql' => 'pdo_mysql', 'mariadb' => 'pdo_mysql']))->parse((string) getenv('ZX_DATABASE_URL'));
        $params['wrapperClass'] = self::class;
        $params['charset'] ??= 'utf8mb4';
        // the name in the address is the prefix of the databases: there is one per shop, made when it is first used
        $params['zxPrefix'] = (string) ($params['dbname'] ?? 'zx');
        unset($params['dbname']);
        // the session as Shopware sets it up: its SQL, and so the plugin's, counts on it
        $params['driverOptions'][\PDO::ATTR_STRINGIFY_FETCHES] = true;
        // Read committed: the mirror fills and makes tables on a second session while a transaction of the
        // plugin is open here. With MySQL's default the transaction would not see those rows, and would fail
        // on a table made after its first read ("Table definition has changed").
        $params['driverOptions'][\PDO::MYSQL_ATTR_INIT_COMMAND] = "SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci, @@session.time_zone = '+00:00', @@group_concat_max_len = 320000, "
            . "@@session.transaction_isolation = 'READ-COMMITTED', sql_mode = (SELECT REPLACE(@@sql_mode, 'ONLY_FULL_GROUP_BY', ''))";
        $connection = DriverManager::getConnection($params);
        \assert($connection instanceof self);

        return self::$current = $connection;
    }

    public function executeQuery(string $sql, array $params = [], array $types = [], ?QueryCacheProfile $qcp = null): Result
    {
        $own = $this->before($sql, $params);
        if ($own === true) {
            return $this->local(fn () => parent::executeQuery($sql, $params, $types, $qcp), fn () => parent::executeQuery('SELECT NULL FROM DUAL WHERE 1 = 0'));
        }

        return $own === false ? parent::executeQuery($sql, $params, $types, $qcp) : $this->carry($own, fn () => parent::executeQuery($sql, $params, $types, $qcp));
    }

    public function executeStatement(string $sql, array $params = [], array $types = []): int|string
    {
        $own = $this->before($sql, $params);
        if ($own === true) {
            return $this->local(fn () => parent::executeStatement($sql, $params, $types), fn () => 1);
        }

        return $own === false ? parent::executeStatement($sql, $params, $types) : $this->carry($own, fn () => parent::executeStatement($sql, $params, $types));
    }

    public function prepare(string $sql): Statement
    {
        $own = $this->before($sql);

        return !\is_string($own) ? parent::prepare($sql) : new ReplicaStatement($this, $this->connect()->prepare($sql), $sql, $own);
    }

    public function beginTransaction(): void
    {
        // The database is made and entered before, not inside: MySQL ends an open transaction, silently, at the
        // first statement that makes a database or a table.
        if (!$this->quiet && !$this->isTransactionActive()) {
            $this->enter();
        }
        parent::beginTransaction();
    }

    public function commit(): void
    {
        parent::commit();
        if (!$this->isTransactionActive()) {
            $this->settle();
        }
    }

    public function rollBack(): void
    {
        parent::rollBack();
        if (!$this->isTransactionActive()) {
            $this->pending = [];
        }
    }

    /**
     * Names in the place of a table, in the order they appear.
     *
     * @return list<string>
     */
    public static function tables(string $sql): array
    {
        $sql = (string) preg_replace(['/\'(?:[^\'\\\\]|\\\\.)*\'/s', '/"(?:[^"\\\\]|\\\\.)*"/s', '/--[^\n]*/', '#/\*.*?\*/#s'], ["''", '""', '', ''], $sql);
        preg_match_all('/\b(?:FROM|JOIN|INTO|UPDATE|TABLE(?:\s+IF\s+(?:NOT\s+)?EXISTS)?)\s+`?([A-Za-z_][A-Za-z0-9_]*)`?/i', $sql, $m);

        return array_values(array_unique(array_filter($m[1], static fn (string $name): bool => !\in_array(strtoupper($name), ['SELECT', 'SET', 'DUAL', 'LATERAL'], true))));
    }

    /**
     * A statement taken for the shop, run on the copy too. What the copy does not take (a column it
     * lacks) does not stop the migration: the shop is what counts.
     *
     * @template T
     * @param \Closure(): T $run
     * @param \Closure(): T $otherwise
     * @return T
     */
    private function local(\Closure $run, \Closure $otherwise): mixed
    {
        $this->quiet = true;
        try {
            return $run();
        } catch (\Throwable) {
            return $otherwise();
        } finally {
            $this->quiet = false;
        }
    }

    /** Reads the copy here as it is, without bringing anything up to date first. */
    private function reader(): \Closure
    {
        return function (string $sql, array $params): array {
            $quiet = $this->quiet;
            $this->quiet = true;
            try {
                return parent::fetchAllAssociative($sql, $params);
            } finally {
                $this->quiet = $quiet;
            }
        };
    }

    /**
     * Brings the tables a statement names up to date.
     *
     * @param array<int|string, mixed> $params
     * @return string|bool the table of an entity of the plugin the statement writes to; true when the
     *                     statement was taken aside for the shop (a migration's row for a table of Shopware)
     */
    private function before(string $sql, array $params = []): string|bool
    {
        if ($this->quiet) {
            return false;
        }
        $this->enter();
        $verb = strtoupper((string) strtok(ltrim($sql, " \t\r\n("), " \t\r\n"));
        $write = \in_array($verb, self::WRITES, true);
        $registry = Registry::instance();
        $pending = null;
        $own = false;
        foreach (self::tables($sql) as $position => $table) {
            if (!$registry->has($table)) {
                continue;                  // a table of the plugin alone: it lives here
            }
            if ($this->replay !== null && SchemaLink::get()->own($table)) {
                // A migration and a table of the plugin: it makes the table, changes it, and converts the rows
                // of an older version in it. That history is replayed on the empty table, as in a new shop.
                // The shop's rows are of today's version and come in when the last migration has run:
                // read here, they would be converted once more, and written here, carried back like that.
                continue;
            }
            $mine = $write && $position === 0 && SchemaLink::get()->own($table);
            if ($write && $position === 0 && $this->replay !== null && !$mine) {
                // a migration's row for a table of Shopware: made in the shop when the migration ends, and
                // written to the copy here as well, so that the migration reads back what it wrote
                $this->replay->take($sql, $params);
                $this->sync($table);

                return true;
            }
            if ($write && $position === 0) {
                $short = substr(trim((string) preg_replace('/\s+/', ' ', $sql)), 0, 80);
                if (!$mine) {
                    throw new Unlinked(sprintf("The plugin's SQL writes to %s (%s ...). That table is the shop's: the host has a copy to read from. Write through the repository of the entity.", $table, $short));
                }
                if (!\in_array($verb, self::ROWS, true)) {
                    throw new Unlinked(sprintf("The plugin's SQL changes the table %s itself (%s ...). Its rows live in a custom entity of the app in the shop; the fields of that entity are set when the app is built.", $table, $short));
                }
                $keys = $registry->getByEntityName($table)->getPrimaryKeys();
                if ($keys->count() !== 1 || $keys->first()->getStorageName() !== 'id') {
                    throw new Unlinked(sprintf("The plugin's SQL writes to %s (%s ...), whose rows have no single id. The host carries such writes to the shop by id; write through the repository of the entity.", $table, $short));
                }
                $own = $table;
            }
            try {
                $this->sync($table);
            } catch (\Zx\Host\Pending $p) {
                $pending ??= $p;          // ask for every table of the statement in the same round
            }
        }
        if ($pending !== null) {
            throw $pending;
        }
        if ($this->scoped && !$this->isTransactionActive()) {
            $this->quiet = true;
            try {
                $this->beginTransaction();
            } finally {
                $this->quiet = false;
            }
        }

        return $own;
    }

    /**
     * Runs a statement that writes to the table of an entity of the plugin, and notes what it did there.
     *
     * The statement is not read: it may join, select into, or update on a condition only MySQL can
     * weigh. The table is compared before and after instead: rows gone, rows new, and the columns that
     * differ in the rows that stayed. That is what goes to the shop.
     *
     * @internal for ReplicaStatement
     */
    public function carry(string $table, callable $run): mixed
    {
        $quiet = fn (callable $work): mixed => $this->quietly($work);
        $quiet(function () use ($table): void {
            parent::executeStatement('DROP TEMPORARY TABLE IF EXISTS zx_before');
            // LIKE, not AS SELECT: that would write the default of a binary column anew, and MySQL refuses its own text
            parent::executeStatement('CREATE TEMPORARY TABLE zx_before LIKE `' . $table . '`');
            parent::executeStatement('INSERT INTO zx_before SELECT * FROM `' . $table . '`');
        });
        $result = $run();
        $quiet(function () use ($table): void {
            $change = $this->pending[$table] ?? ['gone' => [], 'new' => [], 'set' => []];
            $columns = array_values(array_diff(array_keys($this->columns($table)), ['id']));
            foreach (parent::executeQuery('SELECT LOWER(HEX(b.id)) FROM zx_before b LEFT JOIN `' . $table . '` a ON a.id = b.id WHERE a.id IS NULL')->fetchFirstColumn() as $id) {
                $change['gone'][(string) $id] = true;
                unset($change['set'][(string) $id]);
            }
            foreach (parent::executeQuery('SELECT LOWER(HEX(a.id)) FROM `' . $table . '` a LEFT JOIN zx_before b ON a.id = b.id WHERE b.id IS NULL')->fetchFirstColumn() as $id) {
                $change['new'][(string) $id] = true;
                $change['set'][(string) $id] = array_fill_keys($columns, true);
                unset($change['gone'][(string) $id]);
            }
            if ($columns !== []) {
                // as bytes: the table's collation would call 'a' and 'A' the same
                $differs = array_map(static fn (string $c): string => "NOT (CAST(a.`$c` AS BINARY) <=> CAST(b.`$c` AS BINARY))", $columns);
                $select = implode(', ', array_map(static fn (string $c, string $d): string => "$d AS `$c`", $columns, $differs));
                foreach (parent::executeQuery('SELECT LOWER(HEX(a.id)) AS `zx id`, ' . $select . ' FROM `' . $table . '` a JOIN zx_before b ON a.id = b.id WHERE ' . implode(' OR ', $differs))->fetchAllAssociative() as $row) {
                    $id = (string) $row['zx id'];
                    unset($row['zx id']);
                    $change['set'][$id] = ($change['set'][$id] ?? []) + array_filter($row);
                }
            }
            parent::executeStatement('DROP TEMPORARY TABLE IF EXISTS zx_before');
            $this->pending[$table] = $change;
        });
        if (!$this->isTransactionActive()) {
            $this->settle();
        }

        return $result;
    }

    private function quietly(callable $work): mixed
    {
        $was = $this->quiet;
        $this->quiet = true;
        try {
            return $work();
        } finally {
            $this->quiet = $was;
        }
    }

    /**
     * Writes to the shop what the plugin's SQL changed in tables of its entities. As with the SQL in a
     * shop, nobody is told: no event of the plugin is dispatched for these rows.
     */
    private function settle(): void
    {
        $pending = $this->pending;
        $this->pending = [];
        foreach ($pending as $table => $change) {
            if ($change['gone'] === [] && $change['set'] === []) {
                continue;
            }
            try {
                $this->quietly(fn () => $this->push($table, $change));
            } catch (\Throwable $e) {
                // the copy is ahead of the shop now: take the table anew before it is read again
                $this->quietly(fn () => parent::executeStatement('DELETE FROM zx_replica_state WHERE entity = ?', [$table]));
                unset($this->fresh[$table]);

                throw $e;
            }
        }
    }

    /** @param array{gone: array<string, true>, new: array<string, true>, set: array<string, array<string, true>>} $change */
    private function push(string $table, array $change): void
    {
        $definition = Registry::instance()->getByEntityName($table);
        $link = SchemaLink::get();
        $entity = $link->map($definition)['entity'] ?? $table;
        $types = $this->columns($table);
        $fields = [];
        foreach ($definition->getFields() as $field) {
            if ($field instanceof StorageAware && !$field->is(Runtime::class) && isset($types[$field->getStorageName()]) && $field->getPropertyName() !== 'updatedAt') {
                $fields[$field->getStorageName()] = $field;
            }
        }
        $gone = $change['gone'];
        $rows = [];
        foreach (array_chunk(array_keys($change['set']), self::PAGE) as $ids) {
            $found = [];
            foreach (parent::executeQuery('SELECT * FROM `' . $table . '` WHERE id IN (' . implode(', ', array_fill(0, \count($ids), '?')) . ')', array_map('hex2bin', array_map('strval', $ids)))->fetchAllAssociative() as $row) {
                $id = bin2hex((string) $row['id']);
                $found[$id] = true;
                $payload = ['id' => $id];
                foreach ($change['set'][$id] as $column => $_) {
                    if (isset($fields[$column])) {
                        $payload[$fields[$column]->getPropertyName()] = self::decode($row[$column], $fields[$column], $types[$column]);
                    }
                }
                if (\count($payload) > 1 || isset($change['new'][$id])) {
                    $rows[] = $link->payload($definition, $payload);
                }
            }
            foreach ($ids as $id) {
                // not there any more: rolled back to a savepoint if it was new, deleted otherwise
                if (!isset($found[$id]) && !isset($change['new'][$id])) {
                    $gone[(string) $id] = true;
                }
            }
        }
        $headers = ['fail-on-error' => 'true', 'sw-skip-trigger-flow' => 'true'];
        foreach (array_chunk(array_map(static fn ($id): array => ['id' => (string) $id], array_keys($gone)), self::PAGE) as $chunk) {
            Host::shop()->admin('POST', '/_action/sync', [['key' => 'delete', 'action' => 'delete', 'entity' => $entity, 'payload' => $chunk]], $headers);
        }
        foreach (array_chunk($rows, self::PAGE) as $chunk) {
            Host::shop()->admin('POST', '/_action/sync', [['key' => 'write', 'action' => 'upsert', 'entity' => $entity, 'payload' => $chunk]], $headers);
        }
        if (Host::dev()) {
            Host::log(sprintf("replica: the plugin's SQL on %s carried to the shop: %d row(s) deleted, %d written", $table, \count($gone), \count($rows)));
        }
    }

    /** The database of the current shop. */
    /** The shop's database here, and the plugin's migrations run for it: on the app's activation or update. */
    public function ready(): void
    {
        $this->enter();
    }

    private function enter(): void
    {
        $prefix = preg_replace('/[^A-Za-z0-9_]/', '_', (string) ($this->getParams()['zxPrefix'] ?? 'zx')) ?: 'zx';
        // one per app and shop: hosts of several apps may share a server, and each has its own tables and migrations
        $app = substr(strtolower((string) preg_replace('/[^A-Za-z0-9]/', '', (string) (Host::$config['app'] ?? ''))), 0, 28);
        $wanted = substr($prefix . '_' . ($app === '' ? '' : $app . '_') . strtolower((string) preg_replace('/[^A-Za-z0-9]/', '', Host::shop()->id)), 0, 64);
        if ($this->database === $wanted) {
            return;
        }
        $this->quiet = true;
        try {
            parent::executeStatement('CREATE DATABASE IF NOT EXISTS `' . $wanted . '` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci');
            parent::executeStatement('USE `' . $wanted . '`');
            $this->side()->executeStatement('USE `' . $wanted . '`');
            $this->database = $wanted;
            $this->fresh = [];
            $this->side()->executeStatement('CREATE TABLE IF NOT EXISTS zx_replica_state (entity VARCHAR(128) NOT NULL PRIMARY KEY, synced_at DATETIME(3) NULL, total INT NOT NULL DEFAULT 0)');
            $scoped = $this->scoped;
            $this->scoped = false;          // the plugin's migrations are not part of a hook's round
            try {
                $this->migrate();
            } finally {
                $this->scoped = $scoped;
            }
        } finally {
            $this->quiet = false;
        }
    }

    private function has(string $table): bool
    {
        return (bool) $this->side()->executeQuery('SELECT 1 FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = ?', [$table])->fetchOne();
    }

    /**
     * The plugin's migrations make its tables, as they do in a shop. Foreign keys are not checked: the
     * tables of Shopware they point at are not here until a statement names them. A migration that
     * changes tables of Shopware fails, and is noted.
     */
    private function migrate(): void
    {
        // where Shopware looks: the plugin class's migration namespace and path (a plugin may name its own)
        $class = (string) (Host::$config['plugin']['class'] ?? '');
        $namespace = substr($class, 0, (int) strrpos($class, '\\')) . '\\Migration';
        $folders = [];
        if ($class !== '' && class_exists($class)) {
            $plugin = (new \ReflectionClass($class))->newInstanceWithoutConstructor();
            if (method_exists($plugin, 'getMigrationNamespace') && method_exists($plugin, 'getMigrationPath')) {
                try {
                    $namespace = (string) $plugin->getMigrationNamespace();
                    $folders[] = (string) $plugin->getMigrationPath();
                } catch (\Throwable) {
                }
            }
        }
        foreach (Host::$config['plugin']['psr4'] ?? [] as $prefix => $dir) {
            if (str_starts_with($namespace . '\\', rtrim((string) $prefix, '\\') . '\\')) {
                $folders[] = Host::$root . '/plugin/' . trim((string) $dir, '/') . '/' . str_replace('\\', '/', substr($namespace, \strlen(rtrim((string) $prefix, '\\')) + 1));
            }
        }
        $steps = [];
        foreach (array_unique(array_map('realpath', array_filter($folders, 'is_dir'))) as $folder) {
            foreach (glob($folder . '/*.php') ?: [] as $file) {
                $step = $namespace . '\\' . basename($file, '.php');
                if (!isset($steps[$step]) && class_exists($step) && method_exists($step, 'update') && method_exists($step, 'getCreationTimestamp')) {
                    $steps[$step] = new $step();
                }
            }
        }
        usort($steps, static fn (object $a, object $b): int => $a->getCreationTimestamp() <=> $b->getCreationTimestamp());
        // each step once per database, also those an update of the plugin brings
        parent::executeStatement('CREATE TABLE IF NOT EXISTS zx_migration (class VARCHAR(255) NOT NULL PRIMARY KEY, ran_at DATETIME(3) NOT NULL, ok TINYINT(1) NOT NULL)');
        // a step that failed is tried again the next time (the shop may have given the app the right since)
        $ran = array_flip(array_map('strval', parent::executeQuery('SELECT class FROM zx_migration WHERE ok = 1')->fetchFirstColumn()));
        parent::executeStatement('SET FOREIGN_KEY_CHECKS = 0');
        $bus = Host::busChannel();
        Host::useBus(null);                 // the shop is asked directly, not within a hook's round
        $quiet = $this->quiet;
        $this->quiet = false;               // statements are read: tables of Shopware are mirrored or taken aside
        try {
            foreach ($steps as $step) {
                if (isset($ran[$step::class])) {
                    continue;
                }
                $ok = 1;
                $this->replay = new MigrationReplay($this->reader());
                try {
                    try {
                        $step->update($this);
                    } catch (\Throwable $e) {
                        // MySQL 1412: a copy was made while the step's transaction was open; once more
                        if (!str_contains($e->getMessage(), '1412')) {
                            throw $e;
                        }
                        while ($this->isTransactionActive()) {
                            $this->rollBack();
                        }
                        $this->replay = new MigrationReplay($this->reader());
                        $step->update($this);
                    }
                    $written = $this->replay->apply();
                    if ($written > 0) {
                        Host::log(sprintf('replica: %s made %d row(s) in the shop', $step::class, $written));
                    }
                } catch (\Throwable $e) {
                    $ok = 0;
                    Host::log(sprintf('replica: %s did not run: %s', $step::class, substr($e->getMessage(), 0, 300)));
                } finally {
                    $this->replay = null;
                }
                parent::executeStatement('REPLACE INTO zx_migration (class, ran_at, ok) VALUES (?, NOW(3), ?)', [$step::class, $ok]);
            }
        } finally {
            $this->quiet = $quiet;
            Host::useBus($bus);
        }
        $this->unbind();
        parent::executeStatement('SET FOREIGN_KEY_CHECKS = 1');
    }

    /**
     * Foreign keys of the plugin's tables that point at a mirrored table go. They are not checked here
     * (the rows are the shop's, and so is what happens to the rows that point at a deleted one), and
     * they tie tables together where the mirror must not be tied: a transaction that read the plugin's
     * table holds a lock on the name of every table its keys point at, and the mirror could not make
     * such a table while that transaction is open. Keys between tables only the plugin knows stay.
     */
    private function unbind(): void
    {
        $registry = Registry::instance();
        $keys = parent::executeQuery('SELECT table_name AS t, constraint_name AS k, referenced_table_name AS r FROM information_schema.referential_constraints WHERE constraint_schema = DATABASE()')->fetchAllAssociative();
        foreach ($keys as $key) {
            if ($registry->has((string) $key['r']) || $registry->has((string) $key['t'])) {
                try {
                    parent::executeStatement(sprintf('ALTER TABLE `%s` DROP FOREIGN KEY `%s`', $key['t'], $key['k']));
                } catch (\Throwable $e) {
                    Host::log(sprintf('replica: the foreign key %s of %s stays: %s', $key['k'], $key['t'], substr($e->getMessage(), 0, 200)));
                }
            }
        }
    }

    /** Bring one table up to date. */
    private function sync(string $entity): void
    {
        $ttl = (int) (getenv('ZX_REPLICA_TTL') ?: 0);
        if (isset($this->fresh[$entity])) {
            return;
        }
        $definition = Registry::instance()->getByEntityName($entity);
        if ($definition instanceof MappingEntityDefinition) {
            $this->syncMapping($definition);

            return;
        }
        $this->quiet = true;
        try {
            // The copy takes rows one table at a time. What a row points at is the shop's to keep true.
            $this->side()->executeStatement('SET FOREIGN_KEY_CHECKS = 0');
            $state = $this->side()->executeQuery('SELECT synced_at, total FROM zx_replica_state WHERE entity = ?', [$entity])->fetchAssociative() ?: null;
            if ($state !== null && $ttl > 0 && strtotime($state['synced_at'] . ' UTC') > time() - $ttl) {
                $this->fresh[$entity] = true;

                return;
            }
            if (!$this->has($entity)) {
                $this->create($definition);
            } elseif ($state === null) {
                $this->loosen($entity);
            }
            $link = SchemaLink::get();
            $map = $link->map($definition);
            $path = '/' . str_replace('_', '-', $map['entity'] ?? $entity);
            $columns = $this->columns($entity);
            $stored = [];
            foreach ($definition->getFields() as $field) {
                if ($field instanceof StorageAware && !$field->is(Runtime::class) && isset($columns[$field->getStorageName()])) {
                    $stored[$field->getPropertyName()] = $field->getStorageName();
                }
            }
            $dated = isset($stored['createdAt']);
            $started = gmdate('Y-m-d H:i:s');
            $calls = 0;
            $count = (int) $this->side()->executeQuery('SELECT COUNT(*) FROM `' . $entity . '`')->fetchOne();
            $since = $state !== null && $dated && $count > 0 ? gmdate('Y-m-d\TH:i:s', strtotime($state['synced_at'] . ' UTC') - 5) . '+00:00' : null;
            // both questions at once: inside a hook each is a round trip to the shop, and they do not wait for each other
            $pending = null;
            try {
                $fetched = $this->pull($definition, $path, $stored, $columns, $since, $calls);
            } catch (\Zx\Host\Pending $p) {
                [$pending, $fetched] = [$p, 0];
            }
            try {
                $total = (int) (Host::shop()->admin('POST', '/search-ids' . $path, ['limit' => 1, 'total-count-mode' => 1])['total'] ?? 0);
            } catch (\Zx\Host\Pending $p) {
                $pending ??= $p;
            }
            if ($pending !== null) {
                throw $pending;
            }
            ++$calls;
            $count = (int) $this->side()->executeQuery('SELECT COUNT(*) FROM `' . $entity . '`')->fetchOne();
            if ($count !== $total) {
                // rows were deleted in the shop (or the first copy was cut short): take the table anew
                $this->side()->executeStatement('DELETE FROM `' . $entity . '`');
                $fetched += $this->pull($definition, $path, $stored, $columns, null, $calls);
            }
            $this->side()->executeStatement('REPLACE INTO zx_replica_state (entity, synced_at, total) VALUES (?, ?, ?)', [$entity, $started, $total]);
            $this->synced[] = [$entity, $fetched, $calls];
            $this->fresh[$entity] = true;
            if (Host::dev()) {
                Host::log(sprintf('replica: %s up to date, %d row(s) fetched in %d call(s), %d in the shop', $entity, $fetched, $calls, $total));
            }
        } finally {
            $this->side()->executeStatement('SET FOREIGN_KEY_CHECKS = 1');
            $this->quiet = false;
        }
    }

    /**
     * A mapping table (sales_channel_payment_method, product_category): the Admin API has no route for it,
     * but gives it through an entity it connects, as that entity's many-to-many association. The copy reads
     * the entity with the ids of the association and writes the pairs; a versioned side gets the live version.
     * It is taken anew each time, as a mapping table keeps no dates.
     */
    private function syncMapping(MappingEntityDefinition $mapping): void
    {
        $entity = $mapping->getEntityName();
        $registry = Registry::instance();
        $owner = $field = null;
        foreach ($mapping->getFields() as $fk) {
            if (!$fk instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\FkField || $fk instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\ReferenceVersionField) {
                continue;
            }
            $side = $registry->getByEntityName($fk->getReferenceDefinition()->getEntityName());
            foreach ($side->getFields() as $candidate) {
                if ($candidate instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\ManyToManyAssociationField
                    && $candidate->getMappingDefinition()->getEntityName() === $entity) {
                    [$owner, $field] = [$side, $candidate];
                    break 2;
                }
            }
        }
        if ($owner === null || $field === null) {
            throw new Unlinked(sprintf("The plugin's SQL reads %s, a mapping table that no entity of the shop names as an association, so the Admin API does not give it.", $entity));
        }
        $this->quiet = true;
        try {
            $this->side()->executeStatement('SET FOREIGN_KEY_CHECKS = 0');
            if (!$this->has($entity)) {
                $this->create($mapping);
            }
            $columns = $this->columns($entity);
            $versions = [];
            foreach ($mapping->getFields() as $version) {
                if ($version instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\ReferenceVersionField && isset($columns[$version->getStorageName()])) {
                    $versions[$version->getStorageName()] = hex2bin(\Shopware\Core\Defaults::LIVE_VERSION);
                }
            }
            $local = $field->getMappingLocalColumn();
            $reference = $field->getMappingReferenceColumn();
            $property = $field->getPropertyName();
            $path = '/' . str_replace('_', '-', SchemaLink::get()->map($owner)['entity'] ?? $owner->getEntityName());
            $this->side()->executeStatement('DELETE FROM `' . $entity . '`');
            $calls = $fetched = 0;
            for ($page = 1; ; ++$page) {
                $reply = Host::shop()->admin('POST', '/search' . $path, ['page' => $page, 'limit' => self::PAGE,
                    'associations' => [$property => new \stdClass()],
                    'includes' => [$owner->getEntityName() => ['id', $property], $field->getToManyReferenceDefinition()->getEntityName() => ['id']]]);
                ++$calls;
                $rows = (array) ($reply['data'] ?? []);
                foreach ($rows as $row) {
                    foreach ((array) ($row[$property] ?? []) as $other) {
                        $values = [$local => self::encode($row['id'] ?? null, $columns[$local] ?? 'binary'),
                            $reference => self::encode($other['id'] ?? null, $columns[$reference] ?? 'binary')] + $versions;
                        $this->side()->executeStatement('INSERT IGNORE INTO `' . $entity . '` (`' . implode('`, `', array_keys($values)) . '`) VALUES ('
                            . implode(', ', array_fill(0, \count($values), '?')) . ')', array_values($values));
                        ++$fetched;
                    }
                }
                if (\count($rows) < self::PAGE) {
                    break;
                }
            }
            $this->synced[] = [$entity, $fetched, $calls];
            $this->fresh[$entity] = true;
            if (Host::dev()) {
                Host::log(sprintf('replica: %s taken through %s.%s, %d pair(s) in %d call(s)', $entity, $owner->getEntityName(), $property, $fetched, $calls));
            }
        } finally {
            $this->side()->executeStatement('SET FOREIGN_KEY_CHECKS = 1');
            $this->quiet = false;
        }
    }

    /** The table as Shopware's own schema builder makes it from the definition, without foreign keys. */
    private function create(EntityDefinition $definition): void
    {
        $table = (new SchemaBuilder())->buildSchemaOfDefinition($definition);
        foreach (array_keys($table->getForeignKeys()) as $name) {
            $table->removeForeignKey($name);
        }
        $table->addOption('charset', 'utf8mb4');
        $table->addOption('collation', 'utf8mb4_unicode_ci');      // Shopware's; MySQL 8 would take another
        $key = $table->getPrimaryKey()?->getColumns() ?? [];
        foreach ($table->getColumns() as $column) {
            $column->setAutoincrement(false);          // the numbers are the shop's; here they are copied
            if (\is_array($column->getDefault())) {
                $column->setDefault(null);             // a JSON field's default, as the schema builder gives it
            }
            if ($column->getDefault() instanceof \DateTimeInterface) {
                // a date field's default is an object (scheduled_task's next_execution_time): the copy takes the shop's values
                $column->setDefault(null);
            }
            if (\is_string($column->getDefault()) && !mb_check_encoding($column->getDefault(), 'UTF-8')) {
                $column->setDefault(null);             // bytes, as of a version id: MySQL does not take them as the text of a default
            }
            if ($column->getType() instanceof \Doctrine\DBAL\Types\StringType && $column->getLength() === null) {
                $column->setLength(255);               // the schema builder leaves some lengths open; MySQL needs one
            }
            if (!\in_array($column->getName(), $key, true)) {
                $column->setNotnull(false);            // a variant's row leaves empty what it inherits
            }
        }
        foreach ($this->side()->getDatabasePlatform()->getCreateTableSQL($table) as $sql) {
            $this->side()->executeStatement($sql);
        }
    }

    /**
     * A table the plugin's migration made may have unique keys. The shop keeps the rows in a custom
     * entity, which has none, so two rows there may share what the plugin's table would not allow. The
     * copy takes what is in the shop: the keys stay as indexes and stop being unique.
     */
    private function loosen(string $table): void
    {
        $keys = [];
        foreach ($this->side()->executeQuery('SELECT index_name AS name, column_name AS col FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = ? AND non_unique = 0 AND index_name <> \'PRIMARY\' ORDER BY seq_in_index', [$table])->fetchAllAssociative() as $row) {
            $keys[(string) $row['name']][] = (string) $row['col'];
        }
        foreach ($keys as $name => $columns) {
            $this->side()->executeStatement(sprintf('ALTER TABLE `%s` DROP INDEX `%s`, ADD INDEX `%s` (`%s`)', $table, $name, $name, implode('`, `', $columns)));
            Host::log(sprintf('replica: the unique key %s of %s is not enforced: the shop keeps these rows in a custom entity, which has no unique keys', $name, $table));
        }
    }

    /** @return array<string, string> column -> type as MySQL names it */
    private function columns(string $table): array
    {
        $out = [];
        foreach ($this->side()->executeQuery('SELECT column_name AS name, data_type AS type FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = ?', [$table])->fetchAllAssociative() as $column) {
            $out[(string) $column['name']] = strtolower((string) $column['type']);
        }

        return $out;
    }

    /**
     * @param array<string, string> $stored property -> column
     * @param array<string, string> $columns column -> type
     */
    private function pull(EntityDefinition $definition, string $path, array $stored, array $columns, ?string $since, int &$calls): int
    {
        $limit = max(1, (int) (getenv('ZX_REPLICA_MAX_ROWS') ?: 100000));
        $link = SchemaLink::get();
        $entity = $definition->getEntityName();
        $body = ['limit' => self::PAGE, 'total-count-mode' => 1];
        if ($since !== null) {
            $body['filter'] = [['type' => 'multi', 'operator' => 'or', 'queries' => [
                ['type' => 'range', 'field' => 'updatedAt', 'parameters' => ['gte' => $since]],
                ['type' => 'range', 'field' => 'createdAt', 'parameters' => ['gte' => $since]],
            ]]];
        }
        if (isset($stored['createdAt'])) {
            $body['sort'] = [['field' => 'createdAt', 'order' => 'ASC']];
        }
        $fetched = 0;
        // a ConfigJsonField (system_config.configuration_value) keeps its value as {"_value": ...}; the API
        // gives the value itself. The copy keeps it as the shop's table does, for SQL that reads it so
        $wrapped = [];
        foreach ($stored as $property => $column) {
            if ($definition->getFields()->get((string) $property) instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\ConfigJsonField) {
                $wrapped[$property] = true;
            }
        }
        for ($page = 1; ; ++$page) {
            $reply = Host::shop()->admin('POST', '/search' . $path, $link->criteria($definition, ['page' => $page] + $body));
            ++$calls;
            $rows = (array) ($reply['data'] ?? []);
            if ((int) ($reply['total'] ?? 0) > $limit) {
                throw new Unlinked(sprintf("The plugin's SQL reads %s, which has %d rows in the shop. The host mirrors tables of up to %d rows (ZX_REPLICA_MAX_ROWS).", $entity, $reply['total'], $limit));
            }
            foreach ($rows as $row) {
                $row = $link->row($definition, (array) $row);
                $values = [];
                foreach ($stored as $property => $column) {
                    if (\array_key_exists($property, $row)) {
                        $values[$column] = self::encode(isset($wrapped[$property]) && $row[$property] !== null
                            ? [\Shopware\Core\Framework\DataAbstractionLayer\Field\ConfigJsonField::STORAGE_KEY => $row[$property]] : $row[$property], $columns[$column]);
                    }
                }
                if ($values === []) {
                    continue;
                }
                // not REPLACE: that deletes first, and a delete takes the rows that point here with it
                $this->side()->executeStatement(
                    'INSERT INTO `' . $entity . '` (`' . implode('`, `', array_keys($values)) . '`) VALUES (' . implode(', ', array_fill(0, \count($values), '?')) . ')'
                    . ' ON DUPLICATE KEY UPDATE ' . implode(', ', array_map(static fn (string $c): string => "`$c` = VALUES(`$c`)", array_keys($values))),
                    array_values($values)
                );
                ++$fetched;
            }
            if (\count($rows) < self::PAGE) {
                return $fetched;
            }
        }
    }

    /** A value as the column keeps it, as the API takes it. */
    private static function decode(mixed $value, Field $field, string $type): mixed
    {
        if ($value === null) {
            return null;
        }
        if (\in_array($type, ['binary', 'varbinary'], true) && \is_string($value) && \strlen($value) === 16) {
            return bin2hex($value);
        }
        if ($field instanceof BoolField) {
            return (bool) $value;
        }
        if ($field instanceof IntField) {
            return (int) $value;
        }
        if ($field instanceof FloatField) {
            return (float) $value;
        }
        if ($type === 'json' || $field instanceof JsonField) {
            $decoded = json_decode((string) $value, true);
            if ($field instanceof \Shopware\Core\Framework\DataAbstractionLayer\Field\ConfigJsonField && \is_array($decoded)
                && \array_key_exists(\Shopware\Core\Framework\DataAbstractionLayer\Field\ConfigJsonField::STORAGE_KEY, $decoded)) {
                return $decoded[\Shopware\Core\Framework\DataAbstractionLayer\Field\ConfigJsonField::STORAGE_KEY];
            }

            return $decoded === null && strtolower(trim((string) $value)) !== 'null' ? $value : $decoded;
        }
        if (\in_array($type, ['datetime', 'timestamp'], true) && \is_string($value)) {
            try {
                return (new \DateTimeImmutable($value, new \DateTimeZone('UTC')))->format('Y-m-d\\TH:i:s.vP');
            } catch (\Exception) {
                return $value;
            }
        }

        return $value;
    }

    /** A value as the API gives it, as the column keeps it. */
    private static function encode(mixed $value, string $type): mixed
    {
        if ($value === null) {
            return null;
        }
        if (\is_array($value) || \is_object($value)) {
            return json_encode($value, \JSON_UNESCAPED_UNICODE | \JSON_UNESCAPED_SLASHES | \JSON_PRESERVE_ZERO_FRACTION);
        }
        if (\is_bool($value)) {
            return (int) $value;
        }
        if (\in_array($type, ['binary', 'varbinary'], true) && \is_string($value) && preg_match('/^[0-9a-f]{32}$/', $value)) {
            return hex2bin($value);
        }
        if (\in_array($type, ['datetime', 'timestamp', 'date'], true) && \is_string($value)) {
            try {
                return (new \DateTimeImmutable($value))->setTimezone(new \DateTimeZone('UTC'))->format($type === 'date' ? 'Y-m-d' : 'Y-m-d H:i:s.v');
            } catch (\Exception) {
                return null;
            }
        }
        if ($type === 'json' && \is_string($value)) {
            return json_encode($value);
        }

        return $value;
    }
}
