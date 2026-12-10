<?php declare(strict_types=1);

/**
 * Magento's tax calculation, over the shop's taxes: a module's own totals collector that extends Magento's
 * CommonTaxCollector (custom fees, surcharges with tax) asks TaxCalculationInterface for the tax of its
 * lines, by tax class. The shop has already taxed the cart; the runtime answers with the shop's rates:
 * a tax class is the cart's goods rate (the rate of the goods, weighted by their amounts) unless the
 * module's configuration names a rate for it (mgConfig: "zx/tax/class/<id>": 7). Magento's own
 * collectors of tax (subtotal, shipping) are the shop's: they are not run again.
 */

namespace Magento\Tax\Api\Data {
    interface QuoteDetailsInterface
    {
    }

    interface QuoteDetailsItemInterface
    {
    }

    interface QuoteDetailsItemExtensionInterface
    {
    }

    interface TaxClassKeyInterface
    {
        public const TYPE_ID = 'id';
        public const TYPE_NAME = 'name';
    }

    interface TaxDetailsInterface
    {
    }

    interface TaxDetailsItemInterface
    {
    }

    interface AppliedTaxInterface
    {
    }

    interface AppliedTaxRateInterface
    {
    }
}

namespace Magento\Tax\Api {
    interface TaxCalculationInterface
    {
        public function calculateTax(\Magento\Tax\Api\Data\QuoteDetailsInterface $quoteDetails, $storeId = null, $round = true);

        public function getCalculatedRate($productTaxClassID, $customerId = null, $storeId = null);

        public function getDefaultCalculatedRate($productTaxClassID, $customerId = null, $storeId = null);
    }
}

namespace Magento\Tax\Model\Sales\Quote {
    class QuoteDetails extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\QuoteDetailsInterface
    {
    }

    class ItemDetails extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\QuoteDetailsItemInterface
    {
    }
}

namespace Magento\Tax\Model\TaxClass {
    class Key extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\TaxClassKeyInterface
    {
    }
}

namespace Magento\Tax\Model\TaxDetails {
    class TaxDetails extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\TaxDetailsInterface
    {
    }

    class ItemDetails extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\TaxDetailsItemInterface
    {
    }

    class AppliedTax extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\AppliedTaxInterface
    {
    }

    class AppliedTaxRate extends \Magento\Framework\DataObject implements \Magento\Tax\Api\Data\AppliedTaxRateInterface
    {
    }
}

namespace Magento\Tax\Model {
    class TaxCalculation implements \Magento\Tax\Api\TaxCalculationInterface
    {
        public function calculateTax(\Magento\Tax\Api\Data\QuoteDetailsInterface $quoteDetails, $storeId = null, $round = true)
        {
            $items = [];
            $subtotal = $taxAmount = $discountCompensation = 0.0;
            $applied = [];
            foreach ((array) $quoteDetails->getItems() as $item) {
                $key = $item->getTaxClassKey();
                $class = $key !== null ? (string) $key->getValue() : (string) $item->getTaxClassId();
                $rate = \Zx\Mg\Tax::rate($class);
                $qty = (float) ($item->getQuantity() ?? 1);
                $price = (float) $item->getUnitPrice();
                $discount = (float) $item->getDiscountAmount();
                $r = $rate / 100;
                if ($item->getIsTaxIncluded()) {
                    $priceInclTax = $price;
                    $price = $price / (1 + $r);
                } else {
                    $priceInclTax = $price * (1 + $r);
                }
                $rowTotal = $price * $qty;
                $rowTotalInclTax = $priceInclTax * $qty;
                $taxable = max(0.0, $rowTotal - ($item->getIsTaxIncluded() ? $discount / (1 + $r) : $discount));
                $rowTax = $taxable * $r;
                if ($round) {
                    [$price, $priceInclTax, $rowTotal, $rowTotalInclTax, $rowTax] = array_map(static fn ($v) => round($v, 2), [$price, $priceInclTax, $rowTotal, $rowTotalInclTax, $rowTax]);
                }
                $tax = new \Magento\Tax\Model\TaxDetails\AppliedTax(['tax_rate_key' => 'zx-' . $rate, 'percent' => $rate, 'amount' => $rowTax,
                    'rates' => [new \Magento\Tax\Model\TaxDetails\AppliedTaxRate(['code' => 'zx-' . $rate, 'title' => $rate . ' %', 'percent' => $rate])]]);
                $code = (string) ($item->getCode() ?? \count($items));
                $items[$code] = new \Magento\Tax\Model\TaxDetails\ItemDetails([
                    'code' => $code, 'type' => $item->getType(), 'tax_percent' => $rate, 'price' => $price, 'price_incl_tax' => $priceInclTax,
                    'row_total' => $rowTotal, 'row_total_incl_tax' => $rowTotalInclTax, 'row_tax' => $rowTax, 'taxable_amount' => $taxable,
                    'discount_amount' => $discount, 'discount_tax_compensation_amount' => 0.0, 'applied_taxes' => [$tax->getTaxRateKey() => $tax],
                    'associated_item_code' => $item->getAssociatedItemCode(),
                ]);
                $subtotal += $rowTotal;
                $taxAmount += $rowTax;
                $applied[$tax->getTaxRateKey()] = $tax;
            }

            return new \Magento\Tax\Model\TaxDetails\TaxDetails(['subtotal' => $subtotal, 'tax_amount' => $taxAmount,
                'discount_tax_compensation_amount' => $discountCompensation, 'applied_taxes' => $applied, 'items' => $items]);
        }

