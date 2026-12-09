<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Checkout\Cart\CartDataCollectorInterface;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Framework\Struct\Struct;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Bus\Wire\Changes;
use Zx\Bus\Wire\Classes;
use Zx\Bus\Wire\Lazy;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\Tree;
use Zx\Bus\Wire\Trusted;
use Zx\Host\BusChannel;
use Zx\Host\Ghosts;
use Zx\Host\Host;
use Zx\Host\Pending;
use Zx\Host\Refused;
use Zx\Host\Remote\Registry;
use Zx\Host\ShopClient;

/**
 * A synchronous hook (the ZX bus, zx/buskit): the shop is in the middle of its own work and waits.
 *
 * The shop sends trees of its objects, by hash once the host has them. The host builds the objects,
 * runs the plugin's own code on them and answers with the changes (or with what it still needs from
 * the shop: BusChannel). The plugin's code is the same code that ran in the shop; only what it asks
 * the shop for is answered differently.
 *
 *   cart.process      the plugin's collector (when it is one) and processor
 *   event.sync        the plugin's listener
 *   service.decorate  the plugin's decorator; its inner service is a Relay
 */
final class BusCall
{
    private const KEEP_BYTES = 64 * 1024 * 1024;

    /** @var array<string, mixed> trees by hash, most recently used last */
    private static array $trees = [];

    private static int $bytes = 0;

    /** @var array<string, bool> class -> does the shop have it */
    private static array $shopHas = [];

    /** @param array<string, mixed> $payload */
    public static function handle(ShopClient $shop, array $payload): array
    {
        $started = hrtime(true);
        $hook = (array) ($payload['hook'] ?? []);
        $trees = [];
        $missing = [];
        foreach ((array) ($payload['parts'] ?? []) as $name => $part) {
            $hash = (string) ($part['h'] ?? '');
            if (\array_key_exists('v', (array) $part)) {
                self::keep($hash, $part['v']);
            }
            if (!\array_key_exists($hash, self::$trees)) {
                $missing[] = (string) $name;
                continue;
            }
            $tree = self::$trees[$hash];
            unset(self::$trees[$hash]);
            self::$trees[$hash] = $tree; // most recently used
            $trees[(string) $name] = $tree;
        }
        if ($missing !== []) {
            return ['missing' => $missing];
        }

        $registry = Registry::instance();
        $decoded = hrtime(true);
        $trusted = new Trusted(static function (string $entity, ?string $class) use ($registry) {
            if (!$registry->has($entity)) {
                return null;
            }
            try {
                return $class !== null && class_exists($class) ? $registry->get($class) : $registry->getByEntityName($entity);
            } catch (\Throwable) {
                return $registry->getByEntityName($entity);
            }
        });
        // what the shop left out comes as ghosts; what it sent since replaces them before anything is built
        $trees = Lazy::fill($trees, (array) ($payload['nodes'] ?? []));
        $early = [];
        $ghost = static function (string $class, int $id, array $path) use (&$early): object {
            $object = Ghosts::make($class, static function () use ($id, $path): void {
                Host::busChannel()?->needNode($id, $path);
                throw new Pending('the shop\'s object at ' . implode('/', $path));
            });
            if ($object === null) {
                $early[$id] = $path; // no lazy object of this class: asked for at once

                return (new \ReflectionClass($class))->newInstanceWithoutConstructor();
            }

            return $object;
        };
        $rebuild = new Rebuild($trusted, null, $ghost);
        $objects = $rebuild->roots($trees);
        $built = hrtime(true);
        if ($early !== []) {
            $needs = [];
            foreach ($early as $id => $path) {
                $needs['node:' . $id] = ['kind' => 'node', 'id' => $id, 'path' => $path];
            }

            return ['need' => $needs, 'used' => [], 'ms' => round((hrtime(true) - $started) / 1e6, 3), 'pluginMs' => 0.0];
        }
        $rootNames = array_values(array_filter((array) ($payload['roots'] ?? []), static fn ($n) => \array_key_exists($n, $objects)));
        if (isset($payload['customer']['accessKey'])) {
            $shop->accessKey = (string) $payload['customer']['accessKey'];
            $shop->contextToken = isset($payload['customer']['token']) ? (string) $payload['customer']['token'] : null;
        } else {
            try {
                self::customer($shop, $objects);
            } catch (Pending) {
                // the context's sales channel was not sent; the shop names the customer along from now on
            }
        }

        $foreign = static fn (object $o): bool => !self::shopHas(Classes::name($o));
        $channel = new BusChannel((array) ($payload['supplied'] ?? []), array_intersect_key($trees, array_flip($rootNames)),
            array_diff_key($trees, array_flip($rootNames)), $rebuild, $foreign, $trusted);
        $channel->roots = array_intersect_key($objects, array_flip($rootNames));
        $channel->innerFirst = isset($payload['innerFirst']['method']) ? (array) $payload['innerFirst'] : null;
        $given = array_diff_key($objects, $channel->roots);

        Host::useBus($channel);
        $ran = hrtime(true);
        $returned = null;
        $failure = null;
        \Zx\Host\Remote\Replica::beginRound();
        try {
            $returned = self::run($hook, $channel, $given);
        } catch (Pending) {
        } catch (\Throwable $e) {
            $failure = $e;
        } finally {
            Host::useBus(null);
            // what the plugin wrote to its tables stands only for the round that answers
            \Zx\Host\Remote\Replica::endRound($channel->needs === [] && $failure === null);
        }
        $pluginMs = (hrtime(true) - $ran) / 1e6;
        if ($channel->needs !== []) {
            return ['need' => $channel->needs, 'used' => array_keys($channel->used), 'ms' => round((hrtime(true) - $started) / 1e6, 3), 'pluginMs' => round($pluginMs, 3)];
        }
        if ($failure !== null) {
            throw $failure;
        }
        $diffed = hrtime(true);
        $ops = Changes::diff(array_intersect_key($trees, $channel->roots), $channel->roots, $rebuild->paths, $foreign, array_diff_key($trees, $channel->roots));

        return [
            'ops' => $ops,
            'ret' => $returned === null ? null : (new Tree($foreign, $rebuild->paths))->node($returned, ['return']),
            'effects' => $channel->effects,
            'used' => array_keys($channel->used),
            'ms' => round((hrtime(true) - $started) / 1e6, 3),
            'pluginMs' => round($pluginMs, 3),
            'steps' => ['take' => round(($decoded - $started) / 1e6, 3), 'build' => round(($built - $decoded) / 1e6, 3),
                'diff' => round((hrtime(true) - $diffed) / 1e6, 3)],
        ];
    }

