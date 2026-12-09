<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Contracts\Translation\LocaleAwareInterface;
use Symfony\Contracts\Translation\TranslatorInterface;
use Zx\Host\Host;

/**
 * The plugin's own snippets are in the host, byte for byte (plugin/.../Resources/snippet): a key of
 * the plugin is translated here, in the language of the customer the call is for (BusCall sets the
 * locale from the sales channel context), else in en-GB. A key the plugin does not bring is Shopware's
 * or another extension's: it is returned as it is, with its parameters remembered, and where the
 * text reaches the customer (a flash message) the shop translates it.
 */
class Translator implements TranslatorInterface, LocaleAwareInterface
{
    /** @var array<string, array<string, mixed>> */
    public array $used = [];

    private string $locale = 'en-GB';

    /** @var array<string, array<string, string>>|null locale -> key -> text */
    private ?array $snippets = null;

    public function trans(string $id, array $parameters = [], ?string $domain = null, ?string $locale = null): string
    {
        $this->snippets ??= self::load(Host::$root . '/plugin');
        $text = $this->snippets[$locale ?? $this->locale][$id] ?? $this->snippets['en-GB'][$id] ?? null;
        if ($text === null) {
            $this->used[$id] = $parameters;

            return $id;
        }

        return strtr($text, array_map('strval', array_filter($parameters, static fn ($v) => \is_scalar($v) || $v instanceof \Stringable)));
    }

    public function getLocale(): string
    {
        return $this->locale;
    }

    public function setLocale(string $locale): void
    {
        $this->locale = $locale;
    }

    /**
     * Every snippet file of the plugin: <name>.<locale>.json or <locale>/<name>.json, nested keys joined by dots.
     *
     * @return array<string, array<string, string>>
     */
    public static function load(string $plugin): array
    {
        $out = [];
        if (!is_dir($plugin)) {
            return $out;
        }
        $files = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($plugin, \FilesystemIterator::SKIP_DOTS));
        foreach ($files as $file) {
            $path = str_replace('\\', '/', (string) $file);
            if (!str_ends_with($path, '.json') || !str_contains($path, '/Resources/snippet/') || str_contains($path, '/vendor/')) {
                continue;
            }
            if (preg_match('~\.([a-z]{2}-[A-Z]{2})\.json$~', $path, $m) !== 1 && preg_match('~/([a-z]{2}-[A-Z]{2})/[^/]+\.json$~', $path, $m) !== 1) {
                continue;
            }
            $data = json_decode((string) file_get_contents($path), true);
            if (\is_array($data)) {
                $out[$m[1]] = array_merge($out[$m[1]] ?? [], self::flat($data, ''));
            }
        }

        return $out;
    }

    /** @param array<mixed> $data @return array<string, string> */
    private static function flat(array $data, string $prefix): array
    {
        $out = [];
        foreach ($data as $key => $value) {
            if (\is_array($value)) {
                $out += self::flat($value, $prefix . $key . '.');
            } elseif (\is_string($value)) {
                $out[$prefix . $key] = $value;
            }
        }

        return $out;
    }
}
