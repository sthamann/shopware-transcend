<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\System\SystemConfig\SystemConfigService;
use Zx\Host\Host;

/**
 * The shop's configuration, read and written through the Admin API. A domain ("MyPlugin.config") is
 * fetched once per request and sales channel; the shop applies the inheritance from the global value.
 */
class SystemConfig extends SystemConfigService
{
    /** @var array<string, array<string, mixed>> */
    private array $domains = [];

    /** @var array<string, true>|null keys of settings that are lists in the plugin (sw-tagged-field) */
    private static ?array $lists = null;

    public function __construct()
    {
    }

    public function get(string $key, ?string $salesChannelId = null)
    {
        $parts = explode('.', $key);
        $domain = \count($parts) > 2 ? $parts[0] . '.' . $parts[1] : $parts[0];
        $values = $this->getDomain($domain, $salesChannelId, true);
        if (\array_key_exists($key, $values)) {
            return $values[$key];
        }
        // a key below a stored value: 'a.b.c.d' inside the array stored at 'a.b.c'
        $pointer = $values;
        $path = $domain;
        foreach (\array_slice($parts, \count($parts) > 2 ? 2 : 1) as $i => $part) {
            $path .= '.' . $part;
            if (\is_array($pointer) && \array_key_exists($path, $pointer)) {
                $pointer = $pointer[$path];
                $path = '';
                continue;
            }
            if ($path === '' || !\is_array($pointer) || !\array_key_exists($part, $pointer)) {
                return null;
            }
            $pointer = $pointer[$part];
        }

        return $pointer;
    }

    /**
     * Values the shop sent along with a synchronous hook (the logic graph names the domains a handler
     * reads): the read needs no call back to the shop.
     *
     * @param array<string, mixed> $values the domain with inheritance applied, as getDomain(..., true) gives it
     */
    public function seed(string $domain, ?string $salesChannelId, array $values): void
    {
        $this->domains[rtrim(trim($domain), '.') . '|' . $salesChannelId . '|1'] = self::lists($values);
    }

    /**
     * A setting the plugin keeps as a list of words (<component name="sw-tagged-field"> in its config.xml)
     * is a textarea in the app, one word per line: the plugin is given the list it reads.
     *
     * @param array<string, mixed> $values
     *
     * @return array<string, mixed>
     */
    public static function lists(array $values): array
    {
        if (self::$lists === null) {
            self::$lists = [];
            $file = Host::$root . '/plugin/' . trim((string) (Host::$config['plugin']['resources'] ?? 'src/Resources'), '/') . '/config/config.xml';
            $xml = is_file($file) ? (string) file_get_contents($file) : '';
            if (preg_match_all('~<component\b[^>]*\bname="sw-tagged-field"[^>]*>.*?<name>\s*([^<\s]+)\s*</name>~s', $xml, $m) > 0) {
                foreach ($m[1] as $name) {
                    self::$lists[(string) (Host::$config['app'] ?? '') . '.config.' . $name] = true;
                }
            }
        }
        foreach ($values as $key => $value) {
            if (isset(self::$lists[$key]) && \is_string($value)) {
                $values[$key] = array_values(array_filter(array_map('trim', preg_split('~[\r\n,]+~', $value) ?: []), static fn (string $v) => $v !== ''));
            }
        }

        return $values;
    }

    public function getDomain(string $domain, ?string $salesChannelId = null, bool $inherit = false): array
    {
        $domain = rtrim(trim($domain), '.');
        $memo = $domain . '|' . $salesChannelId . '|' . (int) $inherit;
        if (!isset($this->domains[$memo])) {
            $query = http_build_query(array_filter(['domain' => $domain, 'salesChannelId' => $salesChannelId, 'inherit' => $inherit ? '1' : null]));
            $values = (array) Host::shop()->admin('GET', '/_action/system-config?' . $query);
            if ($domain === Host::$config['app'] . '.config' && ($inherit || $salesChannelId === null)) {
                $values += $this->defaults();              // what a shop stores when it installs the plugin
            }
            $this->domains[$memo] = self::lists($values);
        }

        return $this->domains[$memo];
    }

    /**
     * The default values of the plugin's own config.xml. A shop writes them into its configuration when it
     * installs a plugin. The app's config.xml cannot carry every field (a field drawn by the plugin's own
     * admin component is not allowed in an app), so the shop never stored those: the host answers with them.
     *
     * @return array<string, mixed>
     */
    private function defaults(): array
    {
        static $defaults = null;
        if ($defaults !== null) {
            return $defaults;
        }
        $defaults = [];
        $file = Host::$root . '/plugin/' . trim((string) (Host::$config['plugin']['resources'] ?? 'src/Resources'), '/') . '/config/config.xml';
        if (!is_file($file)) {
            return $defaults;
        }
        try {
            foreach ((new \Shopware\Core\System\SystemConfig\Util\ConfigReader())->read($file) as $tab) {
                foreach ($tab['cards'] ?? [$tab] as $card) {
                    foreach ($card['elements'] ?? [] as $element) {
                        if (isset($element['name'], $element['defaultValue'])) {
                            $defaults[Host::$config['app'] . '.config.' . $element['name']] = $element['defaultValue'];
                        }
                    }
                }
            }
        } catch (\Throwable) {
            // a config.xml Shopware cannot read: a shop would have stored nothing either
        }

        return $defaults;
    }

    public function all(?string $salesChannelId = null): array
    {
        return $this->getDomain(Host::$config['app'] . '.config', $salesChannelId, true);
    }

    public function set(string $key, $value, ?string $salesChannelId = null): void
    {
        $this->setMultiple([$key => $value], $salesChannelId);
    }

    public function setMultiple(array $values, ?string $salesChannelId = null): void
    {
        Host::shop()->admin('POST', '/_action/system-config' . ($salesChannelId ? '?salesChannelId=' . $salesChannelId : ''), $values);
        $this->domains = [];
    }

    public function delete(string $key, ?string $salesChannel = null): void
    {
        $this->setMultiple([$key => null], $salesChannel);
    }

    public function trace(string $key, \Closure $param)
    {
        return $param();
    }

    public function getTrace(string $key): array
    {
        return [];
    }

    public function reset(): void
    {
        $this->domains = [];
    }
}