    /** @param array<string, mixed> $given */
    private static function run(array $hook, BusChannel $channel, array $given): mixed
    {
        $linker = Host::linker();
        $service = (string) ($hook['service'] ?? '');
        if ($service === '' || !$linker->has($service)) {
            throw new Refused(404, 'The plugin has no service ' . $service . '.');
        }
        $object = $linker->get($service);
        $roots = &$channel->roots;
        switch ($hook['hook'] ?? null) {
            case 'cart.process':
                if (!$object instanceof CartProcessorInterface) {
                    throw new Refused(422, $service . ' is not a cart processor.');
                }
                $data = $given['data'] ?? new CartDataCollection();
                if (!empty($hook['collect']) && $object instanceof CartDataCollectorInterface) {
                    $object->collect($data, $roots['original'], $given['context'], $given['behavior']);
                }
                $object->process($data, $roots['original'], $roots['toCalculate'], $given['context'], $given['behavior']);

                return null;
            case 'cart.collect':
                if (!$object instanceof CartDataCollectorInterface) {
                    throw new Refused(422, $service . ' is not a cart collector.');
                }
                $object->collect($roots['data'], $roots['original'], $given['context'], $given['behavior']);

                return null;
            case 'event.sync':
                $method = (string) ($hook['method'] ?? '');
                $dispatcher = $linker->has('event_dispatcher') ? $linker->get('event_dispatcher') : null;
                $object->$method($roots['event'], (string) ($hook['event'] ?? ''), $dispatcher);

                return null;
            case 'service.decorate':
                $method = (string) ($hook['method'] ?? '');
                $arguments = [];
                foreach ($given + $roots as $name => $value) {
                    $arguments[(int) substr((string) $name, 1)] = $value;
                }
                ksort($arguments);
                $channel->arguments = array_values($arguments);

                return $object->$method(...array_values($arguments));
        }
        throw new Refused(422, 'The host does not run hooks of kind ' . ($hook['hook'] ?? '?') . '.');
    }

    /** The customer of the hook: where the Store API is to be asked as them. @param array<string, mixed> $objects */
    private static function customer(ShopClient $shop, array $objects): void
    {
        foreach ($objects as $object) {
            $context = $object instanceof SalesChannelContext ? $object
                : (\is_object($object) && method_exists($object, 'getSalesChannelContext') ? $object->getSalesChannelContext() : null);
            if ($context instanceof SalesChannelContext) {
                $shop->accessKey = $context->getSalesChannel()->getAccessKey();
                $shop->contextToken = $context->getToken();

                return;
            }
        }
    }

    /** Is the class one the shop can build itself (from Shopware's packages), or one only the host has? */
    private static function shopHas(string $class): bool
    {
        if (!isset(self::$shopHas[$class])) {
            static $vendor = null;
            $vendor ??= substr((string) (new \ReflectionClass(Struct::class))->getFileName(), 0, (int) strpos((string) (new \ReflectionClass(Struct::class))->getFileName(), '/vendor/') + 8);
            $file = (string) (new \ReflectionClass($class))->getFileName();
            self::$shopHas[$class] = $file !== '' && str_starts_with($file, $vendor);
        }

        return self::$shopHas[$class];
    }

    private static function keep(string $hash, mixed $tree): void
    {
        if (isset(self::$trees[$hash])) {
            return;
        }
        $size = \strlen((string) json_encode($tree));
        self::$trees[$hash] = $tree;
        self::$bytes += $size;
        while (self::$bytes > self::KEEP_BYTES && \count(self::$trees) > 1) {
            $oldest = array_key_first(self::$trees);
            self::$bytes -= \strlen((string) json_encode(self::$trees[$oldest]));
            unset(self::$trees[$oldest]);
        }
    }
}
