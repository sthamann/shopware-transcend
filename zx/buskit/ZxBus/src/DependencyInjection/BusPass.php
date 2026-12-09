<?php declare(strict_types=1);

namespace Zx\Bus\DependencyInjection;

use Symfony\Component\Config\Resource\DirectoryResource;
use Symfony\Component\Config\Resource\FileResource;
use Symfony\Component\DependencyInjection\Argument\ServiceClosureArgument;
use Symfony\Component\DependencyInjection\Compiler\CompilerPassInterface;
use Symfony\Component\DependencyInjection\Compiler\PriorityTaggedServiceTrait;
use Symfony\Component\DependencyInjection\Compiler\ServiceLocatorTagPass;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\Definition;
use Symfony\Component\DependencyInjection\Reference;
use Zx\Bus\Hooks\CartBundleHook;
use Zx\Bus\Hooks\CartCollectHook;
use Zx\Bus\Hooks\CartHook;
use Zx\Bus\Hooks\DecoratorHook;
use Zx\Bus\Hooks\EventHook;
use Zx\Bus\Hooks\ProxyWriter;
use Zx\Bus\Hooks\RuleHook;
use Zx\Bus\Hooks\StandInWriter;
use Zx\Bus\Hooks\TaggedHook;
use Zx\Bus\Hooks\TwigHook;
use Zx\Bus\Hooks\TwigHooks;
use Zx\Bus\Registry;

/**
 * Puts every registered hook where the plugin's code was:
 *
 *   cart.process      a cart processor at the plugin processor's priority; processors of one app
 *                     that follow each other with nothing between them become one (CartBundleHook)
 *   event.sync        a listener on the event, at the listener's priority
 *   service.decorate  a decorator of the service, of the type the plugin's decorator has
 *   service.tagged    a stand-in under the plugin's class name, with the plugin service's tags
 *   rule.match        a rule condition of the plugin's name (a stand-in, BusRule)
 *   twig.call         the filters, functions and tests of a Twig extension
 *   route.call        the plugin's routes, at its paths, in the shop's router (RouteLoader)
 *
 * Also writes the list of classes this container builds as services: they are not data, and the
 * wire does not carry them (Wire\Opaque).
 */
final class BusPass implements CompilerPassInterface
{
    use PriorityTaggedServiceTrait;

    /**
     * The class is the plugin's own, loaded here: the plugin is installed in this shop as well. A
     * stand-in from an earlier container (loaded while the cache was cleared) does not count.
     */
    /**
     * The plugin's own interfaces, for the stand-ins to implement. The autoloader takes them only
     * where the shop has no interface of that name.
     *
     * @param list<array<string, mixed>> $interfaces
     *
     * @return array<string, string>
     */
    private static function interfaces(array $interfaces, string $cache): array
    {
        try {
            return StandInWriter::interfaces(self::declared($interfaces), $cache);
        } catch (\Throwable) {
            return [];
        }
    }

    /** @param list<mixed> $interfaces @return list<array<string, mixed>> the entries that name an interface */
    private static function declared(array $interfaces): array
    {
        return array_values(array_filter($interfaces, static fn ($i): bool => \is_array($i) && \is_string($i['name'] ?? null) && $i['name'] !== ''));
    }

    private static function plugins(string $class): bool
    {
        if (!class_exists($class, false)) {
            return false;
        }
        $file = (string) (new \ReflectionClass($class))->getFileName();

        return !str_contains(str_replace('\\', '/', $file), '/zx-bus/standin/');
    }

