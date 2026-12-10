<?php declare(strict_types=1);

/**
 * Magento's quote, order, payment and shipping, over the shop's: the quote is the shop's cart as the
 * bridge read it (Zx\Mg\Mg::$request), its addresses the customer's, its payment the chosen payment
 * method; the order is the shop's placed order. Totals collectors, observers and plugins of a module work
 * on these objects; the bridge reads back what they set.
 */

namespace Magento\Quote\Api\Data {
    interface CartInterface
    {
    }

    interface CartItemInterface
    {
    }

    interface AddressInterface
    {
    }

    interface PaymentInterface
    {
    }

    interface ShippingAssignmentInterface
    {
    }

    interface ShippingInterface
    {
    }

    interface TotalsInterface
    {
    }

    interface TotalSegmentInterface
    {
    }

    interface ShippingMethodInterface
    {
    }
}

namespace Magento\Quote\Api {
    interface CartRepositoryInterface
    {
    }

    interface CartManagementInterface
    {
    }

    interface PaymentMethodManagementInterface
    {
    }

    interface ShippingMethodManagementInterface
    {
    }

    interface BillingAddressManagementInterface
    {
    }
}

namespace Magento\Quote\Model {
    use Magento\Framework\DataObject;

    /** The shop's cart as Magento's quote. Items, addresses and payment are made once per request. */
    class Quote extends \Magento\Framework\Model\AbstractExtensibleModel implements \Magento\Quote\Api\Data\CartInterface
    {
        protected $zxDataInterface = \Magento\Quote\Api\Data\CartInterface::class;

        private ?array $items = null;

        private ?Quote\Address $shipping = null;

        private ?Quote\Address $billing = null;

        private ?Quote\Payment $payment = null;

        public function __construct(array $request = [])
        {
            $r = $request;
            $items = (array) ($r['items'] ?? []);
            $c = $r['customer'] ?? [];
            parent::__construct([
                'entity_id' => $r['quoteId'] ?? null,
                'store_id' => $r['store']['id'] ?? 1,
                'is_active' => 1,
                'is_virtual' => $items !== [] && !array_filter($items, static fn ($i) => empty($i['virtual'])) ? 1 : 0,
                'customer_id' => !empty($c['loggedIn']) ? ($c['id'] ?? null) : null,
                'customer_email' => $c['email'] ?? null,
                'customer_firstname' => $c['firstname'] ?? null,
                'customer_lastname' => $c['lastname'] ?? null,
                'customer_group_id' => !empty($c['loggedIn']) ? ($c['group'] ?? 0) : 0,
                'customer_is_guest' => empty($c['loggedIn']) ? 1 : 0,
                'customer_tax_class_id' => 3,
                'quote_currency_code' => $r['store']['currency'] ?? 'EUR',
                'base_currency_code' => $r['store']['currency'] ?? 'EUR',
                'store_currency_code' => $r['store']['currency'] ?? 'EUR',
                'items_count' => \count($items),
                'items_qty' => array_sum(array_map(static fn ($i) => (float) ($i['qty'] ?? 0), $items)),
                'subtotal' => (float) ($r['totals']['subtotal'] ?? 0),
                'base_subtotal' => (float) ($r['totals']['subtotal'] ?? 0),
                'subtotal_with_discount' => (float) ($r['totals']['subtotal'] ?? 0) + (float) ($r['totals']['discount'] ?? 0),
                'base_subtotal_with_discount' => (float) ($r['totals']['subtotal'] ?? 0) + (float) ($r['totals']['discount'] ?? 0),
                'grand_total' => (float) ($r['totals']['grand'] ?? 0),
                'base_grand_total' => (float) ($r['totals']['grand'] ?? 0),
                'coupon_code' => $r['coupon'] ?? null,
                'remote_ip' => $r['ip'] ?? null,
            ] + (array) ($r['quoteData'] ?? []));
        }

        public function getId()
        {
            return $this->_data['entity_id'];
        }

        public function getStoreId()
        {
            return $this->_data['store_id'];
        }

        public function getStore()
        {
            return \Zx\Mg\Mg::$om->get(\Magento\Store\Model\StoreManagerInterface::class)->getStore();
        }

        public function isVirtual()
        {
            return (bool) $this->_data['is_virtual'];
        }

        public function getIsVirtual()
        {
            return $this->isVirtual();
        }

        /** @return list<Quote\Item> */
        public function getAllItems()
        {
            if ($this->items === null) {
                $this->items = [];
                foreach ((array) (\Zx\Mg\Mg::$request['items'] ?? []) as $i) {
                    $this->items[] = new Quote\Item($i, $this);
                }
            }

            return $this->items;
        }

        public function getAllVisibleItems()
        {
            return array_values(array_filter($this->getAllItems(), static fn ($i) => !$i->getParentItemId()));
        }

        public function getItems()
        {
            return $this->getAllVisibleItems();
        }

        public function getItemsCollection($useCache = true)
        {
            return new \Zx\Mg\Collection($this->getAllItems());
        }

        public function getItemById($itemId)
        {
            foreach ($this->getAllItems() as $i) {
                if ((string) $i->getId() === (string) $itemId) {
                    return $i;
                }
            }

            return false;
        }

        public function getItemByProduct($product)
        {
            foreach ($this->getAllItems() as $i) {
                if ((string) $i->getProductId() === (string) $product->getId()) {
                    return $i;
                }
            }

            return false;
        }

        public function hasItems()
        {
            return $this->getAllItems() !== [];
        }

        public function getItemsCount()
        {
            return $this->_data['items_count'];
        }

        public function getItemsQty()
        {
            return $this->_data['items_qty'];
        }

        public function getItemVirtualQty()
        {
            return 0;
        }

        public function getShippingAddress()
        {
            return $this->shipping ??= new Quote\Address((array) (\Zx\Mg\Mg::$request['shipping'] ?? []) + ['address_type' => 'shipping'], $this);
        }

        public function getBillingAddress()
        {
            return $this->billing ??= new Quote\Address((array) (\Zx\Mg\Mg::$request['billing'] ?? \Zx\Mg\Mg::$request['shipping'] ?? []) + ['address_type' => 'billing'], $this);
        }

        public function getAllAddresses()
        {
            return [$this->getBillingAddress(), $this->getShippingAddress()];
        }

        public function getAllShippingAddresses()
        {
            return [$this->getShippingAddress()];
        }

        public function getPayment()
        {
            return $this->payment ??= new Quote\Payment((array) (\Zx\Mg\Mg::$request['payment'] ?? []), $this);
        }

        public function getCustomer()
        {
            return new \Magento\Customer\Model\Data\Customer();
        }

        public function getCustomerIsGuest()
        {
            return $this->_data['customer_is_guest'];
        }

        public function getCustomerGroupId()
        {
            return $this->_data['customer_group_id'];
        }

        public function getCustomerId()
        {
            return $this->_data['customer_id'];
        }

        public function collectTotals()
        {
            return $this;
        }

        public function setTotalsCollectedFlag($flag)
        {
            return $this;
        }

        public function getTotals()
        {
            return \Zx\Mg\Totals::$last;
        }

        public function addErrorInfo($type = 'error', $origin = null, $code = null, $message = null, $additionalData = null)
        {
            \Zx\Mg\Mg::$messages[] = ['type' => 'error', 'text' => (string) $message];

            return $this;
        }

        public function getHasError()
        {
            return \in_array('error', array_column(\Zx\Mg\Mg::$messages, 'type'), true);
        }

        public function setHasError($flag)
        {
            return $this;
        }

        public function validateMinimumAmount($multishipping = false)
        {
            return true;
        }

