<?php
namespace Acme\MinimumOrder\Observer;

use Acme\MinimumOrder\Helper\Config;
use Magento\Framework\Event\Observer;
use Magento\Framework\Event\ObserverInterface;
use Magento\Framework\Exception\LocalizedException;

/** sales_model_service_quote_submit_before: in mode "block" an order below the minimum is not placed. */
class BlockBelowMinimum implements ObserverInterface
{
    public function __construct(private Config $config)
    {
    }

    public function execute(Observer $observer)
    {
        $quote = $observer->getEvent()->getQuote();
        if ($this->config->mode() === 'block' && $this->config->isBelow($quote)) {
            throw new LocalizedException(__($this->config->message() ?: 'The minimum order amount is %1.', $this->config->minimum()));
        }
    }
}