    public function process(ContainerBuilder $container): void
    {
        $project = (string) $container->getParameter('kernel.project_dir');
        $file = Registry::file($project);
        if (is_file($file)) {
            $container->addResource(new FileResource($file));
        }
        foreach (Registry::appFiles($project) as $appFile) {
            $container->addResource(new FileResource($appFile));
        }
        if (is_dir($project . '/custom/apps')) {
            $container->addResource(new DirectoryResource($project . '/custom/apps', '/zx-bus\.json$/'));
        }
        $cache = (string) $container->getParameter('kernel.cache_dir') . '/zx-bus';
        $standIns = [];
        $routes = [];
        $rules = [];
        $twig = [];
        foreach (Registry::all($project) as $i => $registration) {
            $hook = $registration['hook'];
            switch ($hook['hook'] ?? null) {
                case 'service.tagged':
                    $class = ltrim((string) ($hook['class'] ?? ''), '\\');
                    $type = (string) ($hook['type'] ?? '');
                    $id = (string) ($hook['service'] ?? $class);
                    $why = match (true) {
                        $container->has($id) => 'the shop has a service of that name',
                        self::plugins($class) => 'the shop has a class of that name',
                        !class_exists($type) && !interface_exists($type) => 'the shop has no type ' . $type,
                        default => null,
                    };
                    if ($why !== null) {
                        $container->log($this, sprintf('ZX bus: %s is not put in place: %s', $id, $why));
                        break;
                    }
                    try {
                        $standIns += self::interfaces((array) ($hook['interfaces'] ?? []), $cache);
                        $file = StandInWriter::service($class, $type, array_values((array) ($hook['methods'] ?? [])), (array) ($hook['constants'] ?? []), $cache, self::declared((array) ($hook['interfaces'] ?? [])), (array) ($hook['defaults'] ?? []), (array) ($hook['shopInterfaces'] ?? []));
                    } catch (\Throwable $e) {
                        $container->log($this, sprintf('ZX bus: no stand-in for %s: %s', $class, $e->getMessage()));
                        break;
                    }
                    $standIns[$class] = $file;
                    $container->setDefinition('zx_bus.hook.' . $i, new Definition(TaggedHook::class, [$registration, new Reference('Zx\Bus\Bus')]));
                    $definition = new Definition($class, [new ServiceClosureArgument(new Reference('zx_bus.hook.' . $i))]);
                    $definition->setFile($file);
                    $definition->setPublic(true);
                    foreach ((array) ($hook['tags'] ?? []) as $tag) {
                        $definition->addTag((string) $tag['name'], array_filter((array) ($tag['attrs'] ?? []), static fn ($v) => \is_scalar($v)));
                    }
                    $container->setDefinition($id, $definition);
                    break;
                case 'rule.match':
                    $class = ltrim((string) ($hook['class'] ?? ''), '\\');
                    $name = (string) ($hook['name'] ?? '');
                    if ($name === '' || self::plugins($class) || isset($rules[$name])) {
                        $container->log($this, sprintf('ZX bus: the rule %s is not put in place', $name));
                        break;
                    }
                    $standIns += self::interfaces((array) ($hook['interfaces'] ?? []), $cache);
                    $file = StandInWriter::rule($class, $name, (array) ($hook['properties'] ?? []), $cache, self::declared((array) ($hook['interfaces'] ?? [])));
                    $standIns[$class] = $file;
                    $rules[$name] = true;
                    $container->setDefinition('zx_bus.rule.' . $name, (new Definition(RuleHook::class, [$registration, new Reference('Zx\Bus\Bus'), new Reference('zx_bus.cache')]))->setPublic(true));
                    $definition = new Definition($class);
                    $definition->setFile($file);
                    $definition->addTag('shopware.rule.definition');
                    $container->setDefinition('zx_bus.hook.' . $i, $definition);
                    break;
                case 'twig.call':
                    // one Twig extension for all apps: Twig knows an extension by its class
                    $container->setDefinition('zx_bus.hook.' . $i, new Definition(TwigHook::class, [$registration, new Reference('Zx\Bus\Bus')]));
                    $twig[] = new Reference('zx_bus.hook.' . $i);
                    break;
                case 'route.call':
                    $name = (string) ($hook['route'] ?? '');
                    if ($name !== '' && !empty($hook['path'])) {
                        $routes[$name] = $registration;
                    }
                    break;
                case 'cart.process':
                    $definition = new Definition(CartHook::class, [$registration, new Reference('Zx\Bus\Bus'), new Reference('Zx\Bus\Cart\CartInvariants')]);
                    $definition->addTag('shopware.cart.processor', ['priority' => (int) ($hook['priority'] ?? 0)]);
                    $container->setDefinition('zx_bus.hook.' . $i, $definition);
                    break;
                case 'cart.collect':
                    $definition = new Definition(CartCollectHook::class, [$registration, new Reference('Zx\Bus\Bus')]);
                    $definition->addTag('shopware.cart.collector', ['priority' => (int) ($hook['priority'] ?? 0)]);
                    $container->setDefinition('zx_bus.hook.' . $i, $definition);
                    break;
                case 'event.sync':
                    $definition = new Definition(EventHook::class, [$registration, new Reference('Zx\Bus\Bus')]);
                    $definition->addTag('kernel.event_listener', ['event' => (string) $hook['event'], 'method' => 'handle', 'priority' => (int) ($hook['priority'] ?? 0)]);
                    $container->setDefinition('zx_bus.hook.' . $i, $definition);
                    break;
                case 'service.decorate':
                    $type = (string) ($hook['type'] ?? '');
                    $decorated = (string) ($hook['decorates'] ?? '');
                    if (!$container->has($decorated) || (!class_exists($type) && !interface_exists($type))) {
                        $container->log($this, sprintf('ZX bus: %s cannot be decorated (%s)', $decorated, $type));
                        break;
                    }
                    [$class, $proxy] = ProxyWriter::write($type, self::decoratedMethods($hook, $type), $cache);
                    $container->setDefinition('zx_bus.hook.' . $i . '.call', new Definition(DecoratorHook::class, [$registration, new Reference('Zx\Bus\Bus')]));
                    $definition = new Definition($class, [new Reference('zx_bus.hook.' . $i . '.call'), new Reference('zx_bus.hook.' . $i . '.inner')]);
                    $definition->setFile($proxy);
                    $definition->setDecoratedService($decorated, 'zx_bus.hook.' . $i . '.inner', (int) ($hook['priority'] ?? 0));
                    $container->setDefinition('zx_bus.hook.' . $i, $definition);
                    break;
            }
        }

        self::bundle($container);

        // the routes of the apps' plugins, served by the shop and run in the hosts
        if ($twig !== []) {
            $container->setDefinition(TwigHooks::class, (new Definition(TwigHooks::class, [$twig]))->addTag('twig.extension'));
        }
        $container->setParameter('zx_bus.routes', $routes);
        // where the stand-ins are: the shop builds rules from stored payloads, before any container service
        @mkdir($cache, 0775, true);
        file_put_contents($cache . '/standins.php', '<?php return ' . var_export($standIns, true) . ';');
        $container->setParameter('zx_bus.standins_file', $cache . '/standins.php');
        if (!class_exists(\Shopware\Storefront\Controller\StorefrontController::class)) {
            $container->removeDefinition(\Zx\Bus\Routing\StorefrontRouteController::class);
        }

        // the services of the shop apps may have run for them: named by the app, not refused by the policy
        $allowed = [];
        $references = [];
        foreach (Registry::services($project) as $app => $ids) {
            foreach ($ids as $id) {
                if (!$container->has($id)) {
                    continue;
                }
                $definition = $container->findDefinition($id);
                $class = (string) $container->getParameterBag()->resolveValue((string) ($definition->getClass() ?? $id));
                if (\Zx\Bus\ServicePolicy::refused($id, $class) !== null) {
                    $container->log($this, sprintf('ZX bus: %s asks for %s, which is not run for apps', $app, $id));
                    continue;
                }
                $allowed[$app][] = $id;
                $references[$id] = new Reference($id);
            }
        }
        $container->setParameter('zx_bus.shop_services', $allowed);
        $container->getDefinition('Zx\Bus\ShopServices')->replaceArgument(0, ServiceLocatorTagPass::register($container, $references));

        $classes = [];
        foreach ($container->getDefinitions() as $definition) {
            $class = $definition->getClass();
            if (!\is_string($class) || $definition->isSynthetic() || $definition->isAbstract()) {
                continue;
            }
            try {
                $class = (string) $container->getParameterBag()->resolveValue($class);
            } catch (\Throwable) {
                continue;
            }
            if (self::plugins($class) && is_subclass_of($class, \Shopware\Core\Framework\Struct\Struct::class)) {
                continue;
            }
            $classes[ltrim($class, '\\')] = true;
        }
        @mkdir($cache, 0775, true);
        file_put_contents($cache . '/services.php', '<?php return ' . var_export(array_keys($classes), true) . ';');
        $container->setParameter('zx_bus.services_file', $cache . '/services.php');
    }

