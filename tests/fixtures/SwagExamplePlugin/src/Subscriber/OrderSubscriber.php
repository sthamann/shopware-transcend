<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\Subscriber;

use Shopware\Core\Checkout\Cart\Order\CheckoutOrderPlacedEvent;
use Shopware\Core\Content\Product\ProductEvents;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityLoadedEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Event\EntityWrittenEvent;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Storefront\Page\Product\ProductPageLoadedEvent;
use Swag\ExamplePlugin\Service\ErpClient;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;

class OrderSubscriber implements EventSubscriberInterface
{
    public const BUNDLE_SYNCED = 'swag_bundle.synced';

    public function __construct(
        private readonly EntityRepository $bundleRepository,
        private readonly EntityRepository $productRepository,
        private readonly ErpClient $erpClient
    ) {
    }

    public static function getSubscribedEvents(): array
    {
        // 'ignored.event' => 'inComment' must not be picked up
        return [
            CheckoutOrderPlacedEvent::class => ['onOrderPlaced', 100],
            ProductEvents::PRODUCT_WRITTEN_EVENT => 'onProductWritten',
            ProductEvents::PRODUCT_LOADED_EVENT => [['onProductLoaded', 10], ['enrich']],
            ProductPageLoadedEvent::class => 'onProductPage',
            self::BUNDLE_SYNCED => 'onSynced',
            'customer.deleted' => 'onCustomerDeleted',
        ];
    }

    public function onOrderPlaced(CheckoutOrderPlacedEvent $event): void
    {
        $bundles = $this->bundleRepository->search(new Criteria(), $event->getContext());
        $this->erpClient->push($event->getOrder(), $bundles);
    }

    public function onProductWritten(EntityWrittenEvent $event): void
    {
        $this->productRepository->update([['id' => $event->getIds()[0], 'customFields' => ['swag_synced' => false]]], $event->getContext());
    }

    public function onProductLoaded(EntityLoadedEvent $event): void
    {
    }

    public function enrich(EntityLoadedEvent $event): void
    {
    }

    public function onProductPage(ProductPageLoadedEvent $event): void
    {
        $event->getPage()->addExtension('swagBundles', $this->bundleRepository->search(new Criteria(), $event->getContext()));
    }

    public function onSynced(): void
    {
    }

    public function onCustomerDeleted(): void
    {
    }
}
