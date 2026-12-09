<?php declare(strict_types=1);

namespace Zx\Host;

use Symfony\Component\Config\FileLocator;
use Symfony\Component\DependencyInjection\Argument\ArgumentInterface;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\Definition;
use Symfony\Component\DependencyInjection\Loader\PhpFileLoader;
use Symfony\Component\DependencyInjection\Loader\XmlFileLoader;
use Symfony\Component\DependencyInjection\Reference;

/**
 * Shopware's own service definitions, read from the files Shopware ships, without starting Shopware.
 *
 * They are used for two things: to know which entity definitions exist, and to give the plugin one of
 * Shopware's services as it is, when that service and everything below it needs nothing but what the
 * host can answer (a price calculator, a builder, a service that only uses repositories).
 */
final class Shopware
{
    private static ?ContainerBuilder $scratch = null;

    public static function definitions(): ContainerBuilder
    {
        if (self::$scratch !== null) {
            return self::$scratch;
        }
        $scratch = new ContainerBuilder();
        foreach (\Composer\InstalledVersions::getInstalledPackages() as $package) {
            if (!preg_match('#^(shopware|store\.shopware\.com|swag)/#', $package)) {
                continue;
            }
            $path = \Composer\InstalledVersions::getInstallPath($package);
            if ($path === null || !is_dir($path) || str_contains($package, 'dev-tools')) {
                continue;
            }
            $path = (string) realpath($path);
            $locator = new FileLocator($path);
            $php = new PhpFileLoader($scratch, $locator);
            $xml = new XmlFileLoader($scratch, $locator);
            $files = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($path, \FilesystemIterator::SKIP_DOTS));
            foreach ($files as $file) {
                $name = $file->getPathname();
                if (!str_contains($name, '/DependencyInjection/') || str_contains($name, '/Test/') || str_contains($name, '/tests/')) {
                    continue;
                }
                try {
                    if ($file->getExtension() === 'xml') {
                        $xml->load($name);
                    } elseif ($file->getExtension() === 'php' && str_contains((string) file_get_contents($name), 'ContainerConfigurator')
                        && !preg_match('/^\s*(final\s+|abstract\s+)?class\s/m', (string) file_get_contents($name))) {
                        $php->load($name);
                    }
                } catch (\Throwable) {
                    // a file that needs the kernel to be read contributes nothing
                }
            }
        }

        return self::$scratch = $scratch;
    }

    /** @var array<string, true>|null */
    private static ?array $decorated = null;

    /**
     * Whether a definition of Shopware decorates the service with one that changes what it does. Its
     * caches (`CachedRuleLoader`, `CachedSalesChannelContextFactory`, ...) give what the inner service
     * gives: a copy without them is the same service.
     */
    public static function decorated(string $id): bool
    {
        if (self::$decorated === null) {
            self::$decorated = [];
            foreach (self::definitions()->getDefinitions() as $name => $definition) {
                $inner = $definition->getDecoratedService();
                $class = (string) ($definition->getClass() ?: $name);
                if ($inner !== null && !str_starts_with(substr($class, (int) strrpos('\\' . $class, '\\')), 'Cached')) {
                    self::$decorated[$inner[0]] = true;
                }
            }
        }

        return isset(self::$decorated[$id]);
    }

    /**
     * Shopware's definition of a service together with everything it is built from, if all of that can
     * be answered in `$into` without a trap. The definitions are added to `$into`.
     *
     * @param array<string, bool> $seen
     */
    public static function copy(string $id, ContainerBuilder $into, callable $trapped, array &$added, int $depth = 0, array $seen = []): bool
    {
        if ($into->has($id)) {
            return !$trapped($id);
        }
        $scratch = self::definitions();
        if ($depth > 8 || isset($seen[$id]) || !$scratch->has($id)) {
            return false;
        }
        $seen[$id] = true;
        $target = $id;
        while ($scratch->hasAlias($target)) {
            $target = (string) $scratch->getAlias($target);
        }
        if (!$scratch->hasDefinition($target) || self::decorated($id) || self::decorated($target)) {
            // a service another part of Shopware decorates (the storefront's RequestTransformer, which
            // finds the sales channel by its domain): a copy of the inner one is not the service the
            // plugin gets in the shop. The shop runs it (ShopServices).
            return false;
        }
        if ($target !== $id && $into->has($target)) {
            if ($trapped($target)) {
                return false;
            }
            $added[$id] = $target;

            return true;
        }
        $definition = $scratch->getDefinition($target);
        if ($definition->isAbstract() || $definition->isSynthetic() || $definition->getDecoratedService() !== null
            || $definition instanceof \Symfony\Component\DependencyInjection\ChildDefinition) {
            return false;
        }
        $class = $definition->getClass() ?: $target;
        if (!\is_string($class) || !class_exists($class)) {
            return false;
        }
        $mine = [];
        $ok = self::values([$definition->getArguments(), $definition->getMethodCalls(), $definition->getFactory(), $definition->getProperties(), $definition->getConfigurator()],
            $into, $trapped, $mine, $depth, $seen);
        if (!$ok) {
            return false;
        }
        $added += $mine;
        $added[$target] = clone $definition;
        if ($target !== $id) {
            $added[$id] = $target;
        }

        return true;
    }

    private static function values(mixed $value, ContainerBuilder $into, callable $trapped, array &$added, int $depth, array $seen): bool
    {
        if ($value instanceof Reference) {
            $id = (string) $value;
            if (isset($added[$id])) {
                return true;
            }
            if ($value->getInvalidBehavior() !== \Symfony\Component\DependencyInjection\ContainerInterface::EXCEPTION_ON_INVALID_REFERENCE
                && !$into->has($id) && !self::definitions()->has($id)) {
                return true;        // optional, and nobody has it
            }

            return self::copy($id, $into, $trapped, $added, $depth + 1, $seen);
        }
        if ($value instanceof Definition || $value instanceof ArgumentInterface || $value instanceof \Closure) {
            return false;           // tagged iterators, locators, inline definitions: they need the whole container
        }
        if (\is_string($value) && preg_match_all('/%([^%\s]+)%/', $value, $m)) {
            foreach ($m[1] as $parameter) {
                if (!$into->hasParameter($parameter) && !str_starts_with($parameter, 'env(')) {
                    return false;
                }
            }
            if (str_contains($value, '%env(')) {
                return false;
            }
        }
        if (\is_array($value)) {
            foreach ($value as $item) {
                if (!self::values($item, $into, $trapped, $added, $depth, $seen)) {
                    return false;
                }
            }
        }

        return true;
    }
}
