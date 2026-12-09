<?php declare(strict_types=1);

namespace Zx\Bus\DependencyInjection;

use Symfony\Component\DependencyInjection\Compiler\CompilerPassInterface;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\Definition;
use Symfony\Component\DependencyInjection\Reference;
use Zx\Bus\Cart\BusCartProcessor;
use Zx\Bus\Registry;

/** One cart processor per registered cart.process hook, at the priority the plugin's processor had. */
final class BusPass implements CompilerPassInterface
{
    public function process(ContainerBuilder $container): void
    {
        $file = Registry::file((string) $container->getParameter('kernel.project_dir'));
        if (is_file($file)) {
            $container->addResource(new \Symfony\Component\Config\Resource\FileResource($file));
        }
        foreach (Registry::read($file) as $i => $registration) {
            if (($registration['hook']['hook'] ?? null) !== 'cart.process') {
                continue;
            }
            $definition = new Definition(BusCartProcessor::class, [
                $registration,
                new Reference('Zx\Bus\Client'),
                new Reference('Zx\Bus\Cart\PatchGuard'),
                new Reference('Shopware\Core\System\SystemConfig\SystemConfigService'),
                new Reference('Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry'),
            ]);
            $definition->addTag('shopware.cart.processor', ['priority' => (int) ($registration['hook']['priority'] ?? 0)]);
            $container->setDefinition('zx_bus.cart.' . $i, $definition);
        }
    }
}
