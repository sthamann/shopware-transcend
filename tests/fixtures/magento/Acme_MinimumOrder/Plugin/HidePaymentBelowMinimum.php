<?php
namespace Acme\MinimumOrder\Plugin;

use Acme\MinimumOrder\Helper\Config;
use Magento\Payment\Model\MethodList;
use Magento\Quote\Api\Data\CartInterface;

/** di.xml: below the minimum, the payment methods of the setting "blocked_payments" are not offered. */
class HidePaymentBelowMinimum
{
    public function __construct(private Config $config)
    {
    }

    public function afterGetAvailableMethods(MethodList $subject, $result, ?CartInterface $quote = null)
    {
        if ($quote === null || !$this->config->isBelow($quote)) {
            return $result;
        }
        $blocked = $this->config->blockedPayments();

        return array_values(array_filter($result, static fn ($method) => !in_array($method->getCode(), $blocked, true)));
    }
}