        public function getCalculatedRate($productTaxClassID, $customerId = null, $storeId = null)
        {
            return \Zx\Mg\Tax::rate((string) $productTaxClassID);
        }

        public function getDefaultCalculatedRate($productTaxClassID, $customerId = null, $storeId = null)
        {
            return \Zx\Mg\Tax::rate((string) $productTaxClassID);
        }
    }

}

namespace Magento\Tax\Helper {
    class Data
    {
        public function getCalculationAlgorithm($store = null) { return 'TOTAL_BASE_CALCULATION'; }
        public function priceIncludesTax($store = null) { return (new \Magento\Tax\Model\Config())->priceIncludesTax($store); }
        public function shippingPriceIncludesTax($store = null) { return (new \Magento\Tax\Model\Config())->shippingPriceIncludesTax($store); }
        public function applyTaxAfterDiscount($store = null) { return (new \Magento\Tax\Model\Config())->applyTaxAfterDiscount($store); }
        public function isCrossBorderTradeEnabled($store = null) { return false; }
        public function getDefaultCustomerTaxClass($store = null) { return 3; }
        public function getDefaultProductTaxClass($store = null) { return 2; }
    }
}

namespace Magento\Tax\Model\Sales\Total\Quote {
    /**
     * The parent of a module's tax collector. Magento's own work here (the tax of the items and the
     * shipping) is the shop's and is not repeated: collect() does nothing; prepareQuoteDetails() and the
     * factories give a subclass what it builds its own lines with.
     */
    class CommonTaxCollector extends \Magento\Quote\Model\Quote\Address\Total\AbstractTotal
    {
        public const ITEM_TYPE_SHIPPING = 'shipping';
        public const ITEM_CODE_SHIPPING = 'shipping';
        public const ITEM_TYPE_PRODUCT = 'product';
        public const KEY_ITEM = 'item';
        public const KEY_BASE_ITEM = 'base_item';
        public const ASSOCIATION_ITEM_CODE_FOR_QUOTE = 'quote';

        protected $_config;
        protected $taxCalculationService;
        protected $quoteDetailsDataObjectFactory;
        protected $quoteDetailsItemDataObjectFactory;
        protected $taxClassKeyDataObjectFactory;
        protected $customerAddressFactory;
        protected $customerAddressRegionFactory;
        protected $taxHelper;
        protected $quoteDetailsItemExtensionFactory;
        protected $customerAccountManagement;

        public function __construct(
            $taxConfig = null,
            $taxCalculationService = null,
            $quoteDetailsDataObjectFactory = null,
            $quoteDetailsItemDataObjectFactory = null,
            $taxClassKeyDataObjectFactory = null,
            $customerAddressFactory = null,
            $customerAddressRegionFactory = null,
            $taxHelper = null,
            $quoteDetailsItemExtensionInterfaceFactory = null,
            $customerAccountManagement = null,
        ) {
            $this->_config = $taxConfig ?? new \Magento\Tax\Model\Config();
            $this->taxCalculationService = $taxCalculationService ?? new \Magento\Tax\Model\TaxCalculation();
            $this->quoteDetailsDataObjectFactory = $quoteDetailsDataObjectFactory ?? new \Zx\Mg\TaxFactory(\Magento\Tax\Model\Sales\Quote\QuoteDetails::class);
            $this->quoteDetailsItemDataObjectFactory = $quoteDetailsItemDataObjectFactory ?? new \Zx\Mg\TaxFactory(\Magento\Tax\Model\Sales\Quote\ItemDetails::class);
            $this->taxClassKeyDataObjectFactory = $taxClassKeyDataObjectFactory ?? new \Zx\Mg\TaxFactory(\Magento\Tax\Model\TaxClass\Key::class);
            $this->customerAddressFactory = $customerAddressFactory;
            $this->customerAddressRegionFactory = $customerAddressRegionFactory;
            $this->taxHelper = $taxHelper ?? new \Magento\Tax\Helper\Data();
            $this->quoteDetailsItemExtensionFactory = $quoteDetailsItemExtensionInterfaceFactory;
            $this->customerAccountManagement = $customerAccountManagement;
        }