        public function reserveOrderId()
        {
            return $this;
        }

        public function getExtensionAttributes()
        {
            return $this->_data['extension_attributes'] ??= new DataObject();
        }
    }

    class QuoteRepository implements \Magento\Quote\Api\CartRepositoryInterface
    {
        public function get($cartId, array $sharedStoreIds = [])
        {
            return \Zx\Mg\Mg::quote();
        }

        public function getActive($cartId, array $sharedStoreIds = [])
        {
            return \Zx\Mg\Mg::quote();
        }

        public function getForCustomer($customerId, array $sharedStoreIds = [])
        {
            return \Zx\Mg\Mg::quote();
        }

        public function getActiveForCustomer($customerId, array $sharedStoreIds = [])
        {
            return \Zx\Mg\Mg::quote();
        }

        public function save(\Magento\Quote\Api\Data\CartInterface $quote)
        {
        }

        public function delete(\Magento\Quote\Api\Data\CartInterface $quote)
        {
        }
    }

    class ShippingAssignment extends DataObject implements \Magento\Quote\Api\Data\ShippingAssignmentInterface
    {
        public function getShipping()
        {
            return $this->_data['shipping'];
        }

        public function getItems()
        {
            return $this->_data['items'] ?? [];
        }
    }

    class Shipping extends DataObject implements \Magento\Quote\Api\Data\ShippingInterface
    {
        public function getAddress()
        {
            return $this->_data['address'];
        }

        public function getMethod()
        {
            return $this->_data['method'] ?? null;
        }
    }
}

namespace Magento\Quote\Model\Cart {
    class Totals extends \Magento\Framework\DataObject implements \Magento\Quote\Api\Data\TotalsInterface
    {
    }
}

namespace Magento\Quote\Model\Quote\Item {
    /** Magento's base of quote items (and of order items' quote side): an extensible model. */
    abstract class AbstractItem extends \Magento\Framework\Model\AbstractExtensibleModel
    {
        protected $zxDataInterface = \Magento\Quote\Api\Data\CartItemInterface::class;
    }
}

namespace Magento\Quote\Model\Quote {
    use Magento\Framework\DataObject;

    /** A line of the shop's cart as a quote item: its product, quantity and prices (net and gross). */
    class Item extends Item\AbstractItem implements \Magento\Quote\Api\Data\CartItemInterface
    {
        private ?\Magento\Catalog\Model\Product $product = null;

        public function __construct(array $i = [], private ?\Magento\Quote\Model\Quote $quote = null)
        {
            $qty = (float) ($i['qty'] ?? 1);
            parent::__construct([
                'item_id' => $i['id'] ?? null,
                'quote_id' => $quote?->getId(),
                'product_id' => $i['productId'] ?? null,
                'sku' => $i['sku'] ?? null,
                'name' => $i['name'] ?? null,
                'qty' => $qty,
                'product_type' => $i['type'] ?? 'simple',
                'is_virtual' => !empty($i['virtual']) ? 1 : 0,
                'price' => (float) ($i['price'] ?? 0),
                'base_price' => (float) ($i['price'] ?? 0),
                'price_incl_tax' => (float) ($i['priceInclTax'] ?? $i['price'] ?? 0),
                'base_price_incl_tax' => (float) ($i['priceInclTax'] ?? $i['price'] ?? 0),
                'row_total' => (float) ($i['rowTotal'] ?? ($i['price'] ?? 0) * $qty),
                'base_row_total' => (float) ($i['rowTotal'] ?? ($i['price'] ?? 0) * $qty),
                'row_total_incl_tax' => (float) ($i['rowTotalInclTax'] ?? $i['rowTotal'] ?? 0),
                'base_row_total_incl_tax' => (float) ($i['rowTotalInclTax'] ?? $i['rowTotal'] ?? 0),
                'tax_percent' => (float) ($i['taxPercent'] ?? 0),
                'tax_amount' => (float) ($i['taxAmount'] ?? 0),
                'base_tax_amount' => (float) ($i['taxAmount'] ?? 0),
                'discount_amount' => 0.0,
                'base_discount_amount' => 0.0,
                'weight' => (float) ($i['weight'] ?? 0),
                'row_weight' => (float) ($i['weight'] ?? 0) * $qty,
                'parent_item_id' => null,
                'free_shipping' => !empty($i['freeShipping']) ? 1 : 0,
                'product_data' => $i,
            ]);
        }

        public function getId()
        {
            return $this->_data['item_id'];
        }

        public function getItemId()
        {
            return $this->_data['item_id'];
        }

        public function getQuote()
        {
            return $this->quote ?? \Zx\Mg\Mg::quote();
        }

        public function getAddress()
        {
            return $this->getQuote()->getShippingAddress();
        }

        public function getProduct()
        {
            if ($this->product === null) {
                $i = $this->_data['product_data'];
                $this->product = new \Magento\Catalog\Model\Product((array) ($i['attributes'] ?? []) + [
                    'entity_id' => $i['productId'] ?? null, 'sku' => $i['sku'] ?? null, 'name' => $i['name'] ?? null,
                    'price' => (float) ($i['price'] ?? 0), 'final_price' => (float) ($i['price'] ?? 0),
                    'type_id' => $i['type'] ?? 'simple', 'weight' => (float) ($i['weight'] ?? 0), 'url' => $i['url'] ?? null,
                    'tax_class_id' => 2, 'status' => 1, 'visibility' => 4,
                ]);
            }

            return $this->product;
        }

        public function getProductId()
        {
            return $this->_data['product_id'];
        }

        public function getParentItem()
        {
            return null;
        }

        public function getChildren()
        {
            return [];
        }

        public function getHasChildren()
        {
            return false;
        }

        public function isChildrenCalculated()
        {
            return false;
        }

        public function isShipSeparately()
        {
            return false;
        }

        public function isDeleted($isDeleted = null)
        {
            return false;
        }

        public function getOptionByCode($code)
        {
            return null;
        }

        public function getOptions()
        {
            return [];
        }

        public function getBuyRequest()
        {
            return new DataObject(['qty' => $this->_data['qty'], 'product' => $this->_data['product_id']]);
        }

        public function getCalculationPrice()
        {
            return $this->_data['price'];
        }

        public function getBaseCalculationPrice()
        {
            return $this->_data['price'];
        }

        public function getCalculationPriceOriginal()
        {
            return $this->_data['price'];
        }

        public function getOriginalPrice()
        {
            return $this->_data['price'];
        }

        public function getConvertedPrice()
        {
            return $this->_data['price'];
        }

        public function getTotalQty()
        {
            return $this->_data['qty'];
        }

        public function getQtyToAdd()
        {
            return $this->_data['qty'];
        }

        public function getIsVirtual()
        {
            return (bool) $this->_data['is_virtual'];
        }

        public function getExtensionAttributes()
        {
            return $this->_data['extension_attributes'] ??= new DataObject();
        }

        public function addErrorInfo($origin = null, $code = null, $message = null, $additionalData = null)
        {
            \Zx\Mg\Mg::$messages[] = ['type' => 'error', 'text' => (string) $message];

            return $this;
        }

        public function setHasError($flag)
        {
            return $this;
        }

        public function getHasError()
        {
            return false;
        }
    }

    /** The customer's shipping or billing address of the shop's request; the shipping one carries the shipping method and its amount. */
    class Address extends \Magento\Framework\Model\AbstractExtensibleModel implements \Magento\Quote\Api\Data\AddressInterface
    {
        protected $zxDataInterface = \Magento\Quote\Api\Data\AddressInterface::class;

        public const TYPE_SHIPPING = 'shipping';
        public const TYPE_BILLING = 'billing';
        public const RATES_FETCH = 1;
        public const RATES_RECALCULATE = 2;

