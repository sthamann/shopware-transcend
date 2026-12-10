<?php
namespace Acme\MinimumOrder\Observer;

use Magento\Framework\Event\Observer;
use Magento\Framework\Event\ObserverInterface;

/** sales_order_place_after: an order that carried the surcharge says so in its history and its data. */
class NoteOrder implements ObserverInterface
{
    public function execute(Observer $observer)
    {
        $order = $observer->getEvent()->getOrder();
        $fee = 0.0;
        foreach ($order->getAllItems() as $item) {
            if ($item->getSku() === 'acme_surcharge') {
                $fee += (float) $item->getRowTotal();
            }
        }
        if ($fee > 0) {
            $order->setData('acme_surcharge', $fee);
            $order->addCommentToStatusHistory(__('Minimum order surcharge of %1 applied.', $fee));
        }
    }
}
