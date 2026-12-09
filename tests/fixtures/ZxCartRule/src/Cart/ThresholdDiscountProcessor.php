<?php declare(strict_types=1);

namespace Zx\CartRule\Cart;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartDataCollectorInterface;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\PercentagePriceCalculator;
use Shopware\Core\Checkout\Cart\Price\Struct\PercentagePriceDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Core\System\SystemConfig\SystemConfigService;

/**
 * From a goods total of `threshold` on, every goods line item that is not a topseller gets `percent` off.
 * The collector asks the product repository which products are topsellers; the processor adds one discount.
 */
class ThresholdDiscountProcessor implements CartDataCollectorInterface, CartProcessorInterface
{
    public const DISCOUNT_ID = 'zx-threshold-discount';

    private const TOPSELLERS = 'zx-threshold-topsellers';

    public function __construct(
        private readonly SystemConfigService $config,
        private readonly EntityRepository $productRepository,
        private readonly PercentagePriceCalculator $percentageCalculator
    ) {
    }

    public function collect(CartDataCollection $data, Cart $original, SalesChannelContext $context, CartBehavior $behavior): void
    {
        if (!$this->config->getBool('ZxCartRule.config.excludeTopseller', $context->getSalesChannelId())) {
            $data->set(self::TOPSELLERS, []);

            return;
        }
        $ids = $original->getLineItems()->filterType(LineItem::PRODUCT_LINE_ITEM_TYPE)->getReferenceIds();
        if ($ids === []) {
            $data->set(self::TOPSELLERS, []);

            return;
        }
        $criteria = new Criteria(array_values($ids));
        $criteria->addFilter(new EqualsFilter('markAsTopseller', true));
        $data->set(self::TOPSELLERS, $this->productRepository->searchIds($criteria, $context->getContext())->getIds());
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        // the discount of the last calculation is in the cart Shopware keeps; it is decided anew each time
        $original->getLineItems()->remove(self::DISCOUNT_ID);

        $threshold = $this->config->getFloat('ZxCartRule.config.threshold', $context->getSalesChannelId()) ?: 100.0;
        $percent = $this->config->getFloat('ZxCartRule.config.percent', $context->getSalesChannelId()) ?: 5.0;
        $topsellers = (array) $data->get(self::TOPSELLERS);

        $goods = $toCalculate->getLineItems()->filterGoods();
        if ($goods->getPrices()->sum()->getTotalPrice() < $threshold) {
            return;
        }
        $eligible = $goods->filter(static fn (LineItem $item): bool => !\in_array($item->getReferencedId(), $topsellers, true));
        if ($eligible->count() === 0) {
            return;
        }

        $discount = new LineItem(self::DISCOUNT_ID, LineItem::DISCOUNT_LINE_ITEM, null, 1);
        $discount->setLabel(sprintf('%s %% ab %s', rtrim(rtrim(number_format($percent, 2, '.', ''), '0'), '.'), $threshold));
        $discount->setGood(false);
        $discount->setStackable(false);
        $discount->setRemovable(false);
        $discount->setPayloadValue('eligible', array_values($eligible->getReferenceIds()));
        $discount->setPriceDefinition(new PercentagePriceDefinition(-$percent));
        $discount->setPrice($this->percentageCalculator->calculate(-$percent, $eligible->getPrices(), $context));

        $toCalculate->add($discount);
    }
}
