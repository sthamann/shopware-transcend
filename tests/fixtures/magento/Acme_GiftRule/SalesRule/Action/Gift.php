<?php
namespace Acme\GiftRule\SalesRule\Action;

use Magento\Catalog\Api\ProductRepositoryInterface;
use Magento\SalesRule\Model\Rule\Action\Discount;

/** Adds the rule's gift_sku once per address, discount_amount times (as C4B's add_gift does). */
class Gift implements Discount\DiscountInterface
{
    public const OPTION = 'acme_gift';

    public function __construct(private Discount\DataFactory $dataFactory, private ProductRepositoryInterface $products)
    {
    }

    public function calculate($rule, $item, $qty)
    {
        $address = $item->getAddress();
        $applied = (array) $address->getData('acme_gift_rules');
        if (!isset($applied[$rule->getId()])) {
            $product = $this->products->get((string) $rule->getData('gift_sku'));
            $product->addCustomOption(self::OPTION, '1');
            $item->getQuote()->addProduct($product, (float) $rule->getDiscountAmount());
            $applied[$rule->getId()] = true;
            $address->setData('acme_gift_rules', $applied);
        }

        return $this->dataFactory->create(['amount' => 0, 'baseAmount' => 0]);
    }

    public function fixQuantity($qty, $rule)
    {
        return $qty;
    }
}
