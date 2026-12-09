<?php declare(strict_types=1);

namespace Zx\Showcase\Service;

use Shopware\Core\Checkout\Cart\Price\Struct\CalculatedPrice;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTax;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTaxCollection;
use Shopware\Core\Content\Product\SalesChannel\Price\AbstractProductPriceCalculator;
use Shopware\Core\Content\Product\SalesChannel\SalesChannelProductEntity;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Core\System\SystemConfig\SystemConfigService;

/** Prices from a threshold on end in .99: the shop calculates them, the plugin rounds them down. */
class CharmPriceCalculator extends AbstractProductPriceCalculator
{
    public function __construct(private readonly AbstractProductPriceCalculator $inner, private readonly SystemConfigService $config)
    {
    }

    public function getDecorated(): AbstractProductPriceCalculator
    {
        return $this->inner;
    }

    public function calculate(iterable $products, SalesChannelContext $context): void
    {
        $this->inner->calculate($products, $context);
        $from = $this->config->getFloat('ZxShowcase.config.charmFrom', $context->getSalesChannelId());
        foreach ($products as $product) {
            if (!$product instanceof SalesChannelProductEntity) {
                continue;
            }
            $price = $product->getCalculatedPrice();
            if ($price->getUnitPrice() < $from || abs(fmod($price->getUnitPrice(), 1.0) - 0.99) < 0.001) {
                continue;
            }
            $product->setCalculatedPrice(self::charm($price));
        }
    }

    private static function charm(CalculatedPrice $price): CalculatedPrice
    {
        $unit = floor($price->getUnitPrice()) - 0.01;
        $factor = $unit / $price->getUnitPrice();
        $taxes = new CalculatedTaxCollection();
        foreach ($price->getCalculatedTaxes() as $tax) {
            $taxes->add(new CalculatedTax(round($tax->getTax() * $factor, 2), $tax->getTaxRate(), round($tax->getPrice() * $factor, 2)));
        }

        return new CalculatedPrice($unit, round($unit * $price->getQuantity(), 2), $taxes, $price->getTaxRules(), $price->getQuantity());
    }
}
