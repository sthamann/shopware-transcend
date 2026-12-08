<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenContainerEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Write\EntityWriterInterface;
use Shopware\Core\Framework\DataAbstractionLayer\Write\WriteContext;
use Shopware\Core\Framework\DataAbstractionLayer\Write\WriteResult;

/**
 * Shopware's writer, for code that goes below the repositories. The rows take the same way as a
 * repository's: the sync API of the shop. What a write below the repository skips in the shop (events,
 * validation of the repository layer) it does not skip here.
 */
final class Writer implements EntityWriterInterface
{
    public function sync(array $operations, WriteContext $context): WriteResult
    {
        $written = $deleted = [];
        foreach ($operations as $operation) {
            $repository = Registry::instance()->getRepository($operation->getEntity());
            if ($operation->getAction() === 'delete') {
                $deleted = array_merge_recursive($deleted, self::results($repository->delete($operation->getPayload(), $context->getContext())));
            } else {
                $written = array_merge_recursive($written, self::results($repository->upsert($operation->getPayload(), $context->getContext())));
            }
        }

        return new WriteResult($deleted, [], $written);
    }

    public function upsert(EntityDefinition $definition, array $rawData, WriteContext $writeContext): array
    {
        return self::results(Registry::instance()->getRepository($definition->getEntityName())->upsert($rawData, $writeContext->getContext()));
    }

    public function insert(EntityDefinition $definition, array $rawData, WriteContext $writeContext): array
    {
        return self::results(Registry::instance()->getRepository($definition->getEntityName())->create($rawData, $writeContext->getContext()));
    }

    public function update(EntityDefinition $definition, array $rawData, WriteContext $writeContext): array
    {
        return self::results(Registry::instance()->getRepository($definition->getEntityName())->update($rawData, $writeContext->getContext()));
    }

    public function delete(EntityDefinition $definition, array $rawData, WriteContext $writeContext): WriteResult
    {
        return new WriteResult(self::results(Registry::instance()->getRepository($definition->getEntityName())->delete($rawData, $writeContext->getContext())));
    }

    /** @return array<string, list<\Shopware\Core\Framework\DataAbstractionLayer\EntityWriteResult>> */
    private static function results(EntityWrittenContainerEvent $event): array
    {
        $out = [];
        foreach ($event->getEvents() ?? [] as $written) {
            if (method_exists($written, 'getWriteResults')) {
                $out[$written->getEntityName()] = array_values($written->getWriteResults());
            }
        }

        return $out;
    }
}
