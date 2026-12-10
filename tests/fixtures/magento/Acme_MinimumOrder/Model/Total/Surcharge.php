<?php
namespace Acme\MinimumOrder\Model\Total;

use Acme\MinimumOrder\Helper\Config;
use Magento\Framework\Pricing\PriceCurrencyInterface;
use Magento\Quote\Api\Data\ShippingAssignmentInterface;
use Magento\Quote\Model\Quote;
use Magento\Quote\Model\Quote\Address\Total;
use Magento\Quote\Model\Quote\Address\Total\AbstractTotal;

/** sales.xml: below the minimum (mode "surcharge") the order carries the configured surcharge. */
class Surcharge extends AbstractTotal
{
    public function __construct(private Config $config, private PriceCurrencyInterface $priceCurrency)
    {
        $this->setCode('acme_surcharge');
    }

    public function collect(Quote $quote, ShippingAssignmentInterface $shippingAssignment, Total $total)
    {
        parent::collect($quote, $shippingAssignment, $total);
        if (!count($shippingAssignment->getItems()) || $this->config->mode() !== 'surcharge' || !$this->config->isBelow($quote)) {
            return $this;
        }
        $fee = $this->priceCurrency->round($this->config->fee());
        $total->setTotalAmount($this->getCode(), $fee);
        $total->setBaseTotalAmount($this->getCode(), $fee);
        $quote->setAcmeSurcharge($fee);

        return $this;
    }

    public function fetch(Quote $quote, Total $total)
    {
        return [['code' => $this->getCode(), 'title' => __('Minimum order surcharge'), 'value' => $total->getTotalAmount($this->getCode())]];
    }
}
