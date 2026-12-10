<?php
namespace Acme\GiftRule\Observer;

use Acme\GiftRule\SalesRule\Action\Gift;
use Magento\Framework\Event\Observer;
use Magento\Framework\Event\ObserverInterface;

/** Gifts are decided anew at every calculation. */
class ResetGifts implements ObserverInterface
{
    public function execute(Observer $observer)
    {
        $quote = $observer->getEvent()->getData('quote');
        foreach ($quote->getItemsCollection()->getItems() as $item) {
            if ($item->getOptionByCode(Gift::OPTION) !== null) {
                $item->isDeleted(true);
            }
        }
        $quote->getShippingAddress()->unsetData('acme_gift_rules');
    }
}
