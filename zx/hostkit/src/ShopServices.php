<?php declare(strict_types=1);

namespace Zx\Host;

use Zx\Bus\Wire\Changes;
use Zx\Host\Remote\Registry;
use Zx\Bus\Wire\Classes;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\Tree;
use Zx\Bus\Wire\Trusted;

/**
 * A service of the shop the plugin's code calls (a document generator, a number range, the mailer, a
 * cart calculator): it runs in the shop, as the app. The arguments cross as a tree; what the service
 * changed on them comes back as operations, its return value as a tree.
 *
 * Inside a synchronous hook the call is a need of the running conversation, answered at once by the
 * shop (BusChannel::service). Outside one (an Admin API route of the plugin, a scheduled task, a
 * webhook) it is one Admin API call, POST /api/_action/zx-bus/service, made with the app's token. The
 * shop runs only services the app's registration names and its policy allows, and every Context it
 * passes on carries the app's rights.
 */
final class ShopServices
{
    /** @param list<mixed> $arguments */
    public static function call(string $service, string $method, array $arguments): mixed
    {
        $foreign = static fn (object $o): bool => !self::shopHas(Classes::name($o));
        $tree = new Tree($foreign);
        $node = $tree->node(array_values($arguments), ['args']);
        $bus = Host::busChannel();
        if ($bus !== null) {
            $answer = $bus->service($service, $method, $node);
        } else {
            $answer = (array) Host::shop()->admin('POST', '/_action/zx-bus/service', ['service' => $service, 'method' => $method, 'args' => $node]);
        }
        $trusted = new Trusted(static fn (string $entity, ?string $class) => Registry::instance()->has($entity)
            ? ($class !== null && class_exists($class) ? Registry::instance()->get($class) : Registry::instance()->getByEntityName($entity)) : null);
        $live = ['args' => array_values($arguments)];
        Changes::apply($live, (array) ($answer['ops'] ?? []), $trusted);
        if (($answer['ret'] ?? null) === null) {
            return null;
        }

        return (new Rebuild($trusted, static fn (array $path) => Changes::at($live, $path)))->value($answer['ret'], ['return']);
    }

    /** @var array<string, bool> */
    private static array $shopHas = [];

    private static function shopHas(string $class): bool
    {
        if (!isset(self::$shopHas[$class])) {
            $file = (string) (new \ReflectionClass($class))->getFileName();
            self::$shopHas[$class] = $file !== '' && str_contains($file, '/vendor/');
        }

        return self::$shopHas[$class];
    }
}
