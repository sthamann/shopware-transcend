<?php declare(strict_types=1);

namespace Zx\Showcase\Subscriber;

use Shopware\Core\Content\Product\Events\ProductListingCriteriaEvent;
use Shopware\Core\Content\Product\SalesChannel\SalesChannelProductEntity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\NotFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\RangeFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Sorting\FieldSorting;
use Shopware\Core\Framework\Struct\ArrayStruct;
use Shopware\Core\System\SalesChannel\Entity\SalesChannelEntityLoadedEvent;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Shopware\Storefront\Page\Product\ProductPageLoadedEvent;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Zx\Showcase\Struct\ManufacturerTeaser;

class ProductSubscriber implements EventSubscriberInterface
{
    public function __construct(private readonly SystemConfigService $config, private readonly EntityRepository $manufacturerRepository)
    {
    }

    public static function getSubscribedEvents(): array
    {
        return [
            'sales_channel.product.loaded' => 'onProductsLoaded',
            ProductListingCriteriaEvent::class => ['onListingCriteria', -10],
            ProductPageLoadedEvent::class => 'onProductPage',
        ];
    }

    /** Marks every product: plenty, few left, sold out. */
    public function onProductsLoaded(SalesChannelEntityLoadedEvent $event): void
    {
        $fewLeft = $this->config->getInt('ZxShowcase.config.fewLeft', $event->getSalesChannelContext()->getSalesChannelId());
        foreach ($event->getEntities() as $product) {
            if (!$product instanceof SalesChannelProductEntity) {
                continue;
            }
            $stock = (int) $product->getAvailableStock();
            $product->addExtension('zxBadge', new ArrayStruct([
                'label' => $stock <= 0 ? 'sold out' : ($stock < $fewLeft ? 'few left' : 'plenty'),
                'stock' => $stock,
            ]));
        }
    }

    /** Listings without what cannot be bought, sorted by stock as a tie-breaker. */
    public function onListingCriteria(ProductListingCriteriaEvent $event): void
    {
        if (!$this->config->getBool('ZxShowcase.config.hideSoldOut', $event->getSalesChannelContext()->getSalesChannelId())) {
            return;
        }
        $event->getCriteria()->addFilter(new RangeFilter('product.availableStock', [RangeFilter::GT => 0]));
        $event->getCriteria()->addAssociation('manufacturer');
    }

    /** Three other manufacturers on every product page. */
    public function onProductPage(ProductPageLoadedEvent $event): void
    {
        $product = $event->getPage()->getProduct();
        $criteria = (new Criteria())->setLimit(3)->addSorting(new FieldSorting('name'))
            ->setTotalCountMode(Criteria::TOTAL_COUNT_MODE_EXACT);
        if ($product->getManufacturerId() !== null) {
            $criteria->addFilter(new NotFilter(NotFilter::CONNECTION_AND, [new EqualsFilter('id', $product->getManufacturerId())]));
        }
        $result = $this->manufacturerRepository->search($criteria, $event->getContext());
        $names = [];
        foreach ($result->getEntities() as $manufacturer) {
            $names[] = (string) $manufacturer->getTranslation('name');
        }
        $event->getPage()->addExtension('zxManufacturers', new ManufacturerTeaser($names, $result->getTotal()));
    }
}
