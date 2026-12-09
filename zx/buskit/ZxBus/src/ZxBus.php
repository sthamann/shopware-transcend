<?php declare(strict_types=1);

namespace Zx\Bus;

use Shopware\Core\Framework\Plugin;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Zx\Bus\DependencyInjection\BusPass;

/**
 * The ZX bus, as a plugin: what a cloud shop would need in its core so that apps can take part in its
 * synchronous work, built here to be measured before it is proposed.
 *
 * Hooks come with the app (Resources/zx-bus.json, written by `zx host`; AppLifecycle rebuilds the
 * container when such an app is installed, updated or removed) or by file in var/zx-bus/hooks.json
 * (`bin/console zx:bus:register <Name>.bus.json`). Each registration names an installed app, the kind of hook (cart.process, event.sync,
 * service.decorate), the plugin's code behind it and its priority. BusPass puts a hook there; Bus
 * carries the objects to the app's host and the plugin's changes back (Wire), checks them (Guard,
 * CartInvariants) and applies them. A hook that cannot be asked goes on as if the plugin were not
 * installed; a fail-closed one (it writes money) also pauses ordering until it answers again
 * (DegradedValidator). Reading never breaks because a host is down.
 */
class ZxBus extends Plugin
{
    public function boot(): void
    {
        parent::boot();
        $container = $this->container;
        if ($container === null) {
            return;
        }
        // objects of the apps' classes in a stored cart (Of\LineItem, ...): defined when read back
        Wire\ForeignOf::register();
        // stand-ins of the apps' plugin classes, found by name (a rule in a stored payload, a tax provider)
        $file = $container->hasParameter('zx_bus.standins_file') ? (string) $container->getParameter('zx_bus.standins_file') : '';
        $map = is_file($file) ? (array) require $file : [];
        if ($map !== []) {
            spl_autoload_register(static function (string $class) use ($map): void {
                if (isset($map[$class]) && is_file($map[$class])) {
                    require_once $map[$class];
                }
            });
        }
        Hooks\BusRule::$hooks = static fn (string $name): ?Hooks\RuleHook => $container->has('zx_bus.rule.' . $name) ? $container->get('zx_bus.rule.' . $name) : null;
    }

    public function build(ContainerBuilder $container): void
    {
        parent::build($container);
        // before the passes that collect tagged services (Twig's extensions, among others) look for them
        $container->addCompilerPass(new BusPass(), \Symfony\Component\DependencyInjection\Compiler\PassConfig::TYPE_BEFORE_OPTIMIZATION, 100);
    }
}
