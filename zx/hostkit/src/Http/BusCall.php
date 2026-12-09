<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Checkout\Cart\CartDataCollectorInterface;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Checkout\Cart\Price\AmountCalculator;
use Shopware\Core\Checkout\Cart\Price\CashRounding;
use Shopware\Core\Checkout\Cart\Tax\PercentageTaxRuleBuilder;
use Shopware\Core\Checkout\Cart\Tax\TaxCalculator;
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
 *   cart.bundle       several of its processors that follow each other in the shop, in one call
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
                if (!isset(self::$trees[$hash])) {
                    PartStore::instance()->put($hash, $part['v']);
                }
                self::keep($hash, $part['v']);
            } elseif (!\array_key_exists($hash, self::$trees)) {
                // another worker (or node) took it: the shared store has it
                $shared = PartStore::instance()->get($hash);
                if ($shared !== null) {
                    self::keep($hash, $shared);
                }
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

        self::locale($objects);
        $foreign = static fn (object $o): bool => !self::shopHas(Classes::name($o));
        $channel = new BusChannel((array) ($payload['supplied'] ?? []), array_intersect_key($trees, array_flip($rootNames)),
            array_diff_key($trees, array_flip($rootNames)), $rebuild, $foreign, $trusted);
        $channel->roots = array_intersect_key($objects, array_flip($rootNames));
        $channel->innerFirst = isset($payload['innerFirst']['method']) ? (array) $payload['innerFirst'] : null;
        $given = array_diff_key($objects, $channel->roots);

        // a route of the plugin runs as when the administration calls it in the host: its reads and
        // writes go to the shop at once, not by rounds (a controller writes, then reads what it wrote)
        $direct = ($hook['hook'] ?? null) === 'route.call';
        Host::useBus($direct ? null : $channel);
        Host::$byBus = true;
        $ran = hrtime(true);
        $returned = null;
        $failure = null;
        if (!$direct) {
            \Zx\Host\Remote\Replica::beginRound();
        }
        try {
            $returned = self::run($hook, $channel, $given);
        } catch (Pending $p) {
            if ($channel->needs === []) {
                // nothing to ask for (a route runs once, without rounds): a part was left out, which is an error
                $failure = new \RuntimeException('the plugin read a part of the shop\'s objects that was not sent: ' . $p->getMessage());
            }
        } catch (\Throwable $e) {
            $failure = $e;
        } finally {
            Host::useBus(null);
            Host::$byBus = false;
            // what the plugin wrote to its tables stands only for the round that answers
            if (!$direct) {
                \Zx\Host\Remote\Replica::endRound($channel->needs === [] && $failure === null);
            }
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

    /**
     * The language of the customer the call is for, for the plugin's own snippets (Remote\Translator):
     * from the sales channel context it was given, if there is one and it says.
     *
     * @param array<string, mixed> $objects
     */
    private static function locale(array $objects): void
    {
        $linker = Host::linker();
        if (!$linker->has('translator')) {
            return;
        }
        foreach ($objects as $object) {
            $context = $object instanceof SalesChannelContext ? $object : (\is_object($object) && method_exists($object, 'getSalesChannelContext') ? self::quiet(static fn () => $object->getSalesChannelContext()) : null);
            if ($context instanceof SalesChannelContext) {
                $code = self::quiet(static fn () => $context->getLanguageInfo()->localeCode);
                $translator = $linker->get('translator');
                if (\is_string($code) && $code !== '' && $translator instanceof \Symfony\Contracts\Translation\LocaleAwareInterface) {
                    $translator->setLocale($code);
                }

                return;
            }
        }
    }

    /** What a getter gives, or null where it reads a part not sent (a ghost) or is not there. */
    private static function quiet(\Closure $read): mixed
    {
        try {
            return $read();
        } catch (\Throwable) {
            return null;
        }
    }

    /** @param array<string, mixed> $given */
    private static function run(array $hook, BusChannel $channel, array $given): mixed
    {
        $linker = Host::linker();
        if (($hook['hook'] ?? null) === 'rule.match') {
            return self::rule($hook, $given);
        }
        if (($hook['hook'] ?? null) === 'cart.bundle') {
            return self::bundle($hook, $channel, $given);
        }
        $service = (string) ($hook['service'] ?? '');
        if ($service === '' || !$linker->has($service)) {
            throw new Refused(404, 'The plugin has no service ' . $service . '.');
        }
        $object = $linker->get($service);
        if ($object instanceof \Shopware\Core\Content\Mail\Service\AbstractMailSender || \Zx\Host\Mails::event((string) ($hook['event'] ?? ''))) {
            \Zx\Host\Mails::live(Host::shop());      // the shop delivers its mails to the plugin itself: no replay from its log
        }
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
            case 'service.tagged':
                // a service of the plugin the shop found under a tag: called as the shop called its stand-in
                $method = (string) ($hook['method'] ?? '');
                $arguments = [];
                foreach ($given + $roots as $name => $value) {
                    $arguments[(int) substr((string) $name, 1)] = $value;
                }
                ksort($arguments);

                return $object->$method(...array_values($arguments));
            case 'twig.call':
                $method = (string) ($hook['method'] ?? '');
                $arguments = [];
                foreach ($given as $name => $value) {
                    $arguments[(int) substr((string) $name, 1)] = $value;
                }
                ksort($arguments);
                if (!empty($hook['callable']['needsEnvironment'])) {
                    array_unshift($arguments, $linker->get('twig'));
                }

                return $object->$method(...array_values($arguments));
            case 'route.call':
                return RouteRun::run($hook, $given['request'], $given['context'] ?? null);
        }
        throw new Refused(422, 'The host does not run hooks of kind ' . ($hook['hook'] ?? '?') . '.');
    }

    /**
     * Cart processors of the plugin that the shop runs one right after the other (ZxBus: BusPass::bundle):
     * each in its order, with the cart's amount calculated between them as Shopware's Processor does.
     * The amount the last one leaves is put back: the shop calculates it after the hook itself, and an
     * app does not hand the shop a price.
     *
     * @param array<string, mixed> $hook
     * @param array<string, mixed> $given
     */
    private static function bundle(array $hook, BusChannel $channel, array $given): mixed
    {
        $given['data'] ??= new CartDataCollection();
        $cart = $channel->roots['toCalculate'];
        $price = $cart->getPrice();
        $amount = new AmountCalculator(new CashRounding(), new PercentageTaxRuleBuilder(), new TaxCalculator());
        foreach (array_values((array) ($hook['hooks'] ?? [])) as $i => $member) {
            if (($member['hook'] ?? null) !== 'cart.process') {
                throw new Refused(422, 'A cart bundle holds cart processors only.');
            }
            if ($i > 0) {
                $cart->setPrice($amount->calculate($cart->getLineItems()->getPrices(), $cart->getDeliveries()->getShippingCosts(), $given['context']));
            }
            self::run((array) $member, $channel, $given);
        }
        $cart->setPrice($price);

        return null;
    }

    /**
     * A rule condition of the plugin: its class, with the values the merchant gave it, matches the
     * scope the shop evaluates; or says which fields it has and how the rule builder shows them.
     *
     * @param array<string, mixed> $hook
     * @param array<string, mixed> $given
     */
    private static function rule(array $hook, array $given): mixed
    {
        $class = (string) ($hook['class'] ?? '');
        if (!is_a($class, \Shopware\Core\Framework\Rule\Rule::class, true)) {
            throw new Refused(422, $class . ' is not a rule.');
        }
        $rule = new $class();
        switch ($hook['method'] ?? 'match') {
            case 'getConstraints':
                $out = [];
                foreach ($rule->getConstraints() as $field => $constraints) {
                    foreach ((array) $constraints as $constraint) {
                        $out[$field][] = ['class' => $constraint::class, 'props' => json_decode((string) json_encode(get_object_vars($constraint), \JSON_PARTIAL_OUTPUT_ON_ERROR), true)];
                    }
                }

                return $out;
            case 'getConfig':
                return $rule->getConfig()?->getData();
            case 'match':
                $rule->assign((array) ($given['values'] ?? []));

                return $rule->match($given['scope']);
            default:
                // a method of one of the plugin's own interfaces (canEvaluate, ...), with the condition's values
                $method = (string) $hook['method'];
                if (!method_exists($rule, $method) || !(new \ReflectionMethod($rule, $method))->isPublic()) {
                    throw new Refused(422, $class . ' has no public ' . $method . '.');
                }
                $rule->assign((array) ($given['values'] ?? []));
                $arguments = [];
                for ($i = 0; \array_key_exists('a' . $i, $given); ++$i) {
                    $arguments[] = $given['a' . $i];
                }

                return $rule->$method(...$arguments);
        }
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