        private ?array $rates = null;

        public function __construct(array $a = [], private ?\Magento\Quote\Model\Quote $quote = null)
        {
            $t = \Zx\Mg\Mg::$request['totals'] ?? [];
            $ship = ($a['address_type'] ?? '') === 'shipping';
            parent::__construct([
                'address_type' => $a['address_type'] ?? 'shipping',
                'country_id' => $a['country'] ?? null,
                'postcode' => $a['postcode'] ?? null,
                'city' => $a['city'] ?? null,
                'region' => $a['region'] ?? null,
                'region_id' => $a['regionId'] ?? null,
                'region_code' => $a['regionCode'] ?? null,
                'street' => implode("\n", (array) ($a['street'] ?? [])),
                'firstname' => $a['firstname'] ?? null,
                'lastname' => $a['lastname'] ?? null,
                'company' => $a['company'] ?? null,
                'telephone' => $a['telephone'] ?? null,
                'email' => \Zx\Mg\Mg::$request['customer']['email'] ?? null,
                'vat_id' => $a['vatId'] ?? null,
                'customer_id' => $quote?->getCustomerId(),
                'quote_id' => $quote?->getId(),
                'shipping_method' => $ship ? (\Zx\Mg\Mg::$request['shippingMethod']['code'] ?? null) : null,
                'shipping_description' => $ship ? (\Zx\Mg\Mg::$request['shippingMethod']['title'] ?? null) : null,
                'shipping_amount' => $ship ? (float) ($t['shipping'] ?? 0) : 0.0,
                'base_shipping_amount' => $ship ? (float) ($t['shipping'] ?? 0) : 0.0,
                'shipping_incl_tax' => $ship ? (float) ($t['shippingInclTax'] ?? $t['shipping'] ?? 0) : 0.0,
                'base_shipping_incl_tax' => $ship ? (float) ($t['shippingInclTax'] ?? $t['shipping'] ?? 0) : 0.0,
                'subtotal' => (float) ($t['subtotal'] ?? 0),
                'base_subtotal' => (float) ($t['subtotal'] ?? 0),
                'subtotal_incl_tax' => (float) ($t['subtotalInclTax'] ?? $t['subtotal'] ?? 0),
                'base_subtotal_total_incl_tax' => (float) ($t['subtotalInclTax'] ?? $t['subtotal'] ?? 0),
                'subtotal_with_discount' => (float) ($t['subtotal'] ?? 0) + (float) ($t['discount'] ?? 0),
                'base_subtotal_with_discount' => (float) ($t['subtotal'] ?? 0) + (float) ($t['discount'] ?? 0),
                'discount_amount' => (float) ($t['discount'] ?? 0),
                'base_discount_amount' => (float) ($t['discount'] ?? 0),
                'tax_amount' => (float) ($t['tax'] ?? 0),
                'base_tax_amount' => (float) ($t['tax'] ?? 0),
                'grand_total' => (float) ($t['grand'] ?? 0),
                'base_grand_total' => (float) ($t['grand'] ?? 0),
                'weight' => array_sum(array_map(static fn ($i) => (float) ($i['weight'] ?? 0) * (float) ($i['qty'] ?? 1), (array) (\Zx\Mg\Mg::$request['items'] ?? []))),
                'free_shipping' => 0,
                'same_as_billing' => 1,
            ]);
            // a placed order: the amounts the module's collectors added to the cart are its line items; on the
            // quote's address as Magento keeps them, for the observers that copy them onto the order
            if ($ship || ($quote?->isVirtual() ?? false)) {
                foreach ((array) ($t['mg'] ?? []) as $code => $amount) {
                    $this->setData((string) $code, (float) $amount);
                    $this->setData('base_' . $code, (float) $amount);
                }
            }
        }

        public function getQuote()
        {
            return $this->quote ?? \Zx\Mg\Mg::quote();
        }

        public function getAllItems()
        {
            return $this->getQuote()->getAllItems();
        }

        public function getAllVisibleItems()
        {
            return $this->getQuote()->getAllVisibleItems();
        }

        public function getAllNonNominalItems()
        {
            return $this->getAllItems();
        }

        public function getItemsCollection()
        {
            return new \Zx\Mg\Collection($this->getAllItems());
        }

        public function getStreet()
        {
            return explode("\n", (string) $this->_data['street']);
        }

        public function getStreetLine($number)
        {
            return $this->getStreet()[$number - 1] ?? '';
        }

        public function getStreetFull()
        {
            return (string) $this->_data['street'];
        }

        public function getName()
        {
            return trim($this->_data['firstname'] . ' ' . $this->_data['lastname']);
        }

        public function getCountryModel()
        {
            return new DataObject(['country_id' => $this->_data['country_id'], 'name' => $this->_data['country_id']]);
        }

        public function getRegionCode()
        {
            return $this->_data['region_code'];
        }

        /** The shop's shipping methods for this request as Magento's rates (carrier_method codes, their price where the shop knows it). */
        public function getAllShippingRates()
        {
            if ($this->rates === null) {
                $this->rates = [];
                foreach ((array) (\Zx\Mg\Mg::$request['shippingMethods'] ?? []) as $m) {
                    $this->rates[] = new Address\Rate(['code' => $m['code'], 'carrier' => $m['carrier'], 'carrier_title' => $m['title'],
                        'method' => $m['method'], 'method_title' => $m['title'], 'price' => $m['price'] ?? null, 'address' => $this]);
                }
            }

            return $this->rates;
        }

        public function getShippingRatesCollection()
        {
            return new \Zx\Mg\Collection($this->getAllShippingRates());
        }

        public function getGroupedAllShippingRates()
        {
            $out = [];
            foreach ($this->getAllShippingRates() as $r) {
                $out[$r->getCarrier()][] = $r;
            }

            return $out;
        }

        public function getShippingRateByCode($code)
        {
            foreach ($this->getAllShippingRates() as $r) {
                if ($r->getCode() === $code) {
                    return $r;
                }
            }

            return false;
        }

        public function collectShippingRates()
        {
            return $this;
        }

        public function requestShippingRates($item = null)
        {
            return true;
        }

        public function getTotals()
        {
            return \Zx\Mg\Totals::$last;
        }

        public function getExtensionAttributes()
        {
            return $this->_data['extension_attributes'] ??= new DataObject();
        }
    }

    class Payment extends DataObject implements \Magento\Quote\Api\Data\PaymentInterface
    {
        public function __construct(array $p = [], private ?\Magento\Quote\Model\Quote $quote = null)
        {
            parent::__construct(['method' => $p['code'] ?? null, 'method_title' => $p['title'] ?? null, 'additional_information' => []]);
        }

        public function getMethod()
        {
            return $this->_data['method'];
        }

        public function getQuote()
        {
            return $this->quote ?? \Zx\Mg\Mg::quote();
        }

        public function getMethodInstance()
        {
            foreach ((array) (\Zx\Mg\Mg::$request['paymentMethods'] ?? []) as $m) {
                if ($m['code'] === $this->getMethod()) {
                    return new \Magento\Payment\Model\Method\Adapter($m);
                }
            }

            return new \Magento\Payment\Model\Method\Adapter(['code' => $this->getMethod(), 'title' => $this->_data['method_title']]);
        }

        public function getAdditionalInformation($key = null)
        {
            return $key === null ? $this->_data['additional_information'] : ($this->_data['additional_information'][$key] ?? null);
        }

        public function setAdditionalInformation($key, $value = null)
        {
            if (\is_array($key)) {
                $this->_data['additional_information'] = $key;
            } else {
                $this->_data['additional_information'][$key] = $value;
            }

            return $this;
        }

