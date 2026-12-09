<?php declare(strict_types=1);

namespace Zx\Bus;

use Doctrine\DBAL\Connection;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;

/**
 * Changes an app's plugin makes to a table of Shopware in a migration: a column, an index, a foreign
 * key, added (ALTER TABLE product ADD COLUMN ..., ADD INDEX ...). The plugin's migration runs in its
 * host, against the host's copy; the change to the shop's own table is made here, for the app.
 *
 * Only what adds: ADD [COLUMN], ADD [UNIQUE] INDEX|KEY, ADD CONSTRAINT ... FOREIGN KEY, on a table of an
 * entity of the shop. Nothing is dropped, renamed or changed. Each change is recorded with the app
 * that made it (zx_bus_schema); what was there already stays the shop's. When the app is removed
 * without keeping its data, what it added is taken away again, as a plugin's uninstall does.
 */
final class Schema
{
    /** words of another change than adding, in what should be a column's definition */
    private const FORBIDDEN = ['DROP', 'MODIFY', 'CHANGE', 'RENAME', 'ALTER', 'PARTITION', 'ALGORITHM', 'LOCK', 'DISCARD', 'IMPORT', 'TABLESPACE', 'CONVERT', 'ENGINE', 'SELECT'];

    public function __construct(private readonly Connection $connection, private readonly DefinitionInstanceRegistry $registry)
    {
    }

    /**
     * One ALTER TABLE of a migration, made for the app.
     *
     * @return list<array{kind: string, name: string, made: bool}> each change, and whether it was made
     *                                                            now (false: the shop has it already)
     */
    public function alter(string $appId, string $sql): array
    {
        [$table, $specs] = $this->read($sql);
        $this->ensure();
        $out = [];
        foreach ($specs as [$kind, $name, $spec]) {
            $made = true;
            try {
                $this->connection->executeStatement('ALTER TABLE `' . $table . '` ' . $spec);
            } catch (\Doctrine\DBAL\Exception $e) {
                // 1060 duplicate column, 1061 duplicate key, 1826 duplicate foreign key: there already
                if (!preg_match('/\b(1060|1061|1826)\b|Duplicate (column|key|foreign key)/i', $e->getMessage())) {
                    throw new \DomainException('the shop refused ' . $kind . ' ' . $name . ' on ' . $table . ': ' . substr($e->getMessage(), 0, 300));
                }
                $made = false;
            }
            if ($made) {
                $this->connection->executeStatement(
                    'REPLACE INTO zx_bus_schema (app_id, table_name, kind, name, statement, created_at) VALUES (:app, :table, :kind, :name, :sql, NOW(3))',
                    ['app' => hex2bin($appId), 'table' => $table, 'kind' => $kind, 'name' => $name, 'sql' => $spec]
                );
            }
            $out[] = ['kind' => $kind, 'name' => $name, 'made' => $made];
        }

        return $out;
    }

    /** The app is removed without its data: what it added goes, foreign keys first, columns last. */
    public function drop(string $appId): void
    {
        if (!$this->connection->createSchemaManager()->tablesExist(['zx_bus_schema'])) {
            return;
        }
        $rows = $this->connection->fetchAllAssociative(
            "SELECT table_name, kind, name FROM zx_bus_schema WHERE app_id = :app ORDER BY FIELD(kind, 'foreign', 'index', 'column'), created_at DESC",
            ['app' => hex2bin($appId)]
        );
        foreach ($rows as $row) {
            $what = ['foreign' => 'FOREIGN KEY', 'index' => 'INDEX', 'column' => 'COLUMN'][$row['kind']] ?? null;
            if ($what === null) {
                continue;
            }
            try {
                $this->connection->executeStatement(sprintf('ALTER TABLE `%s` DROP %s `%s`', $row['table_name'], $what, $row['name']));
            } catch (\Doctrine\DBAL\Exception) {
                // gone already
            }
        }
        $this->connection->executeStatement('DELETE FROM zx_bus_schema WHERE app_id = :app', ['app' => hex2bin($appId)]);
    }

