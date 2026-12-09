<?php declare(strict_types=1);

namespace Zx\Trace;

use Shopware\Core\Framework\Bundle;
use Shopware\Core\System\SystemConfig\SystemConfigService;

/**
 * The shop's configuration service, with every key a traced frame reads or writes recorded. It keeps none
 * of the parent's state: each call goes to the service it decorates.
 */
class TracingSystemConfig extends SystemConfigService
{
    /** @noinspection PhpMissingParentConstructorInspection */
    public function __construct(private readonly SystemConfigService $inner)
    {
    }

    public function get(string $key, ?string $salesChannelId = null)
    {
        Recorder::read(['what' => 'config', 'key' => $key]);

        return $this->inner->get($key, $salesChannelId);
    }

    public function getString(string $key, ?string $salesChannelId = null): string
    {
        Recorder::read(['what' => 'config', 'key' => $key]);

        return $this->inner->getString($key, $salesChannelId);
    }

    public function getInt(string $key, ?string $salesChannelId = null): int
    {
        Recorder::read(['what' => 'config', 'key' => $key]);

        return $this->inner->getInt($key, $salesChannelId);
    }

    public function getFloat(string $key, ?string $salesChannelId = null): float
    {
        Recorder::read(['what' => 'config', 'key' => $key]);

        return $this->inner->getFloat($key, $salesChannelId);
    }

    public function getBool(string $key, ?string $salesChannelId = null): bool
    {
        Recorder::read(['what' => 'config', 'key' => $key]);

        return $this->inner->getBool($key, $salesChannelId);
    }

    public function all(?string $salesChannelId = null): array
    {
        Recorder::read(['what' => 'config', 'key' => '*']);

        return $this->inner->all($salesChannelId);
    }

    public function getDomain(string $domain, ?string $salesChannelId = null, bool $inherit = false): array
    {
        Recorder::read(['what' => 'config', 'key' => rtrim($domain, '.') . '.*']);

        return $this->inner->getDomain($domain, $salesChannelId, $inherit);
    }

    public function set(string $key, $value, ?string $salesChannelId = null /* , bool $silent = true */): void
    {
        Recorder::write(['what' => 'config', 'key' => $key]);
        $this->inner->set($key, $value, $salesChannelId, ...\array_slice(\func_get_args(), 3));
    }

    public function setMultiple(array $values, ?string $salesChannelId = null /* , bool $silent = true */): void
    {
        foreach (array_keys($values) as $key) {
            Recorder::write(['what' => 'config', 'key' => (string) $key]);
        }
        $this->inner->setMultiple($values, $salesChannelId, ...\array_slice(\func_get_args(), 2));
    }

    public function delete(string $key, ?string $salesChannel = null /* , bool $silent = true */): void
    {
        Recorder::write(['what' => 'config', 'key' => $key]);
        $this->inner->delete($key, $salesChannel, ...\array_slice(\func_get_args(), 2));
    }

    public function savePluginConfiguration(Bundle $bundle, bool $override = false): void
    {
        $this->inner->savePluginConfiguration($bundle, $override);
    }

    public function saveConfig(array $config, string $prefix, bool $override): void
    {
        $this->inner->saveConfig($config, $prefix, $override);
    }

    public function deletePluginConfiguration(Bundle $bundle): void
    {
        $this->inner->deletePluginConfiguration($bundle);
    }

    public function deleteExtensionConfiguration(string $extensionName, array $config): void
    {
        $this->inner->deleteExtensionConfiguration($extensionName, $config);
    }

    public function reset(): void
    {
        $this->inner->reset();
    }
}