        public function getExtensionAttributes()
        {
            return $this->_data['extension_attributes'] ??= new DataObject();
        }
    }

    class TotalsCollector
    {
        public function collect($quote)
        {
            return \Zx\Mg\Totals::$last ?? new Address\Total();
        }

        public function collectAddressTotals($quote, $address)
        {
            return \Zx\Mg\Totals::$last ?? new Address\Total();
        }

        public function collectQuoteTotals($quote)
        {
            return \Zx\Mg\Totals::$last ?? new Address\Total();
        }
    }
}

namespace Magento\Quote\Model\Quote\Address {
    use Magento\Framework\DataObject;

    /** Magento's totals of an address: each collector sets its amount by its code; the grand total is their sum. */
    class Total extends DataObject
    {
        protected array $totalAmounts = [];

        protected array $baseTotalAmounts = [];

        public function setTotalAmount($code, $amount)
        {
            $this->totalAmounts[$code] = $amount;
            $this->setData($code === 'subtotal' ? $code : $code . '_amount', $amount);

            return $this;
        }

        public function setBaseTotalAmount($code, $amount)
        {
            $this->baseTotalAmounts[$code] = $amount;
            $this->setData($code === 'subtotal' ? 'base_subtotal' : 'base_' . $code . '_amount', $amount);

            return $this;
        }

        public function addTotalAmount($code, $amount)
        {
            return $this->setTotalAmount($code, $this->getTotalAmount($code) + (float) $amount);
        }

        public function addBaseTotalAmount($code, $amount)
        {
            return $this->setBaseTotalAmount($code, $this->getBaseTotalAmount($code) + (float) $amount);
        }

        public function getTotalAmount($code)
        {
            return (float) ($this->totalAmounts[$code] ?? 0);
        }

        public function getBaseTotalAmount($code)
        {
            return (float) ($this->baseTotalAmounts[$code] ?? 0);
        }

        public function getAllTotalAmounts()
        {
            return $this->totalAmounts;
        }

        public function getAllBaseTotalAmounts()
        {
            return $this->baseTotalAmounts;
        }

        public function setFullInfo($info)
        {
            return $this->setData('full_info', $info);
        }

        public function getFullInfo()
        {
            return $this->getData('full_info') ?? [];
        }
    }

    class Rate extends DataObject
    {
    }

}

namespace Magento\Quote\Model\Quote\Address\Total {
    /** A totals collector of sales.xml: collect() sets the amount of its code, fetch() the line the customer sees. */
    abstract class AbstractTotal implements CollectorInterface, ReaderInterface
    {
        protected $_code;

        protected $_address = null;

        protected $total;

        protected $_itemRowTotalKey = null;

        public function setCode($code)
        {
            $this->_code = $code;

            return $this;
        }

        public function getCode()
        {
            return $this->_code;
        }

        public function getLabel()
        {
            return '';
        }

        public function collect(\Magento\Quote\Model\Quote $quote, \Magento\Quote\Api\Data\ShippingAssignmentInterface $shippingAssignment, \Magento\Quote\Model\Quote\Address\Total $total)
        {
            $this->_setAddress($shippingAssignment->getShipping()->getAddress());
            $this->_setTotal($total);
            $this->_setAmount(0);
            $this->_setBaseAmount(0);

            return $this;
        }

        public function fetch(\Magento\Quote\Model\Quote $quote, \Magento\Quote\Model\Quote\Address\Total $total)
        {
            return [];
        }

        protected function _setAddress($address)
        {
            $this->_address = $address;

            return $this;
        }

        protected function _getAddress()
        {
            if ($this->_address === null) {
                throw new \Magento\Framework\Exception\LocalizedException(new \Magento\Framework\Phrase('The address model is not defined.'));
            }

            return $this->_address;
        }

        public function _setTotal(\Magento\Quote\Model\Quote\Address\Total $total)
        {
            $this->total = $total;

            return $this;
        }

        protected function _getTotal()
        {
            return $this->total;
        }

        protected function _setAmount($amount)
        {
            if ($this->total !== null) {
                $this->total->setTotalAmount($this->getCode(), $amount);
            }

            return $this;
        }

        protected function _setBaseAmount($baseAmount)
        {
            if ($this->total !== null) {
                $this->total->setBaseTotalAmount($this->getCode(), $baseAmount);
            }

            return $this;
        }

        protected function _addAmount($amount)
        {
            if ($this->total !== null) {
                $this->total->addTotalAmount($this->getCode(), $amount);
            }

            return $this;
        }

        protected function _addBaseAmount($baseAmount)
        {
            if ($this->total !== null) {
                $this->total->addBaseTotalAmount($this->getCode(), $baseAmount);
            }

            return $this;
        }

        protected function _getAddressItems(\Magento\Quote\Model\Quote\Address $address)
        {
            return $address->getAllItems();
        }

        public function getItemRowTotal($item)
        {
            return $item->getRowTotal();
        }

        public function getItemBaseRowTotal($item)
        {
            return $item->getBaseRowTotal();
        }

        public function getIsItemRowTotalCompoundable($item)
        {
            return true;
        }

        public function setItemRowTotalKey($key)
        {
            $this->_itemRowTotalKey = $key;

            return $this;
        }

        public function processConfigArray($config, $store)
        {
            return $config;
        }
    }
}

namespace Magento\Quote\Model\Quote\Address\RateResult {
    abstract class AbstractResult extends \Magento\Framework\DataObject
    {
        public function setPrice($price)
        {
            return $this->setData('price', $price);
        }
    }

    class Method extends AbstractResult
    {
    }

    class Error extends AbstractResult
    {
        public function getErrorMessage()
        {
            return $this->getData('error_message');
        }
    }
}

namespace Magento\Shipping\Model\Rate {
    /** The rates of a request, as Magento's carriers return them: a plugin may filter or reorder them. */
    class Result
    {
        protected $_rates = [];

        protected $_error = null;

        public function reset()
        {
            $this->_rates = [];

            return $this;
        }

        public function setError($error)
        {
            $this->_error = $error;
        }

        public function getError()
        {
            return $this->_error;
        }

        public function append($result)
        {
            if ($result instanceof self) {
                foreach ($result->getAllRates() as $r) {
                    $this->append($r);
                }
            } elseif ($result instanceof \Magento\Quote\Model\Quote\Address\RateResult\AbstractResult) {
                $this->_rates[] = $result;
            }

            return $this;
        }

        public function getAllRates()
        {
            return $this->_rates;
        }

        public function getRateById($id)
        {
            return $this->_rates[$id] ?? null;
        }

        public function getRatesByCarrier($carrier)
        {
            return array_values(array_filter($this->_rates, static fn ($r) => $r->getCarrier() === $carrier));
        }

        public function asArray()
        {
            $out = [];
            foreach ($this->_rates as $r) {
                $out[$r->getCarrier()]['title'] = $r->getCarrierTitle();
                $out[$r->getCarrier()]['methods'][$r->getMethod()] = ['title' => $r->getMethodTitle(), 'price' => $r->getPrice()];
            }

            return $out;
        }

        public function getCheapestRate()
        {
            $best = null;
            foreach ($this->_rates as $r) {
                if ($best === null || $r->getPrice() < $best->getPrice()) {
                    $best = $r;
                }
            }

            return $best;
        }

        public function sortRatesByPrice()
        {
            usort($this->_rates, static fn ($a, $b) => $a->getPrice() <=> $b->getPrice());

            return $this;
        }

        public function updateRatePrice($packageCount)
        {
            return $this;
        }
    }
}

