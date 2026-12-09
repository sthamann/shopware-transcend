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
use Shopware\Core\Framework\DataAbstractionLayer\Field\Flag\Runtime;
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
 *  - A table of Shopware, or of an entity of the plugin: mirrored, read only. A statement that
 *    writes to one is refused: the rows are the shop's, and the way to them is a repository.
 *  - A table only the plugin knows (its migrations make it, no entity describes it): it lives here,
 *    and is read and written here.
 */
class Replica extends Connection
{
    /** Rows per call. Shopware's Admin API gives 100 at most unless the shop is configured otherwise. */
    private const PAGE = 100;

    private const WRITES = ['INSERT', 'UPDATE', 'DELETE', 'REPLACE', 'TRUNCATE', 'ALTER', 'DROP', 'CREATE', 'RENAME'];

    private ?string $database = null;

    private bool $quiet = false;

    /** While a migration runs: its writes to tables of Shopware, for the shop */
    private ?MigrationReplay $replay = null;

    /** @var array<string, true> tables brought up to date in this process */
    private array $fresh = [];

    /** @var list<array{0: string, 1: int, 2: int}> entity, rows fetched, calls */
    public array $synced = [];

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
        $params['driverOptions'][\PDO::MYSQL_ATTR_INIT_COMMAND] = "SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci, @@session.time_zone = '+00:00', @@group_concat_max_len = 320000, "
            . "sql_mode = (SELECT REPLACE(@@sql_mode, 'ONLY_FULL_GROUP_BY', ''))";
        $connection = DriverManager::getConnection($params);
        \assert($connection instanceof self);

        return self::$current = $connection;
    }

    public function executeQuery(string $sql, array $params = [], array $types = [], ?QueryCacheProfile $qcp = null): Result
    {
        if ($this->before($sql, $params)) {
            return $this->local(fn () => parent::executeQuery($sql, $params, $types, $qcp), fn () => parent::executeQuery('SELECT NULL FROM DUAL WHERE 1 = 0'));
        }

        return parent::executeQuery($sql, $params, $types, $qcp);
    }

    public function executeStatement(string $sql, array $params = [], array $types = []): int|string
    {
        if ($this->before($sql, $params)) {
            return $this->local(fn () => parent::executeStatement($sql, $params, $types), fn () => 1);
        }

        return parent::executeStatement($sql, $params, $types);
    }

    public function prepare(string $sql): Statement
    {
        $this->before($sql);

        return parent::prepare($sql);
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

    /** @param array<int|string, mixed> $params @return bool the statement was taken aside for the shop */
    private function before(string $sql, array $params = []): bool
    {
        if ($this->quiet) {
            return false;
        }
        $this->enter();
        $verb = strtoupper((string) strtok(ltrim($sql, " \t\r\n("), " \t\r\n"));
        $write = \in_array($verb, self::WRITES, true);
        $registry = Registry::instance();
        $pending = null;
        foreach (self::tables($sql) as $position => $table) {
            if (!$registry->has($table)) {
                continue;                  // a table of the plugin alone: it lives here
            }
            if ($write && $position === 0 && $this->replay !== null) {
                // a migration's row for a table of Shopware: made in the shop when the migration ends, and
                // written to the copy here as well, so that the migration reads back what it wrote
                $this->replay->take($sql, $params);
                $this->sync($table);

                return true;
            }
            if ($write && $position === 0) {
                throw new Unlinked(sprintf(
                    "The plugin's SQL writes to %s (%s ...). That table is the shop's: the host has a copy to read from. Write through the repository of the entity.",
                    $table, substr(trim((string) preg_replace('/\s+/', ' ', $sql)), 0, 80)
                ));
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

        return false;
    }

    /** The database of the current shop. */
    private function enter(): void
    {
        $prefix = preg_replace('/[^A-Za-z0-9_]/', '_', (string) ($this->getParams()['zxPrefix'] ?? 'zx')) ?: 'zx';
        $wanted = substr($prefix . '_' . strtolower((string) preg_replace('/[^A-Za-z0-9]/', '', Host::shop()->id)), 0, 64);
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
                $this->replay = new MigrationReplay();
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
                        $this->replay = new MigrationReplay();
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
        parent::executeStatement('SET FOREIGN_KEY_CHECKS = 1');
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
            throw new Unlinked(sprintf("The plugin's SQL reads %s, a mapping table. The Admin API gives such a table only through the entities it connects, so the host cannot mirror it.", $entity));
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
                        $values[$column] = self::encode($row[$property], $columns[$column]);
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
