<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\Service;

use Shopware\Core\Content\Product\SalesChannel\Price\AbstractProductPriceCalculator;
use Shopware\Core\System\SalesChannel\SalesChannelContext;

class PriceDecorator extends AbstractProductPriceCalculator
{
    public function __construct(private readonly AbstractProductPriceCalculator $inner)
    {
    }

    public function getDecorated(): AbstractProductPriceCalculator
    {
        return $this->inner;
    }

    public function calculate(iterable $products, SalesChannelContext $context): void
    {
        $this->inner->calculate($products, $context);
    }
}
