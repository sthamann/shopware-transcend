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
    /** The XML namespaces of bundles whose alias is not the last part of it. */
    private const NAMESPACES = ['framework' => 'http://symfony.com/schema/dic/symfony'];

    /** @param ?string $namespace the XML namespace a service file names the bundle by, where it is known */
    public function __construct(private readonly string $alias, private readonly ?string $namespace = null)
    {
    }

    public function load(array $configs, ContainerBuilder $container): void
    {
    }

    public function getNamespace(): string
    {
        // as Symfony's bundles name theirs: an XML service file finds the bundle by this, not by the alias
        return $this->namespace ?? self::NAMESPACES[$this->alias] ?? 'http://symfony.com/schema/dic/' . $this->alias;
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
