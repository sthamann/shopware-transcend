<?php declare(strict_types=1);

namespace Zx\Host;

/**
 * php runtime/bin/zx <command>
 *
 *   link                 how each service of the plugin was linked
 *   routes               the plugin's routes and where they are reached
 *   shops                the registered shops
 *   tasks [shop]         run the plugin's scheduled tasks that are due
 *   run <shop> <command> [args]   run one of the plugin's console commands against a shop
 *   map <shop> [entity]  how the plugin's entities are laid out in that shop
 *   api <shop> <METHOD> <path> [json]   one call of the shop's Admin API, as the app
 *   call <shop> <METHOD> <path> [json]  one call of an Admin API route of the plugin, run here
 *   serve [address] [--workers=N]   serve requests from processes that keep the plugin linked (default 0.0.0.0:8000, 1)
 *   mails <shop>                        replay the mails the shop sent since the last time (see Mails)
 *   sql <shop> <statement> [...]        run SQL as the plugin's code would (see Remote\Replica); several run in one transaction
 */
final class Cli
{
    /** @param list<string> $argv */
    public static function run(array $argv): int
    {
        $command = $argv[1] ?? 'link';
        // A class PHP refuses to declare (a method whose signature no longer fits its parent in this Shopware)
        // ends the process; no exception comes by. Say what it means before going.
        register_shutdown_function(static function () use ($command, $argv): void {
            $last = error_get_last();
            if ($last === null || !\in_array($last['type'], [\E_ERROR, \E_COMPILE_ERROR, \E_CORE_ERROR], true)) {
                return;
            }
            $message = sprintf('The plugin does not load with Shopware %s on PHP %s: %s (%s:%d). A shop of that version cannot load this class either: the plugin is written for another version.',
                \Composer\InstalledVersions::getPrettyVersion('shopware/core') ?? '?', \PHP_VERSION, strtok($last['message'], "\n"),
                str_replace(Host::$root . '/', '', $last['file']), $last['line']);
            if ($command === 'link' && \in_array('--json', $argv, true)) {
                echo json_encode(['fatal' => $message], \JSON_UNESCAPED_SLASHES), "\n";
            }
            fwrite(\STDERR, $message . "\n");
        });
        try {
            return match ($command) {
                'link' => self::link(\in_array('--json', $argv, true)),
                'routes' => self::routes(),
                'shops' => self::shops(),
                'tasks' => Tasks::run($argv[2] ?? null),
                'run' => Tasks::command($argv[2] ?? '', \array_slice($argv, 3)),
                'map' => self::map($argv[2] ?? '', $argv[3] ?? null),
                'api' => self::api($argv[2] ?? '', $argv[3] ?? 'GET', $argv[4] ?? '/_info/version', $argv[5] ?? null),
                'serve' => Http\Worker::serve(self::address($argv), self::workers($argv), self::idle($argv)),
                'mails' => self::mails($argv[2] ?? ''),
                'sql' => self::sql($argv[2] ?? '', \array_slice($argv, 3)),
                'call' => self::call($argv[2] ?? '', $argv[3] ?? 'GET', $argv[4] ?? '/', $argv[5] ?? ''),
                default => self::usage(),
            };
        } catch (\ParseError $e) {
            fwrite(\STDERR, sprintf("PHP %s cannot read %s:%d: %s. The plugin is written for a newer PHP.\n", \PHP_VERSION,
                str_replace(Host::$root . '/', '', $e->getFile()), $e->getLine(), $e->getMessage()));

            return 1;
        } catch (\Throwable $e) {
            fwrite(\STDERR, $e::class . ': ' . $e->getMessage() . "\n" . (Host::dev() ? $e->getTraceAsString() . "\n" : ''));

            return 1;
        }
    }

    /** @param list<string> $argv */
    private static function address(array $argv): string
    {
        foreach (\array_slice($argv, 2) as $arg) {
            if (!str_starts_with($arg, '--')) {
                return $arg;
            }
        }

        return '0.0.0.0:8000';
    }

    /** @param list<string> $argv */
    private static function workers(array $argv): int
    {
        foreach ($argv as $arg) {
            if (str_starts_with($arg, '--workers=')) {
                return max(1, (int) substr($arg, 10));
            }
        }

        return max(1, (int) (getenv('ZX_WORKERS') ?: 1));
    }

    /** @param list<string> $argv seconds a worker serves without a request before it ends (0: it stays) */
    private static function idle(array $argv): int
    {
        foreach ($argv as $arg) {
            if (str_starts_with($arg, '--idle=')) {
                return max(0, (int) substr($arg, 7));
            }
        }

        return max(0, (int) (getenv('ZX_IDLE') ?: 0));
    }

    private static function usage(): int
    {
        echo "usage: zx link [--json] | routes | shops | tasks [shop-id] | run <shop-id> <command> [arguments]\n"
            . "       zx map <shop-id> [entity] | api <shop-id> <METHOD> <path> [json] | call <shop-id> <METHOD> <path> [json]\n"
            . "       zx mails <shop-id> | sql <shop-id> <statement> [statement ...]\n"
            . "       zx serve [address] [--workers=N] [--idle=S]\n";

        return 2;
    }

