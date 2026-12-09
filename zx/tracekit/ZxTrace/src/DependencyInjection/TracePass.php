<?php declare(strict_types=1);

namespace Zx\Trace\DependencyInjection;

use Symfony\Component\DependencyInjection\Compiler\CompilerPassInterface;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\Definition;
use Symfony\Component\DependencyInjection\Reference;
use Zx\Trace\Recorder;
use Zx\Trace\TracingCartProcessor;

/**
 * Puts a recording stand-in in the place of every cart processor and collector of a traced plugin. The
 * stand-in takes the service's id and tags, so Shopware calls it where it called the original; the
 * original moves to `<id>.zx_traced`.
 */
final class TracePass implements CompilerPassInterface
{
    public function process(ContainerBuilder $container): void
    {
        $ids = array_keys($container->findTaggedServiceIds('shopware.cart.processor') + $container->findTaggedServiceIds('shopware.cart.collector'));
        foreach (array_unique($ids) as $id) {
            $definition = $container->getDefinition($id);
            $class = $definition->getClass() ?? $id;
            if (!Recorder::traced($class)) {
                continue;
            }
            $inner = clone $definition;
            $inner->setClass($class);
            $inner->setTags([]);
            $inner->setPublic(false);
            $container->setDefinition($id . '.zx_traced', $inner);
            $proxy = new Definition(TracingCartProcessor::class, [new Reference($id . '.zx_traced'), $class]);
            $proxy->setTags($definition->getTags());
            $proxy->setPublic($definition->isPublic());
            $container->setDefinition($id, $proxy);
        }
    }
}