    /**
     * The table and the changes of a statement, or a refusal that says what is not taken.
     *
     * @return array{0: string, 1: list<array{0: string, 1: string, 2: string}>}
     */
    public function read(string $sql): array
    {
        $sql = trim(rtrim(trim($sql), ';'));
        if ($sql === '' || preg_match('/;|--|\/\*|#/', self::unquoted($sql))) {
            throw new \DomainException('one ALTER TABLE without comments is taken');
        }
        if (!preg_match('/^ALTER\s+TABLE\s+`?([A-Za-z0-9_]+)`?\s+(.+)$/is', $sql, $m)) {
            throw new \DomainException('only ALTER TABLE is taken');
        }
        $table = strtolower($m[1]);
        if (!$this->registry->has($table)) {
            throw new \DomainException($table . ' is no table of an entity of the shop');
        }
        $specs = [];
        foreach (self::split($m[2]) as $spec) {
            $spec = trim($spec);
            if (preg_match('/^ADD\s+(?:COLUMN\s+)?(?!(?:UNIQUE|INDEX|KEY|CONSTRAINT|FOREIGN|PRIMARY|FULLTEXT|SPATIAL)\b)`?([A-Za-z_][A-Za-z0-9_]*)`?\s+(.+)$/is', $spec, $c)) {
                self::allowed($c[2], $spec);
                $specs[] = ['column', strtolower($c[1]), $spec];
            } elseif (preg_match('/^ADD\s+(?:UNIQUE\s+)?(?:INDEX|KEY)\s+`?([A-Za-z_][A-Za-z0-9_.-]*)`?\s*\(([^()]|\([0-9]+\))+\)$/is', $spec, $c)) {
                $specs[] = ['index', $c[1], $spec];
            } elseif (preg_match('/^ADD\s+CONSTRAINT\s+`?([A-Za-z_][A-Za-z0-9_.-]*)`?\s+FOREIGN\s+KEY\s*\([^()]+\)\s*REFERENCES\s+`?([A-Za-z0-9_]+)`?\s*\([^()]+\)((\s+ON\s+(DELETE|UPDATE)\s+(CASCADE|SET\s+NULL|RESTRICT|NO\s+ACTION))*)$/is', $spec, $c)) {
                if (!$this->registry->has(strtolower($c[2]))) {
                    throw new \DomainException('a foreign key to ' . $c[2] . ', which is no table of the shop');
                }
                $specs[] = ['foreign', $c[1], $spec];
            } else {
                throw new \DomainException('only ADD COLUMN, ADD INDEX and ADD CONSTRAINT ... FOREIGN KEY are taken, not: ' . substr($spec, 0, 120));
            }
        }
        if ($specs === []) {
            throw new \DomainException('the ALTER TABLE changes nothing');
        }

        return [$table, $specs];
    }

    private function ensure(): void
    {
        $this->connection->executeStatement(<<<'SQL'
            CREATE TABLE IF NOT EXISTS zx_bus_schema (
                app_id BINARY(16) NOT NULL,
                table_name VARCHAR(64) NOT NULL,
                kind VARCHAR(16) NOT NULL,
                name VARCHAR(64) NOT NULL,
                statement TEXT NOT NULL,
                created_at DATETIME(3) NOT NULL,
                PRIMARY KEY (table_name, kind, name)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            SQL);
    }

    private static function allowed(string $definition, string $spec): void
    {
        preg_match_all('/[A-Za-z_]+/', self::unquoted($definition), $words);
        foreach ($words[0] as $word) {
            if (\in_array(strtoupper($word), self::FORBIDDEN, true)) {
                throw new \DomainException('a column definition with ' . strtoupper($word) . ' is not taken: ' . substr($spec, 0, 120));
            }
        }
    }

    /** The statement with its quoted strings emptied. */
    private static function unquoted(string $sql): string
    {
        return (string) preg_replace("/'(?:[^'\\\\]|\\\\.)*'|\"(?:[^\"\\\\]|\\\\.)*\"/s", "''", $sql);
    }

    /** @return list<string> the parts between commas outside parentheses and quotes */
    private static function split(string $specs): array
    {
        $out = [];
        $depth = 0;
        $quote = null;
        $part = '';
        $length = \strlen($specs);
        for ($i = 0; $i < $length; ++$i) {
            $ch = $specs[$i];
            if ($quote !== null) {
                $part .= $ch;
                if ($ch === '\\' && $i + 1 < $length) {
                    $part .= $specs[++$i];
                } elseif ($ch === $quote) {
                    $quote = null;
                }
                continue;
            }
            if ($ch === "'" || $ch === '"' || $ch === '`') {
                $quote = $ch;
            } elseif ($ch === '(') {
                ++$depth;
            } elseif ($ch === ')') {
                --$depth;
            } elseif ($ch === ',' && $depth === 0) {
                $out[] = $part;
                $part = '';
                continue;
            }
            $part .= $ch;
        }
        $out[] = $part;

        return $out;
    }
}