    /**
     * The statements run on the connection the plugin's services get: the host's copy of the tables they
     * name, brought up to date from the shop first. More than one statement: one transaction.
     *
     * @param list<string> $statements
     */
    private static function sql(string $shopId, array $statements): int
    {
        $shop = Shops::get($shopId);
        if ($shop === null || $statements === []) {
            fwrite(\STDERR, $shop === null ? "No registered shop '$shopId'. See `zx shops`.\n" : "No statement.\n");

            return 2;
        }
        Host::enter($shop);
        $connection = Host::linker()->get(\Doctrine\DBAL\Connection::class);
        $run = static function () use ($connection, $statements): void {
            foreach ($statements as $sql) {
                if (preg_match('/^\s*\(?\s*(SELECT|SHOW|DESCRIBE|EXPLAIN)\b/i', $sql)) {
                    foreach ($connection->executeQuery($sql)->fetchAllAssociative() as $row) {
                        echo json_encode(array_map(static fn ($v) => \is_string($v) && !mb_check_encoding($v, 'UTF-8') ? '0x' . bin2hex($v) : $v, $row), \JSON_UNESCAPED_SLASHES | \JSON_UNESCAPED_UNICODE), "\n";
                    }
                } else {
                    printf("%d row(s)\n", $connection->executeStatement($sql));
                }
            }
        };
        \count($statements) > 1 ? $connection->transactional($run) : $run();

        return 0;
    }

    private static function mails(string $shopId): int
    {
        $shop = Shops::get($shopId);
        if ($shop === null) {
            fwrite(\STDERR, "No registered shop '$shopId'. See `zx shops`.\n");

            return 2;
        }
        Host::enter($shop);
        if (!Mails::wanted()) {
            echo "The plugin takes no part in the sending of mails.\n";

            return 0;
        }
        printf("%d mail(s) of the shop replayed.\n", Mails::replay($shop));

        return 0;
    }

    private static function map(string $shop, ?string $entity): int
    {
        Host::enter(Shops::get($shop));
        Host::linker();
        foreach (array_keys(Host::$config['entities'] ?? []) as $name) {
            if (($entity === null || $entity === $name) && Remote\Registry::instance()->has($name)) {
                echo json_encode([$name => Remote\SchemaLink::get()->map(Remote\Registry::instance()->getByEntityName($name))], \JSON_PRETTY_PRINT | \JSON_UNESCAPED_SLASHES), "\n";
            }
        }

        return 0;
    }

    private static function call(string $shop, string $method, string $path, string $json): int
    {
        $client = Shops::get($shop) ?? throw new \RuntimeException("No shop $shop is registered.");
        Host::enter($client);
        [$status, $reply] = Http\Admin::call(strtoupper($method), $path, $json);
        $data = \is_string($reply) ? (json_decode($reply, true) ?? $reply) : $reply;
        echo $status, "\n", \is_string($data) ? $data : json_encode($data, \JSON_PRETTY_PRINT | \JSON_UNESCAPED_SLASHES | \JSON_UNESCAPED_UNICODE), "\n";
        foreach ($client->calls as [$m, $p, $code, $ms]) {
            fwrite(\STDERR, sprintf("  shop: %s %s -> %d in %d ms\n", $m, $p, $code, $ms));
        }

        return $status < 400 ? 0 : 1;
    }

    private static function api(string $shop, string $method, string $path, ?string $json): int
    {
        $answer = Shops::get($shop)->admin(strtoupper($method), $path, $json === null ? null : json_decode($json, true, 64, \JSON_THROW_ON_ERROR));
        echo json_encode($answer, \JSON_PRETTY_PRINT | \JSON_UNESCAPED_SLASHES | \JSON_UNESCAPED_UNICODE), "\n";

        return 0;
    }

    private static function link(bool $json): int
    {
        $report = Host::linker()->report();
        if ($json) {
            echo json_encode($report, \JSON_PRETTY_PRINT | \JSON_UNESCAPED_SLASHES), "\n";

            return 0;
        }
        $counts = ['linked' => 0, 'trap' => 0, 'unlinked' => 0];
        foreach ($report['services'] as $id => $service) {
            ++$counts[$service['state']];
            printf("%-9s %s\n", $service['state'], $id);
            foreach ($service['needs'] as $need => $how) {
                if (!\in_array($how, ['plugin', 'value'], true)) {
                    printf("            %-7s %s\n", $how, $need);
                }
            }
            if (isset($service['error'])) {
                echo '            ', $service['error'], "\n";
            }
        }
        foreach ($report['notes'] as $note) {
            echo 'note      ', $note, "\n";
        }
        printf("\n%d services: %d linked, %d with a trap, %d unlinked\n", array_sum($counts), $counts['linked'], $counts['trap'], $counts['unlinked']);

        return 0;
    }

    private static function routes(): int
    {
        $router = Host::linker()->get('router');
        foreach (Host::linker()->routes() as $name => $route) {
            $scope = implode(',', (array) $route->getDefault('_routeScope'));
            printf("%-10s %-52s %-34s %s\n", $scope, $name, implode('|', $route->getMethods()) . ' ' . $route->getPath(),
                $router->storefront($name) ? '/storefront/script/' . Remote\Router::hook($name) : '(host) ' . $route->getPath());
        }

        return 0;
    }

    private static function shops(): int
    {
        foreach (Shops::all() as $shop) {
            echo $shop->id, '  ', $shop->publicUrl(), "\n";
        }

        return 0;
    }
}
