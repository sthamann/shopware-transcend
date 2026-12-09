<?php declare(strict_types=1);

namespace Zx\Bus;

/** The registered hooks: var/zx-bus/hooks.json, a list of {app, url, hook}. */
final class Registry
{
    public static function file(string $projectDir): string
    {
        return rtrim($projectDir, '/') . '/var/zx-bus/hooks.json';
    }

    /** Apps carry their hooks themselves: Resources/zx-bus.json in the app (written by `zx host`). */
    public static function appFiles(string $projectDir): array
    {
        return glob(rtrim($projectDir, '/') . '/custom/apps/*/Resources/zx-bus.json') ?: [];
    }

    /**
     * The hooks of every app that carries them, and those registered by command; an app's own file
     * wins. An app registers hooks for itself only: the bundle's name is the app's folder.
     *
     * @return list<array{app: string, url: string, hook: array<string, mixed>}>
     */
    public static function all(string $projectDir): array
    {
        $byApp = [];
        foreach (self::read(self::file($projectDir)) as $r) {
            $byApp[$r['app']][] = $r;
        }
        $fromApps = [];
        foreach (self::appFiles($projectDir) as $file) {
            $app = basename(\dirname($file, 2));
            $fromApps[$app] = [];
            $bundle = json_decode((string) file_get_contents($file), true);
            if (!\is_array($bundle) || !\is_string($bundle['url'] ?? null)) {
                continue;
            }
            foreach ((array) ($bundle['hooks'] ?? []) as $hook) {
                $fromApps[$app][] = ['app' => $app, 'url' => rtrim($bundle['url'], '/'), 'hook' => $hook];
            }
        }

        return array_merge(...array_values(array_merge($byApp, $fromApps)), ...[[]]);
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
