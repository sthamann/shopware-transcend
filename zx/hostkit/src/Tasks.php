<?php declare(strict_types=1);

namespace Zx\Host;

use Shopware\Core\Framework\MessageQueue\ScheduledTask\ScheduledTask;
use Symfony\Component\Console\Application;
use Symfony\Component\Console\Input\ArgvInput;

/**
 * The plugin's scheduled tasks and console commands. The shop does not run them for an app, so the
 * host does: `zx tasks` from cron runs what is due, for every registered shop.
 */
final class Tasks
{
    public static function run(?string $only): int
    {
        $linker = Host::linker();
        $stateFile = Host::var('tasks.json');
        $state = json_decode((string) @file_get_contents($stateFile), true) ?: [];
        $failed = 0;
        foreach (Shops::all() as $shop) {
            if ($only !== null && $shop->id !== $only) {
                continue;
            }
            Host::enter($shop);
            try {
                if (Mails::wanted()) {
                    printf("%s  mails  %d replayed\n", $shop->id, Mails::replay($shop));
                }
            } catch (\Throwable $e) {
                ++$failed;
                printf("%s  mails  failed: %s\n", $shop->id, $e->getMessage());
            }
            foreach ($linker->tagged('shopware.scheduled.task') as $id) {
                $class = $linker->classOf($id);
                if (!is_subclass_of($class, ScheduledTask::class)) {
                    continue;
                }
                $key = $shop->id . '|' . $class::getTaskName();
                if (($state[$key] ?? 0) + $class::getDefaultInterval() > time() && !\in_array('--force', $_SERVER['argv'] ?? [], true)) {
                    continue;
                }
                $task = new $class();
                try {
                    $ran = 0;
                    foreach ($linker->handlers($task) as [$service, $method]) {
                        $handler = $linker->get($service);
                        method_exists($handler, 'run') ? $handler->run() : $handler->$method($task);
                        ++$ran;
                    }
                    $state[$key] = time();
                    printf("%s  %s  %s\n", $shop->id, $class::getTaskName(), $ran ? 'ran' : 'has no handler');
                } catch (\Throwable $e) {
                    ++$failed;
                    printf("%s  %s  failed: %s\n", $shop->id, $class::getTaskName(), $e->getMessage());
                }
            }
        }
        file_put_contents($stateFile, json_encode($state));

        return $failed ? 1 : 0;
    }

    /** @param list<string> $arguments */
    public static function command(string $shopId, array $arguments): int
    {
        $shop = Shops::get($shopId);
        if ($shop === null) {
            fwrite(\STDERR, "No registered shop '$shopId'. See `zx shops`.\n");

            return 2;
        }
        Host::enter($shop);
        $linker = Host::linker();
        $application = new Application(Host::$config['app'], '');
        $application->setAutoExit(false);
        foreach ($linker->tagged('console.command') as $id) {
            $application->add($linker->get($id));
        }

        return $application->run(new ArgvInput(array_merge(['zx'], $arguments)));
    }
}
