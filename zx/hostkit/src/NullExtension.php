<?php declare(strict_types=1);

namespace Zx\Host;

use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\Extension\ExtensionInterface;

/**
 * Stands for a bundle of the shop that a plugin configures (monolog, shopware, framework).
 * The configuration is the shop's to apply; here it is accepted and set aside.
 */
final class NullExtension implements ExtensionInterface
{
    public function __construct(private readonly string $alias)
    {
    }

    public function load(array $configs, ContainerBuilder $container): void
    {
    }

    public function getNamespace(): string
    {
        return 'http://zx.invalid/schema/' . $this->alias;
    }

    public function getXsdValidationBasePath(): string|false
    {
        return false;
    }

    public function getAlias(): string
    {
        return $this->alias;
    }
}
