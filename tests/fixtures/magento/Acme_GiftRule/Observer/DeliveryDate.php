<?php
namespace Acme\GiftRule\Observer;

use Magento\Framework\Event\Observer;
use Magento\Framework\Event\ObserverInterface;
use Magento\Framework\Exception\LocalizedException;

/** The delivery date the customer chose goes to the order; one in the past is refused. */
class DeliveryDate implements ObserverInterface
{
    public function execute(Observer $observer)
    {
        $quote = $observer->getEvent()->getQuote();
        $date = (string) $quote->getData('acme_delivery_date');
        if ($date !== '' && strtotime($date) < strtotime('today')) {
            throw new LocalizedException(__('The delivery date %1 is in the past.', $date));
        }
        $observer->getEvent()->getOrder()->setData('acme_delivery_date', $date);
    }
}
