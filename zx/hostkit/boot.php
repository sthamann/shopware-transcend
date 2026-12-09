<?php declare(strict_types=1);

/*
 * ZX host: runs a Shopware plugin's own PHP outside the shop.
 *
 * The plugin's classes are loaded unchanged. What they ask Shopware for (repositories, the cart, the
 * configuration, the router) is answered by classes in src/Remote, which reach the shop through the
 * interfaces an app has: Admin API, Store API, the context gateway and webhooks.
 */

namespace Zx\Host;

$root = \dirname(__DIR__);
// ZX_VENDOR: one autoloader, or several separated by ':' (Shopware in one place, the plugin's packages in another)
foreach (explode(':', getenv('ZX_VENDOR') ?: $root . '/vendor/autoload.php') as $vendor) {
    if (!is_file($vendor)) {
        fwrite(\PHP_SAPI === 'cli' ? \STDERR : fopen('php://output', 'w'), "No Composer autoloader at $vendor. Run composer install, or set ZX_VENDOR.\n");
        exit(1);
    }
    require $vendor;
}

spl_autoload_register(static function (string $class): void {
    if (str_starts_with($class, 'Zx\\Bus\\Wire\\')) {
        // the wire format, the same files as in the shop's bus (zx/buskit/ZxBus/src/Wire)
        $file = __DIR__ . '/wire/' . substr($class, \strlen('Zx\\Bus\\Wire\\')) . '.php';
        if (is_file($file)) {
            require $file;
        }

        return;
    }
    if (str_starts_with($class, __NAMESPACE__ . '\\')) {
        $file = __DIR__ . '/src/' . str_replace('\\', '/', substr($class, \strlen(__NAMESPACE__) + 1)) . '.php';
        if (is_file($file)) {
            require $file;
        }
    }
});

Host::boot($root);
