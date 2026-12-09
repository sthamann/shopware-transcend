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
        $this->domains[rtrim(trim($domain), '.') . '|' . $salesChannelId . '|1'] = $values;
    }

    public function getDomain(string $domain, ?string $salesChannelId = null, bool $inherit = false): array
    {
        $domain = rtrim(trim($domain), '.');
        $memo = $domain . '|' . $salesChannelId . '|' . (int) $inherit;
        if (!isset($this->domains[$memo])) {
            $query = http_build_query(array_filter(['domain' => $domain, 'salesChannelId' => $salesChannelId, 'inherit' => $inherit ? '1' : null]));
            $this->domains[$memo] = (array) Host::shop()->admin('GET', '/_action/system-config?' . $query);
        }

        return $this->domains[$memo];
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