namespace Magento\Payment\Model {
    interface MethodInterface
    {
    }

    /** The shop's payment methods of the request as Magento's available methods: a plugin may remove some. */
    class MethodList
    {
        public function getAvailableMethods(?\Magento\Quote\Api\Data\CartInterface $quote = null)
        {
            $out = [];
            foreach ((array) (\Zx\Mg\Mg::$request['paymentMethods'] ?? []) as $m) {
                $out[] = new Method\Adapter($m);
            }

            return $out;
        }
    }

    class PaymentMethodList
    {
        public function getList($storeId)
        {
            return (new MethodList())->getAvailableMethods();
        }

        public function getActiveList($storeId)
        {
            return $this->getList($storeId);
        }
    }

    class Config
    {
        public function getActiveMethods()
        {
            $out = [];
            foreach ((new MethodList())->getAvailableMethods() as $m) {
                $out[$m->getCode()] = $m;
            }

            return $out;
        }
    }
}

namespace Magento\Payment\Model\Method {
    class Adapter extends \Magento\Framework\DataObject implements \Magento\Payment\Model\MethodInterface
    {
        public function getCode()
        {
            return $this->_data['code'] ?? null;
        }

        public function getTitle()
        {
            return $this->_data['title'] ?? null;
        }

        public function isAvailable(?\Magento\Quote\Api\Data\CartInterface $quote = null)
        {
            return true;
        }

        public function isActive($storeId = null)
        {
            return true;
        }

        public function getConfigData($field, $storeId = null)
        {
            return $field === 'title' ? $this->getTitle() : ($field === 'active' ? '1' : \Zx\Mg\Mg::value('payment/' . $this->getCode() . '/' . $field));
        }

        public function canUseForCountry($country)
        {
            return true;
        }

        public function canUseForCurrency($currencyCode)
        {
            return true;
        }

        public function isOffline()
        {
            return \in_array($this->getCode(), ['cashondelivery', 'checkmo', 'banktransfer', 'purchaseorder', 'free'], true);
        }
    }
}

namespace Magento\Tax\Model {
    /** Tax rates of the request: the shop's rate of the cart's goods (in proportion to their amounts). */
    class Calculation
    {
        public function getRateRequest($shippingAddress = null, $billingAddress = null, $customerTaxClass = null, $store = null, $customerId = null)
        {
            return new \Magento\Framework\DataObject(['country_id' => $shippingAddress?->getCountryId(), 'customer_class_id' => $customerTaxClass, 'store' => $store]);
        }

        public function getRate($request)
        {
            return (float) (\Zx\Mg\Mg::$request['totals']['taxRate'] ?? 0);
        }

        public function getStoreRate($request, $store = null)
        {
            return $this->getRate($request);
        }

        public function calcTaxAmount($price, $taxRate, $priceIncludeTax = false, $round = true)
        {
            $taxRate /= 100;
            $amount = $priceIncludeTax ? $price * (1 - 1 / (1 + $taxRate)) : $price * $taxRate;

            return $round ? $this->round($amount) : $amount;
        }

        public function round($price)
        {
            return round((float) $price, 2);
        }

        public function getDefaultCustomerTaxClass($store = null)
        {
            return 3;
        }

        public function getAppliedRates($request)
        {
            return [];
        }
    }

    class Config
    {
        public function priceIncludesTax($store = null)
        {
            return (\Zx\Mg\Mg::$request['taxState'] ?? 'gross') === 'gross';
        }

        public function shippingPriceIncludesTax($store = null)
        {
            return $this->priceIncludesTax();
        }

        public function displayCartPricesInclTax($store = null)
        {
            return $this->priceIncludesTax();
        }

        public function displayCartSubtotalInclTax($store = null)
        {
            return $this->priceIncludesTax();
        }

        public function displayCartShippingInclTax($store = null)
        {
            return $this->priceIncludesTax();
        }

        public function getShippingTaxClass($store = null)
        {
            return 2;
        }

        public function applyTaxAfterDiscount($store = null)
        {
            return true;
        }
    }
}

namespace Magento\Sales\Api {
    interface OrderRepositoryInterface
    {
    }

    interface OrderManagementInterface
    {
    }
}

namespace Magento\Sales\Api\Data {
    interface OrderInterface
    {
    }

    interface OrderItemInterface
    {
    }

    interface OrderAddressInterface
    {
    }

    interface OrderPaymentInterface
    {
    }

    interface OrderStatusHistoryInterface
    {
    }
}

namespace Magento\Sales\Model {
    use Magento\Framework\DataObject;

    /**
     * The shop's placed order as Magento's order. What a module sets on it (data, a comment, a state) is
     * read back by the bridge: data and comments become the order's custom fields.
     */
    class Order extends \Magento\Framework\Model\AbstractExtensibleModel implements \Magento\Sales\Api\Data\OrderInterface
    {
        protected $zxDataInterface = \Magento\Sales\Api\Data\OrderInterface::class;

        public const STATE_NEW = 'new';
        public const STATE_PENDING_PAYMENT = 'pending_payment';
        public const STATE_PROCESSING = 'processing';
        public const STATE_COMPLETE = 'complete';
        public const STATE_CLOSED = 'closed';
        public const STATE_CANCELED = 'canceled';
        public const STATE_HOLDED = 'holded';
        public const STATE_PAYMENT_REVIEW = 'payment_review';

        /** @var array<string, mixed> data of the order as the shop placed it: anything set beyond it is the module's */
        public array $original = [];

        /** @var list<string> comments added to the order's history */
        public array $comments = [];

        private ?array $items = null;

        public function __construct(array $o = [])
        {
            parent::__construct($o);
            $this->original = $o;
        }

        public function getId()
        {
            return $this->_data['entity_id'] ?? null;
        }

        public function getEntityId()
        {
            return $this->getId();
        }

        public function getIncrementId()
        {
            return $this->_data['increment_id'] ?? null;
        }

        public function getRealOrderId()
        {
            return $this->getIncrementId();
        }

        public function getStore()
        {
            return \Zx\Mg\Mg::$om->get(\Magento\Store\Model\StoreManagerInterface::class)->getStore();
        }

        public function getAllItems()
        {
            if ($this->items === null) {
                $this->items = [];
                foreach ((array) ($this->_data['zx_items'] ?? []) as $i) {
                    $this->items[] = new Order\Item($i, $this);
                }
            }

            return $this->items;
        }

        public function getAllVisibleItems()
        {
            return array_values(array_filter($this->getAllItems(), static fn ($i) => !$i->getParentItemId()));
        }

        public function getItems()
        {
            return $this->getAllItems();
        }

        public function getItemsCollection($filterByTypes = [], $nonChildrenOnly = false)
        {
            return new \Zx\Mg\Collection($this->getAllItems());
        }

        public function getPayment()
        {
            return $this->_data['zx_payment_object'] ??= new Order\Payment((array) ($this->_data['zx_payment'] ?? []), $this);
        }

        public function getShippingAddress()
        {
            return isset($this->_data['zx_shipping']) ? new Order\Address((array) $this->_data['zx_shipping'] + ['address_type' => 'shipping'], $this) : null;
        }

        public function getBillingAddress()
        {
            return new Order\Address((array) ($this->_data['zx_billing'] ?? []) + ['address_type' => 'billing'], $this);
        }

        public function getCustomerName()
        {
            return trim(($this->_data['customer_firstname'] ?? '') . ' ' . ($this->_data['customer_lastname'] ?? ''));
        }

        public function getCustomerIsGuest()
        {
            return (int) ($this->_data['customer_is_guest'] ?? 1);
        }

