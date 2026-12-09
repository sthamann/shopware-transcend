<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/**
 * Objects that are services or handles, not data: they do not cross the wire. A service is an object of a
 * class the side's container builds (Opaque::services, filled from it), an object with a destructor, or
 * one of the types below. The other side gets
 * nothing in their place (null, or the property stays unset), and code that uses them there fails,
 * which says what it needed.
 */
final class Opaque
{
    private const TYPES = [
        \Closure::class, \Generator::class, \PDO::class, \Reflector::class, \WeakMap::class, \WeakReference::class,
        'Doctrine\DBAL\Connection', 'Psr\Container\ContainerInterface', 'Psr\Log\LoggerInterface',
        'Psr\EventDispatcher\EventDispatcherInterface', 'Symfony\Contracts\EventDispatcher\EventDispatcherInterface',
        'Symfony\Component\HttpFoundation\Session\SessionInterface', 'Symfony\Component\HttpFoundation\RequestStack',
        'Symfony\Component\DependencyInjection\ContainerInterface', 'Twig\Environment',
        'Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry',
        'Shopware\Core\Framework\DataAbstractionLayer\EntityRepository',
        'Shopware\Core\System\SalesChannel\Entity\SalesChannelRepository',
        'Symfony\Component\HttpFoundation\Response',
    ];

    /** @var array<string, true> classes the side's container builds as services */
    private static array $services = [];

    /** @param iterable<string> $classes */
    public static function services(iterable $classes): void
    {
        foreach ($classes as $class) {
            self::$services[ltrim($class, '\\')] = true;
        }
        self::$byClass = [];
        ++self::$version;
    }

    /** @var array<string, bool> */
    private static array $destructs = [];

    /** Is an object of this class a service or handle, by its class alone? */
    public static function classIs(string $class): bool
    {
        if (isset(self::$services[ltrim($class, '\\')]) || (self::$destructs[$class] ??= method_exists($class, '__destruct'))) {
            return true;
        }
        foreach (self::TYPES as $type) {
            if (is_a($class, $type, true)) {
                return true;
            }
        }

        return false;
    }

    public static function is(object $value): bool
    {
        // by its class alone, so once per class: an object with a destructor holds something (a lock, a
        // file, a connection) that it gives back when it goes, and a copy would give back what it never had
        return self::$byClass[$value::class] ??= self::classIs($value::class);
    }

    /** @var array<string, bool> */
    private static array $byClass = [];

    private static int $version = 0;

    /** Changes when services() does: what was worked out from is() before is to be worked out again. */
    public static function version(): int
    {
        return self::$version;
    }
}
