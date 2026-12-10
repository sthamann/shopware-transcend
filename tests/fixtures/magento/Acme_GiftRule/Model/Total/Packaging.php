<?php
namespace Acme\GiftRule\Model\Total;

use Magento\Quote\Api\Data\ShippingAssignmentInterface;
use Magento\Quote\Model\Quote;
use Magento\Quote\Model\Quote\Address\Total;
use Magento\Tax\Api\Data\TaxClassKeyInterface;
use Magento\Tax\Model\Sales\Total\Quote\CommonTaxCollector;

/** A gift wrap of 2.00 (net) for every gift in the cart, taxed by Magento's tax calculation (tax class 2). */
class Packaging extends CommonTaxCollector
{
    public function collect(Quote $quote, ShippingAssignmentInterface $shippingAssignment, Total $total)
    {
        parent::collect($quote, $shippingAssignment, $total);
        $gifts = 0;
        foreach ($quote->getAllVisibleItems() as $item) {
            $gifts += $item->getOptionByCode('acme_gift') !== null ? 1 : 0;
        }
        if ($gifts === 0) {
            return $this;
        }
        $line = $this->quoteDetailsItemDataObjectFactory->create()
            ->setType('acme_packaging')->setCode('acme_packaging')->setQuantity($gifts)->setUnitPrice(2.0)
            ->setTaxClassKey($this->taxClassKeyDataObjectFactory->create()->setType(TaxClassKeyInterface::TYPE_ID)->setValue('2'))
            ->setIsTaxIncluded(false);
        $details = $this->taxCalculationService->calculateTax($this->prepareQuoteDetails($shippingAssignment, [$line]), $quote->getStoreId());
        $row = $details->getItems()['acme_packaging'];
        $total->setTotalAmount('acme_packaging', $row->getRowTotal());
        $total->setBaseTotalAmount('acme_packaging', $row->getRowTotal());
        $total->addTotalAmount('tax', $row->getRowTax());
        $total->addBaseTotalAmount('tax', $row->getRowTax());

        return $this;
    }

    public function fetch(Quote $quote, Total $total)
    {
        return [['code' => 'acme_packaging', 'title' => __('Gift wrap'), 'value' => $total->getTotalAmount('acme_packaging')]];
    }
}
