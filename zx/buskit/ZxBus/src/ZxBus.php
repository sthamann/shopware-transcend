<?php declare(strict_types=1);

namespace Zx\Bus;

use Shopware\Core\Framework\Plugin;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Zx\Bus\DependencyInjection\BusPass;

/**
 * The ZX bus, as a plugin: what a cloud shop would need in its core so that apps can take part in its
 * synchronous work, built here to be measured before it is proposed.
 *
 * Hooks are registered in var/zx-bus/hooks.json (`bin/console zx:bus:register <Name>.bus.json`, written by
 * `zx host`). Each registration names an installed app, the hook, the plugin service behind it and the
 * priority it had. For `cart.process` the bus puts a cart processor at exactly that priority. During a
 * calculation it sends the cart, the context and the configuration the handler reads to the app's host,
 * signed with the app's secret, and applies the answer only after checking it (PatchGuard). A hook that
 * cannot be asked behaves as registered: `closed` blocks the order, `open` leaves the cart as it is.
 */
class ZxBus extends Plugin
{
    public function build(ContainerBuilder $container): void
    {
        parent::build($container);
        $container->addCompilerPass(new BusPass());
    }
}
