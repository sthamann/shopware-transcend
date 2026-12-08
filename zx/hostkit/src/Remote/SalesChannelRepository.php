<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Search\AggregationResult\AggregationResultCollection;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\CriteriaArrayConverter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\EntitySearchResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\IdSearchResult;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Parser\AggregationParser;
use Shopware\Core\System\SalesChannel\Entity\SalesChannelRepository as ShopwareSalesChannelRepository;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Host\Host;
use Zx\Host\Revive;

/**
 * What a customer of the sales channel may see: the Store API, with the customer's own context.
 * Prices come back calculated for that customer, as they do in the shop.
 */
class SalesChannelRepository extends ShopwareSalesChannelRepository
{
    public function __construct(private readonly string $entityName)
    {
    }

    public function getDefinition(): EntityDefinition
    {
        return Registry::instance()->salesChannel($this->entityName);
    }

    /** @return array<string, mixed> */
    private function call(Criteria $criteria, SalesChannelContext $context, array $extra = []): array
    {
        $body = (new CriteriaArrayConverter(new AggregationParser()))->convert($criteria);
        if ($criteria->getIds()) {
            $body['ids'] = array_values($criteria->getIds());
        }

        return (array) Host::shop()->store('POST', '/' . str_replace('_', '-', $this->entityName), $extra + $body, $context->getLanguageId());
    }

    public function search(Criteria $criteria, SalesChannelContext $salesChannelContext): EntitySearchResult
    {
        $definition = $this->getDefinition();
        $reply = $this->call($criteria, $salesChannelContext);
        $class = $definition->getCollectionClass();
        $entities = new $class();
        foreach ($reply['elements'] ?? [] as $row) {
            $entities->add(Revive::object($definition->getEntityClass(), $row, $definition));
        }

        return new EntitySearchResult($this->entityName, (int) ($reply['total'] ?? $entities->count()), $entities,
            Repository::aggregations($criteria, $reply['aggregations'] ?? []), $criteria, $salesChannelContext->getContext());
    }

    public function aggregate(Criteria $criteria, SalesChannelContext $salesChannelContext): AggregationResultCollection
    {
        return Repository::aggregations($criteria, $this->call($criteria, $salesChannelContext, ['limit' => 1])['aggregations'] ?? []);
    }

    public function searchIds(Criteria $criteria, SalesChannelContext $salesChannelContext): IdSearchResult
    {
        $reply = $this->call($criteria, $salesChannelContext, ['includes' => [$this->entityName => ['id']]]);
        $rows = [];
        foreach ($reply['elements'] ?? [] as $row) {
            $rows[$row['id']] = ['primaryKey' => $row['id'], 'data' => ['id' => $row['id']]];
        }

        return new IdSearchResult((int) ($reply['total'] ?? \count($rows)), $rows, $criteria, $salesChannelContext->getContext());
    }
}
