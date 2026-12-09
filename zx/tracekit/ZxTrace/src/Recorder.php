<?php declare(strict_types=1);

namespace Zx\Trace;

/**
 * The frames of traced code that are running, and what happened while each of them ran. A fact is given
 * to the innermost frame. A frame is written when it ends.
 */
final class Recorder
{
    public static string $file = '';

    /** @var list<array<string, mixed>> */
    private static array $stack = [];

    /** @return list<string> */
    public static function namespaces(): array
    {
        $raw = $_SERVER['ZX_TRACE_NAMESPACES'] ?? $_ENV['ZX_TRACE_NAMESPACES'] ?? getenv('ZX_TRACE_NAMESPACES') ?: '';

        return array_values(array_filter(array_map(static fn (string $s): string => trim($s, " \\") . '\\', explode(',', (string) $raw)), static fn (string $s): bool => $s !== '\\'));
    }

    public static function traced(string $class): bool
    {
        foreach (self::namespaces() as $ns) {
            if (str_starts_with(ltrim($class, '\\'), $ns)) {
                return true;
            }
        }

        return false;
    }

    public static function active(): bool
    {
        return self::$stack !== [];
    }

    /** @param array<string, mixed> $about */
    public static function enter(string $frame, string $kind, array $about = []): void
    {
        self::$stack[] = ['frame' => $frame, 'kind' => $kind] + $about + ['reads' => [], 'writes' => [], 'started' => hrtime(true)];
    }

    /** @param array<string, mixed> $fact */
    public static function read(array $fact): void
    {
        if (self::$stack !== []) {
            self::$stack[array_key_last(self::$stack)]['reads'][] = $fact;
        }
    }

    /** @param array<string, mixed> $fact */
    public static function write(array $fact): void
    {
        if (self::$stack !== []) {
            self::$stack[array_key_last(self::$stack)]['writes'][] = $fact;
        }
    }

    /** @param array<string, mixed> $more */
    public static function leave(array $more = [], ?\Throwable $error = null): void
    {
        $frame = array_pop(self::$stack);
        if ($frame === null) {
            return;
        }
        $frame['ms'] = round((hrtime(true) - $frame['started']) / 1e6, 3);
        unset($frame['started']);
        $frame += $more;
        if ($error !== null) {
            $frame['error'] = $error::class . ': ' . $error->getMessage();
        }
        $frame['at'] = gmdate('c');
        $frame['reads'] = array_values(array_unique($frame['reads'], \SORT_REGULAR));
        $frame['writes'] = array_values(array_unique($frame['writes'], \SORT_REGULAR));
        if (self::$file !== '') {
            @file_put_contents(self::$file, json_encode($frame, \JSON_UNESCAPED_SLASHES | \JSON_PARTIAL_OUTPUT_ON_ERROR) . "\n", \FILE_APPEND | \LOCK_EX);
        }
    }
}