        public function addStatusHistoryComment($comment, $status = false)
        {
            $this->comments[] = (string) $comment;

            return new DataObject(['comment' => (string) $comment, 'status' => $status]);
        }

        public function addCommentToStatusHistory($comment, $status = false, $isVisibleOnFront = false)
        {
            return $this->addStatusHistoryComment($comment, $status);
        }

        public function getStatusHistories()
        {
            return array_map(static fn ($c) => new DataObject(['comment' => $c]), $this->comments);
        }

        public function canInvoice()
        {
            \Zx\Mg\Mg::note('order', 'canInvoice(): the shop has no invoices in this sense; answered false');

            return false;
        }

        public function canShip()
        {
            return false;
        }

        public function canCancel()
        {
            return false;
        }

        public function canCreditmemo()
        {
            return false;
        }

        public function canHold()
        {
            return false;
        }

        public function getInvoiceCollection()
        {
            return new \Zx\Mg\Collection([]);
        }

        public function hasInvoices()
        {
            return false;
        }

        public function getConfig()
        {
            return new DataObject();
        }

        public function save()
        {
            return $this;
        }

        public function getExtensionAttributes()
        {
            return $this->_data['extension_attributes'] ??= new DataObject();
        }

        public function setExtensionAttributes($attributes)
        {
            $this->_data['extension_attributes'] = $attributes;

            return $this;
        }

        public function getOrderCurrency()
        {
            return new \Magento\Directory\Model\Currency();
        }

        public function formatPrice($price, $addBrackets = false)
        {
            return (new \Magento\Directory\Model\Currency())->format($price, [], true, $addBrackets);
        }

        public function formatPriceTxt($price)
        {
            return (new \Magento\Directory\Model\Currency())->formatTxt($price);
        }

        /** @return array<string, mixed> what the module set on the order beyond what the shop placed */
        public function zxChanges(): array
        {
            $out = [];
            foreach ($this->_data as $k => $v) {
                if (str_starts_with((string) $k, 'zx_') || $k === 'extension_attributes') {
                    continue;
                }
                if (!\array_key_exists($k, $this->original) || $this->original[$k] !== $v) {
                    if (\is_scalar($v) || $v === null || \is_array($v)) {
                        $out[$k] = $v;
                    } elseif ($v instanceof \Stringable) {
                        $out[$k] = (string) $v;
                    }
                }
            }

            return $out;
        }
    }

    class OrderRepository implements \Magento\Sales\Api\OrderRepositoryInterface
    {
        public function get($id)
        {
            $o = \Zx\Mg\Mg::$order;
            if ($o !== null && (string) $o->getId() === (string) $id) {
                return $o;
            }
            throw \Magento\Framework\Exception\NoSuchEntityException::singleField('orderId', $id);
        }

        public function save(\Magento\Sales\Api\Data\OrderInterface $entity)
        {
            return $entity;
        }

        public function getList($searchCriteria)
        {
            return new \Zx\Mg\Collection(\Zx\Mg\Mg::$order !== null ? [\Zx\Mg\Mg::$order] : []);
        }
    }

    class OrderFactory
    {
        public function create(array $data = [])
        {
            return \Zx\Mg\Mg::$order ?? new Order($data);
        }
    }
}

namespace Magento\Sales\Model\Order {
    use Magento\Framework\DataObject;

    class Item extends \Magento\Framework\Model\AbstractExtensibleModel implements \Magento\Sales\Api\Data\OrderItemInterface
    {
        protected $zxDataInterface = \Magento\Sales\Api\Data\OrderItemInterface::class;

        public function __construct(array $i = [], private ?\Magento\Sales\Model\Order $order = null)
        {
            parent::__construct($i);
        }

        public function getOrder()
        {
            return $this->order;
        }

        public function getProduct()
        {
            // the product as the order's quote has it (its attributes: the shop product's custom fields)
            foreach (\Zx\Mg\Mg::quote()->getAllItems() as $item) {
                if ($this->_data['product_id'] !== null && (string) $item->getProductId() === (string) $this->_data['product_id']) {
                    return $item->getProduct();
                }
            }

            return new \Magento\Catalog\Model\Product(['entity_id' => $this->_data['product_id'] ?? null, 'sku' => $this->_data['sku'] ?? null,
                'name' => $this->_data['name'] ?? null, 'price' => $this->_data['price'] ?? 0]);
        }

        public function getParentItem()
        {
            return null;
        }

        public function getChildrenItems()
        {
            return [];
        }
    }

    class Address extends DataObject implements \Magento\Sales\Api\Data\OrderAddressInterface
    {
        public function __construct(array $a = [], private ?\Magento\Sales\Model\Order $order = null)
        {
            parent::__construct(['address_type' => $a['address_type'] ?? 'billing', 'country_id' => $a['country'] ?? null, 'postcode' => $a['postcode'] ?? null,
                'city' => $a['city'] ?? null, 'region' => $a['region'] ?? null, 'street' => implode("\n", (array) ($a['street'] ?? [])),
                'firstname' => $a['firstname'] ?? null, 'lastname' => $a['lastname'] ?? null, 'company' => $a['company'] ?? null,
                'telephone' => $a['telephone'] ?? null, 'email' => $order?->getCustomerEmail()]);
        }

        public function getOrder()
        {
            return $this->order;
        }

        public function getStreet()
        {
            return explode("\n", (string) $this->_data['street']);
        }

        public function getName()
        {
            return trim($this->_data['firstname'] . ' ' . $this->_data['lastname']);
        }
    }

    class Payment extends DataObject implements \Magento\Sales\Api\Data\OrderPaymentInterface
    {
        public function __construct(array $p = [], private ?\Magento\Sales\Model\Order $order = null)
        {
            parent::__construct(['method' => $p['code'] ?? null, 'method_title' => $p['title'] ?? null, 'additional_information' => [],
                'amount_ordered' => $order?->getGrandTotal()]);
        }

        public function getOrder()
        {
            return $this->order;
        }

        public function getMethod()
        {
            return $this->_data['method'];
        }

        public function getMethodInstance()
        {
            return new \Magento\Payment\Model\Method\Adapter(['code' => $this->getMethod(), 'title' => $this->_data['method_title']]);
        }

        public function getAdditionalInformation($key = null)
        {
            return $key === null ? $this->_data['additional_information'] : ($this->_data['additional_information'][$key] ?? null);
        }

        public function setAdditionalInformation($key, $value = null)
        {
            if (\is_array($key)) {
                $this->_data['additional_information'] = $key;
            } else {
                $this->_data['additional_information'][$key] = $value;
            }

            return $this;
        }
    }
}

namespace Zx\Mg {
    /** A collection of Magento: the objects of the request, iterable and countable. */
    class Collection implements \IteratorAggregate, \Countable
    {
        public function __construct(protected array $items = [])
        {
        }

        public function getIterator(): \Iterator
        {
            return new \ArrayIterator($this->items);
        }

        public function count(): int
        {
            return \count($this->items);
        }

        public function getItems()
        {
            return $this->items;
        }

        public function getFirstItem()
        {
            return $this->items[array_key_first($this->items)] ?? new \Magento\Framework\DataObject();
        }

        public function getLastItem()
        {
            return $this->items[array_key_last($this->items)] ?? new \Magento\Framework\DataObject();
        }

        public function getSize()
        {
            return \count($this->items);
        }

        public function getTotalCount()
        {
            return \count($this->items);
        }

        public function addFieldToFilter($field, $condition = null)
        {
            return $this;
        }

        public function addAttributeToFilter($attribute, $condition = null)
        {
            return $this;
        }

        public function addAttributeToSelect($attribute)
        {
            return $this;
        }

