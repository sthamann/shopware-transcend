<?php declare(strict_types=1);

namespace Zx\Bus\Command;

use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;

#[AsCommand(name: 'zx:bus:stats', description: 'Latency and outcome of the bus calls in var/log/zx-bus.jsonl')]
final class StatsCommand extends Command
{
    public function __construct(private readonly string $logs)
    {
        parent::__construct();
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        $file = rtrim($this->logs, '/') . '/zx-bus.jsonl';
        $rows = is_file($file) ? array_map(static fn (string $l): array => (array) json_decode($l, true), file($file, \FILE_IGNORE_NEW_LINES | \FILE_SKIP_EMPTY_LINES) ?: []) : [];
        $groups = [];
        foreach ($rows as $r) {
            $groups[($r['hook'] ?? '?') . ' ' . ($r['service'] ?? '?')][] = $r;
        }
        foreach ($groups as $name => $calls) {
            $q = static function (array $values, float $p): float {
                sort($values);

                return $values === [] ? 0.0 : (float) $values[min(\count($values) - 1, (int) floor($p * \count($values)))];
            };
            $ms = array_column($calls, 'ms');
            $n = max(1, \count($calls));
            $sum = static fn (string $k): float => (float) array_sum(array_map('floatval', array_column($calls, $k)));
            $output->writeln(sprintf('%s: %d calls, %d failed; ms p50 %.1f p95 %.1f p99 %.1f max %.1f (host p50 %.1f, plugin %.2f, trees %.1f)',
                $name, \count($calls), \count(array_filter($calls, static fn (array $c): bool => !$c['ok'])), $q($ms, .5), $q($ms, .95), $q($ms, .99), max($ms ?: [0]),
                $q(array_map('floatval', array_column($calls, 'hostMs')), .5), $q(array_map('floatval', array_column($calls, 'pluginMs')), .5),
                $q(array_map('floatval', array_column($calls, 'treeMs')), .5)));
            $output->writeln(sprintf('  per call: %.2f rounds, %.2f reads asked, %.2f reads learned, %.0f%% from the memo, %.0f bytes out, %.0f in, %.2f resent',
                $sum('rounds') / $n, $sum('needs') / $n, $sum('learned') / $n, 100 * \count(array_filter($calls, static fn (array $c): bool => !empty($c['memo']))) / $n,
                $sum('bytesOut') / $n, $sum('bytesIn') / $n, $sum('resent') / $n));
            foreach (array_unique(array_filter(array_column($calls, 'problem'))) as $problem) {
                $output->writeln('  problem: ' . $problem);
            }
        }

        return 0;
    }
}
