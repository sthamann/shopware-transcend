<?php
namespace Acme\MinimumOrder\Helper;

use Magento\Framework\App\Helper\AbstractHelper;
use Magento\Quote\Model\Quote;
use Magento\Store\Model\ScopeInterface;

/** The module's settings (Stores > Configuration > Sales > Minimum Order). */
class Config extends AbstractHelper
{
    public const PATH = 'acme_minimum_order/general/';

    public function isEnabled(): bool
    {
        return $this->scopeConfig->isSetFlag(self::PATH . 'enabled', ScopeInterface::SCOPE_STORE);
    }

    public function minimum(): float
    {
        return (float) $this->scopeConfig->getValue(self::PATH . 'amount', ScopeInterface::SCOPE_STORE);
    }

    public function mode(): string
    {
        return (string) $this->scopeConfig->getValue(self::PATH . 'mode', ScopeInterface::SCOPE_STORE);
    }

    public function fee(): float
    {
        return (float) $this->scopeConfig->getValue(self::PATH . 'fee', ScopeInterface::SCOPE_STORE);
    }

    public function message(): string
    {
        return (string) $this->scopeConfig->getValue(self::PATH . 'message', ScopeInterface::SCOPE_STORE);
    }

    /** @return list<string> payment methods not offered below the minimum */
    public function blockedPayments(): array
    {
        return array_filter(explode(',', (string) $this->scopeConfig->getValue(self::PATH . 'blocked_payments', ScopeInterface::SCOPE_STORE)));
    }

    public function isBelow(Quote $quote): bool
    {
        return $this->isEnabled() && $quote->getAllVisibleItems() && (float) $quote->getBaseSubtotal() < $this->minimum();
    }
}
