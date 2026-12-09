<?php declare(strict_types=1);

namespace Zx\Bus;

/** The registered hooks: var/zx-bus/hooks.json, a list of {app, url, hook}. */
final class Registry
{
    public static function file(string $projectDir): string
    {
        return rtrim($projectDir, '/') . '/var/zx-bus/hooks.json';
    }

    /** @return list<array{app: string, url: string, hook: array<string, mixed>}> */
    public static function read(string $file): array
    {
        if (!is_file($file)) {
            return [];
        }
        $all = json_decode((string) file_get_contents($file), true);
        $out = [];
        foreach (\is_array($all) ? $all : [] as $bundle) {
            foreach ((array) ($bundle['hooks'] ?? []) as $hook) {
                $out[] = ['app' => (string) $bundle['app'], 'url' => rtrim((string) $bundle['url'], '/'), 'hook' => $hook];
            }
        }

        return $out;
    }

    /** Adds or replaces the hooks of one app. @param array<string, mixed> $bundle */
    public static function register(string $file, array $bundle): void
    {
        $all = is_file($file) ? (array) json_decode((string) file_get_contents($file), true) : [];
        $all = array_values(array_filter($all, static fn (array $b): bool => ($b['app'] ?? null) !== $bundle['app']));
        $all[] = $bundle;
        @mkdir(\dirname($file), 0775, true);
        file_put_contents($file, json_encode($all, \JSON_PRETTY_PRINT | \JSON_UNESCAPED_SLASHES));
    }
}
