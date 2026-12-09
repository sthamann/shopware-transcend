<?php declare(strict_types=1);

namespace Zx\Bus;

/**
 * Which services of the shop an app may have run for it (ShopServices). An app names the services its
 * plugin was built against (Resources/zx-bus.json, "services"); the merchant sees them when installing.
 * Of those, the shop runs what this policy does not refuse:
 *
 *  - never the database, the container, the kernel, the file systems, the message bus, caches,
 *    plugins and apps, users, integrations and their rights, the store, the system's maintenance;
 *  - never a repository or the writer of the data abstraction layer: data goes through the Admin API,
 *    where the app's role applies;
 *  - some services act for someone: they need the privilege the Admin API asks for the same.
 *
 * Every Context the service gets is the app's (its integration, its role), so what the service
 * writes through the data abstraction layer is checked against the app's rights.
 */
final class ServicePolicy
{
    private const REFUSED = [
        'Doctrine\\', 'Symfony\\Component\\DependencyInjection\\', 'Symfony\\Component\\HttpKernel\\',
        'League\\Flysystem\\', 'Symfony\\Component\\Messenger\\', 'Symfony\\Component\\Cache\\', 'Psr\\Cache\\',
        'Shopware\\Core\\Framework\\Plugin\\', 'Shopware\\Core\\Framework\\App\\', 'Shopware\\Core\\System\\User\\',
        'Shopware\\Core\\System\\Integration\\', 'Shopware\\Core\\Framework\\Api\\Acl\\', 'Shopware\\Core\\Framework\\Store\\',
        'Shopware\\Core\\Maintenance\\', 'Shopware\\Core\\Framework\\Adapter\\Cache\\', 'Shopware\\Core\\Framework\\Update\\',
        'Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository', 'Shopware\\Core\\Framework\\DataAbstractionLayer\\Write\\',
        'Shopware\\Core\\Framework\\Api\\Controller\\', 'Shopware\\Core\\System\\SystemConfig\\',
    ];

    /** class or interface => the Admin API privilege it needs */
    private const PRIVILEGE = [
        'Shopware\\Core\\System\\SalesChannel\\Context\\AbstractSalesChannelContextFactory' => 'api_proxy_switch-customer',
        'Shopware\\Core\\System\\SalesChannel\\Context\\SalesChannelContextServiceInterface' => 'api_proxy_switch-customer',
        'Shopware\\Core\\Content\\Mail\\Service\\AbstractMailService' => 'api_send_email',
        'Shopware\\Core\\Framework\\Adapter\\Cache\\CacheInvalidator' => 'system:clear:cache',
    ];

    /**
     * Services of a refused kind that a plugin needs for one thing, which an app may have done for it
     * with the Admin API's privilege for the same: class => the methods it may call. A plugin that
     * changes what its pages show invalidates their cache tags; the Admin API clears the cache too.
     */
    private const NARROW = [
        'Shopware\\Core\\Framework\\Adapter\\Cache\\CacheInvalidator' => ['invalidate'],
    ];

    /** The methods an app may call on the service, or null for any public one. */
    public static function methods(string $class): ?array
    {
        foreach (self::NARROW as $type => $methods) {
            if (is_a($class, $type, true)) {
                return $methods;
            }
        }

        return null;
    }

    public static function refused(string $id, string $class): ?string
    {
        if (self::methods($class) !== null) {
            return null;
        }
        foreach ([$id, $class] as $name) {
            foreach (self::REFUSED as $prefix) {
                if (str_starts_with($name, $prefix)) {
                    return sprintf('%s is not run for apps (%s)', $id, rtrim($prefix, '\\'));
                }
            }
        }
        if (str_ends_with($id, '.repository') || $id === 'service_container' || $id === 'kernel') {
            return sprintf('%s is not run for apps', $id);
        }

        return null;
    }

    public static function privilege(string $class): ?string
    {
        foreach (self::PRIVILEGE as $type => $privilege) {
            if (is_a($class, $type, true)) {
                return $privilege;
            }
        }

        return null;
    }
}