        public function setPageSize($size)
        {
            return $this;
        }

        public function setOrder($field, $direction = 'DESC')
        {
            return $this;
        }

        public function getColumnValues($column)
        {
            return array_map(static fn ($i) => $i->getData($column), $this->items);
        }

        public function walk($callback, array $args = [])
        {
            foreach ($this->items as $i) {
                \is_string($callback) ? $i->$callback(...$args) : $callback($i, ...$args);
            }

            return $this;
        }
    }

    /**
     * Magento's totals over the shop's cart: the core totals (subtotal, shipping, tax, discount) as the shop
     * calculated them, then the module's collectors of sales.xml in their order, then the grand total.
     */
    final class Totals
    {
        public static ?\Magento\Quote\Model\Quote\Address\Total $last = null;

        public const CORE = ['subtotal', 'shipping', 'tax', 'discount', 'grand_total', 'weee', 'weee_tax', 'msrp', 'freeshipping'];

        /** @return list<array{code: string, title: string, amount: float, base: float, tax: float}> what each collector of the module added */
        public static function collect(): array
        {
            $quote = Mg::quote();
            $events = Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class);
            $address = $quote->isVirtual() ? $quote->getBillingAddress() : $quote->getShippingAddress();
            $t = Mg::$request['totals'] ?? [];
            $total = new \Magento\Quote\Model\Quote\Address\Total();
            foreach (['subtotal' => 'subtotal', 'shipping' => 'shipping', 'tax' => 'tax', 'discount' => 'discount'] as $code => $k) {
                $total->setTotalAmount($code, (float) ($t[$k] ?? 0));
                $total->setBaseTotalAmount($code, (float) ($t[$k] ?? 0));
            }
            $total->setSubtotalInclTax((float) ($t['subtotalInclTax'] ?? $t['subtotal'] ?? 0));
            $total->setShippingInclTax((float) ($t['shippingInclTax'] ?? $t['shipping'] ?? 0));
            $total->setGrandTotal((float) ($t['grand'] ?? 0));
            $total->setBaseGrandTotal((float) ($t['grand'] ?? 0));
            $shipping = new \Magento\Quote\Model\Shipping(['address' => $address, 'method' => $address->getShippingMethod()]);
            $assignment = new \Magento\Quote\Model\ShippingAssignment(['shipping' => $shipping, 'items' => array_values(array_filter($quote->getAllVisibleItems(), static fn ($i) => !$i->getIsVirtual()))]);
            self::$last = $total;
            $events->dispatch('sales_quote_collect_totals_before', ['quote' => $quote]);
            $events->dispatch('sales_quote_address_collect_totals_before', ['quote' => $quote, 'shipping_assignment' => $assignment, 'total' => $total]);
            $collectors = (array) (Mg::$conf['totals'] ?? []);
            usort($collectors, static fn ($a, $b) => ((int) ($a['sort'] ?? 0)) <=> ((int) ($b['sort'] ?? 0)));
            $out = [];
            foreach ($collectors as $c) {
                $before = $total->getAllTotalAmounts();
                try {
                    $collector = Mg::$om->get($c['instance']);
                    $collector->setCode($c['code']);
                    $collector->collect($quote, $assignment, $total);
                } catch (\Zx\Mg\Unsupported $e) {
                    // the collector needs what the runtime does not have: it is left out, the others run (noted)
                    Mg::note('collector not run', $c['code'] . ': ' . $e->getMessage());
                    continue;
                }
                $after = $total->getAllTotalAmounts();
                $titles = [];
                try {
                    foreach ((array) $collector->fetch($quote, $total) as $line) {
                        $line = \is_array($line) ? $line : (array) $line;
                        if (isset($line['code'], $line['title'])) {
                            $titles[(string) $line['code']] = (string) $line['title'];
                        }
                    }
                } catch (\Throwable $e) {
                    Mg::note('fetch()', \get_class($collector) . ': ' . $e->getMessage());
                }
                $label = $titles[$c['code']] ?? (method_exists($collector, 'getLabel') ? (string) $collector->getLabel() : '');
                // every amount the collector set or changed is a line: its own code, the codes of its fees, a change of the core totals
                $changed = [];
                foreach ($after as $code => $amount) {
                    if (\in_array($code, ['tax', 'grand_total', 'subtotal_incl_tax', 'shipping_incl_tax', 'weee_tax'], true)) {
                        continue;
                    }
                    $delta = (float) $amount - (float) ($before[$code] ?? 0);
                    if ($code === $c['code'] || abs($delta) > 0.000001) {
                        $changed[$code] = \in_array($code, ['subtotal', 'shipping', 'discount'], true) ? $delta : (float) $amount;
                    }
                }
                $tax = round((float) ($after['tax'] ?? 0) - (float) ($before['tax'] ?? 0), 4);
                $sum = array_sum(array_map('abs', $changed));
                foreach ($changed as $code => $amount) {
                    $core = \in_array($code, ['subtotal', 'shipping', 'discount'], true);
                    $out[] = ['code' => $core ? $c['code'] . '_' . $code : $code, 'title' => $titles[$code] ?? ($label !== '' ? $label : $c['code']),
                        'amount' => $amount, 'base' => $core ? $amount : (float) ($total->getBaseTotalAmount($code) ?? $amount),
                        'tax' => $sum > 0 ? round($tax * abs($amount) / $sum, 4) : 0.0, 'collector' => $c['code']];
                }
            }
            $grand = 0.0;
            foreach ($total->getAllTotalAmounts() as $code => $amount) {
                $grand += \in_array($code, ['grand_total', 'subtotal_incl_tax', 'shipping_incl_tax'], true) ? 0 : (float) $amount;
            }
            $total->setGrandTotal($grand);
            $total->setBaseGrandTotal($grand);
            $quote->setGrandTotal($grand);
            $quote->setBaseGrandTotal($grand);
            $address->setGrandTotal($grand);
            $events->dispatch('sales_quote_address_collect_totals_after', ['quote' => $quote, 'shipping_assignment' => $assignment, 'total' => $total]);
            $events->dispatch('sales_quote_collect_totals_after', ['quote' => $quote]);

            return $out;
        }

        /**
         * The rates a plugin on Magento's rate result leaves, by code: null if no plugin touched them.
         *
         * @return list<string>|null
         */
        public static function shippingRates(): ?array
        {
            $result = Mg::$om->create(\Magento\Shipping\Model\Rate\Result::class);
            if (\get_class($result) === \Magento\Shipping\Model\Rate\Result::class) {
                return null;
            }
            foreach (Mg::quote()->getShippingAddress()->getAllShippingRates() as $r) {
                $m = new \Magento\Quote\Model\Quote\Address\RateResult\Method($r->getData());
                $result->append($m);
            }

            return array_map(static fn ($r) => (string) $r->getCarrier() . '_' . (string) $r->getMethod(), array_values(array_filter((array) $result->getAllRates(), static fn ($r) => $r->getIsActive() !== false)));
        }

        /** @return list<string>|null the payment methods a plugin on MethodList leaves, by code: null if none touched them */
        public static function paymentMethods(): ?array
        {
            $list = Mg::$om->get(\Magento\Payment\Model\MethodList::class);
            $observed = !empty(Mg::$conf['events']['payment_method_is_active']);
            if (\get_class($list) === \Magento\Payment\Model\MethodList::class && !$observed) {
                return null;
            }
            $quote = Mg::quote();
            $left = [];
            foreach ((array) $list->getAvailableMethods($quote) as $m) {
                if ($observed) {
                    // Magento asks its observers of payment_method_is_active for each method (Payment\Model\Method\Adapter::isAvailable)
                    $result = new \Magento\Framework\DataObject(['is_available' => true]);
                    Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class)->dispatch('payment_method_is_active', ['result' => $result, 'method_instance' => $m, 'quote' => $quote]);
                    if (!$result->getData('is_available')) {
                        continue;
                    }
                }
                $left[] = (string) $m->getCode();
            }

