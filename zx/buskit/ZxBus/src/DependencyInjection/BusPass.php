<?php declare(strict_types=1);

namespace Zx\Bus\DependencyInjection;

use Symfony\Component\Config\Resource\DirectoryResource;
use Symfony\Component\Config\Resource\FileResource;
use Symfony\Component\DependencyInjection\Compiler\CompilerPassInterface;
use Symfony\Component\DependencyInjection\Compiler\ServiceLocatorTagPass;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\Definition;
use Symfony\Component\DependencyInjection\Reference;
use Zx\Bus\Hooks\CartCollectHook;
use Zx\Bus\Hooks\CartHook;
use Zx\Bus\Hooks\DecoratorHook;
use Zx\Bus\Hooks\EventHook;
use Zx\Bus\Hooks\ProxyWriter;
use Zx\Bus\Registry;

/**
 * Puts every registered hook where the plugin's code was:
 *
 *   cart.process      a cart processor at the plugin processor's priority
 *   event.sync        a listener on the event, at the listener's priority
 *   service.decorate  a decorator of the service, of the type the plugin's decorator has
 *
 * Also writes the list of classes this container builds as services: they are not data, and the
 * wire does not carry them (Wire\Opaque).
 */
final class BusPass implements CompilerPassInterface
{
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
        foreach (Registry::all($project) as $i => $registration) {
            $hook = $registration['hook'];
            switch ($hook['hook'] ?? null) {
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
                    [$class, $proxy] = ProxyWriter::write($type, array_values((array) ($hook['methods'] ?? [])), $cache);
                    $container->setDefinition('zx_bus.hook.' . $i . '.call', new Definition(DecoratorHook::class, [$registration, new Reference('Zx\Bus\Bus')]));
                    $definition = new Definition($class, [new Reference('zx_bus.hook.' . $i . '.call'), new Reference('zx_bus.hook.' . $i . '.inner')]);
                    $definition->setFile($proxy);
                    $definition->setDecoratedService($decorated, 'zx_bus.hook.' . $i . '.inner', (int) ($hook['priority'] ?? 0));
                    $container->setDefinition('zx_bus.hook.' . $i, $definition);
                    break;
            }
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
            if (class_exists($class, false) && is_subclass_of($class, \Shopware\Core\Framework\Struct\Struct::class)) {
                continue;
            }
            $classes[ltrim($class, '\\')] = true;
        }
        @mkdir($cache, 0775, true);
        file_put_contents($cache . '/services.php', '<?php return ' . var_export(array_keys($classes), true) . ';');
        $container->setParameter('zx_bus.services_file', $cache . '/services.php');
    }
}