    /**
     * The methods of a decorated service that go to the host: those the plugin's decorator declares, and,
     * where it extends the class it decorates, every public method of that class too, since an inherited
     * method runs with the plugin's object as $this and reaches its overrides (DeliveryBuilder::build
     * calling buildByUsingShippingMethod).
     *
     * @param array<string, mixed> $hook
     *
     * @return list<string>
     */
    private static function decoratedMethods(array $hook, string $type): array
    {
        $methods = array_values((array) ($hook['methods'] ?? []));
        if (!empty($hook['inherits']) && class_exists($type)) {
            foreach ((new \ReflectionClass($type))->getMethods(\ReflectionMethod::IS_PUBLIC) as $method) {
                if (!$method->isStatic() && !$method->isFinal() && !$method->isConstructor() && !str_starts_with($method->getName(), '__')) {
                    $methods[] = $method->getName();
                }
            }
        }

        return array_values(array_unique($methods));
    }

    /**
     * Cart processors of one app that Shopware runs one right after the other, with no processor of
     * the shop or of another app between them, are asked for in one bus call: the host runs them in
     * the same order and, between them, calculates the cart's amount as Shopware's Processor does.
     * The order is the one Shopware's tagged iterator will have: Symfony's own sorting, ties included.
     * Not where the shop's amount calculation is decorated: the host could not do it the same way.
     */
    public static function bundle(ContainerBuilder $container): void
    {
        $calculator = \Shopware\Core\Checkout\Cart\Price\AmountCalculator::class;
        foreach ($container->getDefinitions() as $definition) {
            if (($definition->getDecoratedService()[0] ?? null) === $calculator) {
                $container->log(new self(), 'ZX bus: the amount calculation is decorated; cart hooks are not bundled');

                return;
            }
        }
        $runs = [];
        $run = [];
        foreach ((new self())->findAndSortTaggedServices('shopware.cart.processor', $container) as $reference) {
            $id = (string) $reference;
            $definition = $container->hasDefinition($id) ? $container->getDefinition($id) : null;
            $registration = $definition !== null && $definition->getClass() === CartHook::class ? (array) $definition->getArgument(0) : null;
            if ($registration !== null && $run !== [] && $run[0][1]['app'] === $registration['app'] && $run[0][1]['url'] === $registration['url']) {
                $run[] = [$id, $registration];
                continue;
            }
            $runs[] = $run;
            $run = $registration !== null ? [[$id, $registration]] : [];
        }
        $runs[] = $run;
        foreach ($runs as $run) {
            if (\count($run) < 2) {
                continue;
            }
            $members = array_column($run, 1);
            $hooks = array_map(static fn (array $r): array => $r['hook'], $members);
            $bundle = ['app' => $members[0]['app'], 'url' => $members[0]['url'], 'hook' => [
                'hook' => 'cart.bundle',
                'service' => implode(' + ', array_map(static fn (array $h): string => (string) ($h['service'] ?? '?'), $hooks)),
                'hooks' => $hooks,
                // each member keeps its own failure mode: the bundle only says how it went (CartBundleHook)
                'failure' => 'open',
                'money' => \in_array(true, array_map(static fn (array $h): bool => !empty($h['money']), $hooks), true),
                'data' => \in_array(true, array_map(static fn (array $h): bool => !empty($h['data']), $hooks), true),
                'allow' => array_values(array_unique(array_merge(...array_map(static fn (array $h): array => array_values((array) ($h['allow'] ?? [])), $hooks)))),
                'types' => array_values(array_unique(array_merge(...array_map(static fn (array $h): array => array_values((array) ($h['types'] ?? [])), $hooks)))),
                'budgetMs' => array_sum(array_map(static fn (array $h): int => (int) ($h['budgetMs'] ?? 250), $hooks)),
                'priority' => $hooks[0]['priority'] ?? 0,
            ]];
            // the first member's definition, in its place: equal priorities keep their order
            $container->getDefinition($run[0][0])->setClass(CartBundleHook::class)->setArguments([
                $bundle, $members, new Reference('Zx\Bus\Bus'), new Reference('Zx\Bus\Cart\CartInvariants'), new Reference($calculator),
            ]);
            foreach (\array_slice($run, 1) as [$id]) {
                $container->removeDefinition($id);
            }
        }
    }
}
