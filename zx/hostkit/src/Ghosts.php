<?php declare(strict_types=1);

namespace Zx\Host;

use Symfony\Component\VarExporter\ProxyHelper;

/**
 * Lazy objects for what the shop did not send yet (Zx\Bus\Wire\Lazy): a subclass of the shop's class,
 * made by Symfony's ProxyHelper, whose properties are filled when the plugin's code first touches
 * one. Here filling means asking the shop: the hook stops (Pending) and runs again with the node.
 */
final class Ghosts
{
    /** @var array<class-string, class-string|false> */
    private static array $classes = [];

    /** @param \Closure(object): void $initializer */
    public static function make(string $class, \Closure $initializer): ?object
    {
        $ghost = self::$classes[$class] ??= self::generate($class);

        return $ghost === false ? null : $ghost::createLazyGhost($initializer);
    }

    /** @return class-string|false */
    private static function generate(string $class): string|false
    {
        try {
            $r = new \ReflectionClass($class);
            $name = 'ZxGhost_' . md5($class . '|' . hash_file('crc32b', __FILE__));
            if (!class_exists($name, false)) {
                $file = Host::var('cache/ghosts/' . $name . '.php');
                if (!is_file($file)) {
                    @mkdir(\dirname($file), 0700, true);
                    file_put_contents($file, "<?php\n\nclass $name" . ProxyHelper::generateLazyGhost($r) . "\n");
                }
                require $file;
            }

            return $name;
        } catch (\Throwable) {
            return false; // final, readonly or abstract: the shop sends it whole next time
        }
    }
}
