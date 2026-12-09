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
    public function build(ContainerBuilder $container): void
    {
        parent::build($container);
        $container->addCompilerPass(new BusPass());
    }
}