        public function collect(\Magento\Quote\Model\Quote $quote, \Magento\Quote\Api\Data\ShippingAssignmentInterface $shippingAssignment, \Magento\Quote\Model\Quote\Address\Total $total)
        {
            return $this;
        }

        /** The quote's details for TaxCalculationInterface: the given lines, the customer's tax class. */
        protected function prepareQuoteDetails(\Magento\Quote\Api\Data\ShippingAssignmentInterface $shippingAssignment, $itemDataObjects)
        {
            $address = $shippingAssignment->getShipping()->getAddress();
            $key = $this->taxClassKeyDataObjectFactory->create()->setType(\Magento\Tax\Api\Data\TaxClassKeyInterface::TYPE_ID)->setValue('3');

            return $this->quoteDetailsDataObjectFactory->create()->setItems(array_values((array) $itemDataObjects))
                ->setShippingAddress($address)->setBillingAddress($address)->setCustomerTaxClassKey($key)
                ->setCustomerId($address->getQuote()?->getCustomerId());
        }

        public function mapItems(\Magento\Quote\Api\Data\ShippingAssignmentInterface $shippingAssignment, $priceIncludesTax, $useBaseCurrency)
        {
            return [];
        }

        public function mapAddress($address)
        {
            return $address;
        }

        protected function processAppliedTaxes(\Magento\Quote\Model\Quote\Address\Total $total, \Magento\Quote\Api\Data\ShippingAssignmentInterface $shippingAssignment, array $itemsByType)
        {
            return $this;
        }

        public static function getAssociatedItemCode($item)
        {
            return null;
        }

        /** Applied taxes (AppliedTaxInterface, by rate key) as Magento keeps them on the total: arrays. */
        public function convertAppliedTaxes($appliedTaxes, $baseAppliedTaxes, $extraInfo = [])
        {
            $out = [];
            foreach ((array) $appliedTaxes as $id => $tax) {
                $base = ((array) $baseAppliedTaxes)[$id] ?? $tax;
                $rates = [];
                foreach ((array) ($tax->getRates() ?? []) as $rate) {
                    $rates[] = ['percent' => $rate->getPercent(), 'code' => $rate->getCode(), 'title' => $rate->getTitle()];
                }
                $out[] = array_merge(['amount' => $tax->getAmount(), 'base_amount' => $base->getAmount(), 'percent' => $tax->getPercent(),
                    'id' => $tax->getTaxRateKey(), 'rates' => $rates], (array) $extraInfo);
            }

            return $out;
        }

        /** Adds applied taxes to the total's list (Magento's applied_taxes, by rate id). */
        protected function _saveAppliedTaxes(\Magento\Quote\Model\Quote\Address\Total $total, $applied, $amount, $baseAmount, $rate)
        {
            $all = (array) ($total->getAppliedTaxes() ?? []);
            foreach ((array) $applied as $row) {
                $id = (string) ($row['id'] ?? ('zx-' . $rate));
                $all[$id] ??= array_merge($row, ['amount' => 0.0, 'base_amount' => 0.0]);
                $all[$id]['amount'] += (float) $amount;
                $all[$id]['base_amount'] += (float) $baseAmount;
            }
            $total->setAppliedTaxes($all);

            return $this;
        }
    }
}

namespace Zx\Mg {
    /** A factory of the tax data objects, where the object manager has none to give. */
    final class TaxFactory
    {
        public function __construct(private string $class)
        {
        }

        public function create(array $data = [])
        {
            return new ($this->class)($data);
        }
    }

    /** The rate of a tax class: the module's configuration (zx/tax/class/<id>), else the cart's goods rate. */
    final class Tax
    {
        public static function rate(string $class): float
        {
            $configured = Mg::value('zx/tax/class/' . $class);
            if ($configured !== null && $configured !== '' && is_numeric($configured)) {
                return (float) $configured;
            }
            if ($class === '0' || $class === '') {
                return 0.0;
            }
            $r = Mg::$request;
            $taxes = (array) ($r['totals']['taxes'] ?? []);
            $goods = 0.0;
            $weighted = 0.0;
            foreach ((array) ($r['items'] ?? []) as $i) {
                $goods += (float) ($i['rowTotal'] ?? 0);
                $weighted += (float) ($i['rowTotal'] ?? 0) * (float) ($i['taxPercent'] ?? 0);
            }
            if ($goods > 0) {
                return round($weighted / $goods, 4);
            }

            return (float) ($r['totals']['taxRate'] ?? ($taxes !== [] ? max(array_map('floatval', array_keys($taxes))) : 0.0));
        }
    }
}
