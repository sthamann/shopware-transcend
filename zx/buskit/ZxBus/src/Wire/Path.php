<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/**
 * A place in an object graph: the name of a root, then property names and array keys. A property that
 * is private to a parent class is written Parent::name, as PHP keeps it apart from the child's.
 */
final class Path
{
    /** @param list<int|string> $path */
    public static function show(array $path): string
    {
        return $path === [] ? '(root)' : implode('/', array_map('strval', $path));
    }

    /**
     * Does a path match a pattern? A pattern is a path whose steps may be `*` (one step) or `**` (any
     * number of steps, also none).
     *
     * @param list<int|string> $path
     * @param list<string> $pattern
     */
    public static function matches(array $path, array $pattern): bool
    {
        if ($pattern === []) {
            return $path === [];
        }
        $head = $pattern[0];
        $rest = \array_slice($pattern, 1);
        if ($head === '**') {
            for ($i = 0; $i <= \count($path); ++$i) {
                if (self::matches(\array_slice($path, $i), $rest)) {
                    return true;
                }
            }

            return false;
        }
        if ($path === []) {
            return false;
        }

        return ($head === '*' || $head === (string) $path[0]) && self::matches(\array_slice($path, 1), $rest);
    }

    /** @return list<string> */
    public static function pattern(string $text): array
    {
        return explode('/', $text);
    }
}