            return $left;
        }
    }
}

namespace Magento\Config\Model\ResourceModel\Config\Data {
    /** Rows of core_config_data: the configuration, as the module reads it (a path filter answers that path's value). */
    class Collection extends \Zx\Mg\Collection
    {
        private array $filters = [];

        public function __construct(...$a)
        {
            parent::__construct([]);
        }

        public function addFieldToFilter($field, $condition = null)
        {
            $this->filters[(string) $field] = \is_array($condition) ? ($condition['eq'] ?? $condition['like'] ?? reset($condition)) : $condition;
            $this->items = [];
            if (isset($this->filters['path'])) {
                $v = \Zx\Mg\Mg::value((string) $this->filters['path']);
                if ($v !== null) {
                    $this->items[] = new \Magento\Framework\App\Config\Value(['path' => $this->filters['path'], 'value' => $v, 'scope' => 'default', 'scope_id' => 0]);
                }
            }

            return $this;
        }
    }
}

namespace Magento\SalesRule\Model {
    /**
     * A cart price rule of Magento, as modules use it for their own conditions: setConditionsSerialized()
     * with the condition tree of Magento's rule editor, validate() on a quote address (Zx\Mg\Conditions).
     */
    class Rule extends \Magento\Framework\Model\AbstractModel
    {
        public function setConditionsSerialized($conditions)
        {
            return $this->setData('conditions_serialized', $conditions);
        }

        public function getConditionsSerialized()
        {
            return $this->getData('conditions_serialized');
        }

        public function getConditions()
        {
            return new \Zx\Mg\Conditions(\Zx\Mg\Conditions::decode($this->getData('conditions_serialized')));
        }

        public function validate(\Magento\Framework\DataObject $object)
        {
            return $this->getConditions()->validate($object);
        }

        public function getIsActive()
        {
            return $this->getData('is_active') ?? 1;
        }
    }
}

namespace Zx\Mg {
    /**
     * The conditions of Magento's rule editor (combine, address, product found, product subselect) on the
     * quote's address and items. A condition of a type it does not know is false, and noted.
     */
    final class Conditions
    {
        public function __construct(private array $tree)
        {
        }

        public static function decode(mixed $serialized): array
        {
            if (\is_array($serialized)) {
                return $serialized;
            }
            if (!\is_string($serialized) || trim($serialized) === '') {
                return [];
            }
            $d = json_decode($serialized, true);
            if (!\is_array($d)) {
                $d = @unserialize($serialized, ['allowed_classes' => false]);
            }

            return \is_array($d) ? $d : [];
        }

        public function validate(\Magento\Framework\DataObject $object): bool
        {
            return $this->tree === [] || self::check($this->tree, $object);
        }

        public function asArray(): array
        {
            return $this->tree;
        }

        private static function check(array $c, \Magento\Framework\DataObject $o): bool
        {
            $type = (string) ($c['type'] ?? '');
            $kids = (array) ($c['conditions'] ?? []);
            if (str_ends_with($type, 'Product\\Found')) {
                $found = false;
                foreach (self::items($o) as $item) {
                    if (self::all($c, $kids, $item)) {
                        $found = true;
                        break;
                    }
                }

                return $found === (bool) ($c['value'] ?? true);
            }
            if (str_ends_with($type, 'Product\\Subselect')) {
                $sum = 0.0;
                foreach (self::items($o) as $item) {
                    if (self::all(['aggregator' => $c['aggregator'] ?? 'all', 'value' => '1'], $kids, $item)) {
                        $sum += (float) (($c['attribute'] ?? 'qty') === 'qty' ? $item->getQty() : $item->getData('base_row_total') ?? $item->getRowTotal());
                    }
                }

                return self::compare($sum, (string) ($c['operator'] ?? '=='), $c['value'] ?? 0);
            }
            if (isset($c['aggregator']) || str_ends_with($type, 'Combine')) {
                return self::all($c, $kids, $o);
            }
            if (isset($c['attribute'])) {
                return self::compare(self::value($o, (string) $c['attribute']), (string) ($c['operator'] ?? '=='), $c['value'] ?? null);
            }
            Mg::note('condition', $type);

            return false;
        }

        private static function all(array $c, array $kids, \Magento\Framework\DataObject $o): bool
        {
            if ($kids === []) {
                return true;
            }
            $want = (bool) ($c['value'] ?? true);
            $any = ($c['aggregator'] ?? 'all') === 'any';
            foreach ($kids as $k) {
                $ok = self::check((array) $k, $o) === $want;
                if ($any && $ok) {
                    return true;
                }
                if (!$any && !$ok) {
                    return false;
                }
            }

            return !$any;
        }

        /** @return list<\Magento\Framework\DataObject> */
        private static function items(\Magento\Framework\DataObject $o): array
        {
            if (method_exists($o, 'getAllVisibleItems')) {
                return (array) $o->getAllVisibleItems();
            }
            if ($o->getQuote() !== null) {
                return (array) $o->getQuote()->getAllVisibleItems();
            }

            return Mg::quote()->getAllVisibleItems();
        }

        private static function value(\Magento\Framework\DataObject $o, string $attribute): mixed
        {
            $quote = Mg::quote();
            $r = Mg::$request;

            return match ($attribute) {
                'payment_method' => $r['payment']['code'] ?? null,
                'shipping_method' => $r['shippingMethod']['code'] ?? null,
                'total_qty' => $o->getData('total_qty') ?? array_sum(array_map(static fn ($i) => (float) $i->getQty(), $quote->getAllVisibleItems())),
                'quote_item_qty' => $o->getQty(),
                'quote_item_price' => $o->getPrice(),
                'quote_item_row_total' => $o->getData('base_row_total') ?? $o->getRowTotal(),
                'sku' => $o->getSku() ?? ($o->getProduct() !== null ? $o->getProduct()->getSku() : null),
                'category_ids' => $o->getProduct() !== null ? $o->getProduct()->getCategoryIds() : null,
                default => $o->getData($attribute) ?? ($o->getProduct() !== null && method_exists($o, 'getProduct') ? $o->getProduct()->getData($attribute) : null),
            };
        }

        private static function compare(mixed $actual, string $op, mixed $expected): bool
        {
            $list = static fn ($v) => \is_array($v) ? array_map('strval', $v) : array_filter(array_map('trim', explode(',', (string) $v)), static fn ($x) => $x !== '');
            $num = is_numeric($actual) && is_numeric($expected);

            return match ($op) {
                '==' => \is_array($actual) ? \in_array((string) $expected, array_map('strval', $actual), true) : ($num ? (float) $actual == (float) $expected : (string) $actual === (string) $expected),
                '!=' => !self::compare($actual, '==', $expected),
                '>=' => (float) $actual >= (float) $expected,
                '<=' => (float) $actual <= (float) $expected,
                '>' => (float) $actual > (float) $expected,
                '<' => (float) $actual < (float) $expected,
                '{}' => \is_array($actual) ? array_intersect(array_map('strval', $actual), $list($expected)) !== [] : str_contains((string) $actual, (string) $expected),
                '!{}' => !self::compare($actual, '{}', $expected),
                '()' => array_intersect(\is_array($actual) ? array_map('strval', $actual) : [(string) $actual], $list($expected)) !== [],
                '!()' => !self::compare($actual, '()', $expected),
                default => false,
            };
        }
    }
}
