<?php
namespace Acme\MinimumOrder\Observer;

use Magento\Framework\App\Config\ScopeConfigInterface;
use Magento\Framework\Event\Observer;
use Magento\Framework\Event\ObserverInterface;

class ApplySurcharge implements ObserverInterface
{
    public function __construct(private ScopeConfigInterface $config) {}

    public function execute(Observer $observer): void
    {
        if (!$this->config->isSetFlag('acme_minimum_order/general/enabled')) {
            return;
        }
        $quote = $observer->getEvent()->getQuote();
        $minimum = (float) $this->config->getValue('acme_minimum_order/general/amount');
        if ($quote->getGrandTotal() < $minimum) {
            $quote->setData('acme_surcharge', $minimum - $quote->getGrandTotal());
        }
    }
}
