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
        public const KEY_ITEM_ID = 'item_id';
        public const KEY_SKU = 'sku';
        public const KEY_QTY = 'qty';
        public const KEY_NAME = 'name';
        public const KEY_PRICE = 'price';
        public const KEY_PRODUCT_TYPE = 'product_type';
        public const KEY_QUOTE_ID = 'quote_id';
        public const KEY_PRODUCT_OPTION = 'product_option';
        public const KEY_EXTENSION_ATTRIBUTES = 'extension_attributes';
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
        public function get($cartId);

        public function getList($cartId);

        public function set($cartId, \Magento\Quote\Api\Data\PaymentInterface $method);
    }

    interface ShippingMethodManagementInterface
    {
    }

    interface BillingAddressManagementInterface
    {
        public function assign($cartId, \Magento\Quote\Api\Data\AddressInterface $address, $useForShipping = false);

        public function get($cartId);
    }
}

namespace Magento\Quote\Model {
    use Magento\Framework\DataObject;

    interface ShippingAddressManagementInterface
    {
        public function assign($cartId, \Magento\Quote\Api\Data\AddressInterface $address);

        public function get($cartId);
    }

    /**
     * Magento's checkout services that take the customer's addresses and payment method. The shop has taken
     * them already; here they accept what they are given, and a module's plugin on them may refuse it.
     */
    class ShippingAddressManagement implements ShippingAddressManagementInterface
    {
        public function assign($cartId, \Magento\Quote\Api\Data\AddressInterface $address)
        {
            return $address->getId();
        }

        public function get($cartId)
        {
            return \Zx\Mg\Mg::quote()->getShippingAddress();
        }
    }

    class BillingAddressManagement implements \Magento\Quote\Api\BillingAddressManagementInterface
    {
        public function assign($cartId, \Magento\Quote\Api\Data\AddressInterface $address, $useForShipping = false)
        {
            return $address->getId();
        }

        public function get($cartId)
        {
            return \Zx\Mg\Mg::quote()->getBillingAddress();
        }
    }

    class PaymentMethodManagement implements \Magento\Quote\Api\PaymentMethodManagementInterface
    {
        public function get($cartId)
        {
            return \Zx\Mg\Mg::quote()->getPayment();
        }

        /** The payment methods the checkout offers: the shop's of the request. */
        public function getList($cartId)
        {
            return (new \Magento\Payment\Model\MethodList())->getAvailableMethods(\Zx\Mg\Mg::quote());
        }

        public function set($cartId, \Magento\Quote\Api\Data\PaymentInterface $method)
        {
            return \Zx\Mg\Mg::quote()->getPayment()->getId();
        }
    }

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

        /** @return list<Quote\Item> every item, a deleted one too (Magento's item collection) */
        private function itemList(): array
        {
            if ($this->items === null) {
                $this->items = [];
                foreach ((array) (\Zx\Mg\Mg::$request['items'] ?? []) as $i) {
                    $this->items[] = new Quote\Item($i, $this);
                }
            }

            return $this->items;
        }

        /** @return list<Quote\Item> */
        public function getAllItems()
        {
            return array_values(array_filter($this->itemList(), static fn ($i) => !$i->isDeleted()));
        }

        public function getAllVisibleItems()
        {
            return array_values(array_filter($this->getAllItems(), static fn ($i) => !$i->getParentItemId()));
        }

        public function getItems()
        {
            return $this->getAllVisibleItems();
        }

        /** Magento keeps the items it loaded; a module that sets them (a gift removed) leaves the others. */
        public function setItems($items)
        {
            $keep = [];
            foreach ((array) $items as $i) {
                $keep[spl_object_id($i)] = true;
            }
            foreach ($this->itemList() as $i) {
                if (!isset($keep[spl_object_id($i)]) && !$i->getParentItemId()) {
                    $i->isDeleted(true);
                }
            }

            return $this;
        }

        public function getItemsCollection($useCache = true)
        {
            return new \Zx\Mg\Collection($this->itemList());
        }

        /**
         * A product added to the cart (a gift of a sales rule): an item of the quote from then on; the bridge
         * adds it to the shop's cart (Zx\Mg\Port: a line with `gift`).
         */
        public function addProduct(\Magento\Catalog\Model\Product $product, $request = null, $processMode = null)
        {
            $qty = is_numeric($request) ? (float) $request : (float) (($request instanceof \Magento\Framework\DataObject ? $request->getQty() : null) ?? 1);
            $item = new Quote\Item(['id' => 'zx-added-' . (\count($this->itemList()) + 1), 'productId' => $product->getId(), 'sku' => $product->getSku(),
                'name' => $product->getName() ?? $product->getSku(), 'qty' => $qty, 'price' => $product->getFinalPrice(), 'type' => $product->getTypeId()], $this, $product);
            foreach ($product->getCustomOptions() as $code => $option) {
                $item->addOption(['code' => $code, 'value' => $option->getValue()]);
            }
            if (($type = $product->getCustomOption('product_type')) !== null) {
                $item->setProductType($type->getValue());
            }
            $item->setData('zx_added', true);
            $this->itemList();
            $this->items[] = $item;

            return $item;
        }

        public function removeItem($itemId)
        {
            foreach ($this->itemList() as $i) {
                if ((string) $i->getId() === (string) $itemId) {
                    $i->isDeleted(true);
                }
            }

            return $this;
        }

        public function deleteItem($item)
        {
            $item->isDeleted(true);

            return $this;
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
    class Option extends \Magento\Framework\Model\AbstractModel
    {
        private bool $deleted = false;

        public function setItem($item)
        {
            return $this->setData('item', $item);
        }

        public function isDeleted($isDeleted = null)
        {
            if ($isDeleted !== null) {
                $this->deleted = (bool) $isDeleted;
            }

            return $this->deleted;
        }
    }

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

        /** @var array<string, Item\Option> */
        private array $options = [];

        private bool $deleted = false;

        public function __construct(array $i = [], private ?\Magento\Quote\Model\Quote $quote = null, ?\Magento\Catalog\Model\Product $product = null)
        {
            $this->product = $product;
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
            if ($isDeleted !== null) {
                $this->deleted = (bool) $isDeleted;
            }

            return $this->deleted;
        }

        public function getOptionByCode($code)
        {
            return $this->options[$code] ?? null;
        }

        public function getOptions()
        {
            return array_values($this->options);
        }

        public function addOption($option)
        {
            $option = $option instanceof Item\Option ? $option : new Item\Option(\is_array($option) ? $option : $option->getData());
            $this->options[(string) $option->getCode()] = $option->setItem($this);

            return $this;
        }

        public function removeOption($code)
        {
            unset($this->options[$code]);

            return $this;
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
            $v = \Zx\Mg\Mg::value('tax/calculation/apply_after_discount');

            return $v === null || $v === '' ? true : (bool) (int) $v;
        }

        public function discountTax($store = null)
        {
            return (bool) (int) (\Zx\Mg\Mg::value('tax/calculation/discount_tax') ?? 0);
        }

        public function getAlgorithm($store = null)
        {
            return 'TOTAL_BASE_CALCULATION';
        }

        public function crossBorderTradeEnabled($store = null)
        {
            return false;
        }

        public function needPriceConversion($store = null)
        {
            return false;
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
            $collectors = array_values(array_filter((array) (Mg::$conf['totals'] ?? []), static fn ($c) => Mg::takesPart($c['module'] ?? null)));
            usort($collectors, static fn ($a, $b) => ((int) ($a['sort'] ?? 0)) <=> ((int) ($b['sort'] ?? 0)));
            // Magento's discount total (sort order 300), before the modules' own: the cart price rules
            $out = \Zx\Mg\SalesRules::apply($quote, $address, $total);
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
                } catch (\Throwable $e) {
                    // a collector that fails is left out the same way; in Magento it would stop the checkout
                    Mg::note('collector failed', $c['code'] . ': ' . $e::class . ': ' . $e->getMessage());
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
                if ($changed === [] && abs($tax) > 0.000001) {
                    // a tax collector of its own amounts (CommonTaxCollector's way): the tax goes to the lines it was
                    // computed for, which Magento keeps as <code>_tax_amount on the total
                    foreach ($out as $i => $line) {
                        $own = (float) ($total->getData($line['code'] . '_tax_amount') ?? 0);
                        if (abs($own) > 0.000001 && empty($line['goods'])) {
                            $out[$i]['tax'] = round((float) ($line['tax'] ?? 0) + $own, 4);
                            $tax = round($tax - $own, 4);
                        }
                    }
                }
                $sum = array_sum(array_map('abs', $changed));
                foreach ($changed as $code => $amount) {
                    $core = \in_array($code, ['subtotal', 'shipping', 'discount'], true);
                    $out[] = ['code' => $core ? $c['code'] . '_' . $code : $code, 'title' => $titles[$code] ?? ($label !== '' ? $label : $c['code']),
                        'amount' => $amount, 'base' => $core ? $amount : (float) ($total->getBaseTotalAmount($code) ?? $amount),
                        'tax' => $sum > 0 ? round($tax * abs($amount) / $sum, 4) : 0.0, 'collector' => $c['code'], 'module' => $c['module'] ?? null];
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
            $observed = array_filter((array) (Mg::$conf['events']['payment_method_is_active'] ?? []), static fn ($o) => Mg::takesPart($o['module'] ?? null)) !== [];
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

        public function getId()
        {
            return $this->getData('rule_id') ?? $this->getData('id');
        }

        public function getStoreLabel($store = null)
        {
            return $this->getData('store_label') ?? $this->getData('label');
        }

        public const COUPON_TYPE_NO_COUPON = 1;
        public const COUPON_TYPE_SPECIFIC = 2;
        public const COUPON_TYPE_AUTO = 3;

        public function getRuleId()
        {
            return $this->getId();
        }

        public function getCouponType()
        {
            return $this->getData('coupon_type') ?? (($this->getData('coupon_code') ?? '') !== '' ? self::COUPON_TYPE_SPECIFIC : self::COUPON_TYPE_NO_COUPON);
        }

        /** The rule's actions: which items (or other objects) it applies to; none means all. */
        public function getActions()
        {
            return new \Zx\Mg\Conditions(\Zx\Mg\Conditions::decode($this->getData('actions_serialized')));
        }
    }

    /**
     * Magento's validator of cart price rules, as modules ask it: the rules that apply to an address (those of the
     * modules taking part, Zx\Mg\SalesRules), the coupons, the discount description. The discount itself is
     * applied by the runtime's totals (SalesRules::apply).
     */
    class Validator extends \Magento\Framework\DataObject
    {
        public function init($websiteId, $customerGroupId, $couponCode)
        {
            return $this->setCouponCode($couponCode);
        }

        public function getRules($address = null)
        {
            $quote = $address !== null && method_exists($address, 'getQuote') ? $address->getQuote() : null;

            return new \Magento\Framework\DataObject(['items' => $quote !== null && $address !== null ? \Zx\Mg\SalesRules::rules($quote, $address) : []]);
        }

        public function reset($address)
        {
            return $this;
        }

        public function getCouponCode()
        {
            return $this->getData('coupon_code') ?? ((\Zx\Mg\Mg::$request['coupons'] ?? [])[0] ?? null);
        }

        public function getCouponCodes()
        {
            return $this->getData('coupon_codes') ?? (array) (\Zx\Mg\Mg::$request['coupons'] ?? []);
        }

        public function canApplyRules($item)
        {
            return true;
        }

        public function process($item, $rule = null)
        {
            return $this;
        }

        public function prepareDescription($address, $separator = ', ')
        {
            $descriptions = array_filter((array) ($address->getDiscountDescriptionArray() ?? []), static fn ($d) => $d !== null && $d !== '');
            $address->setDiscountDescription($descriptions !== [] ? implode($separator, array_unique($descriptions)) : '');

            return $this;
        }
    }

    /** Magento's rule utility: whether a rule may run for an address, and merging lists of applied rule ids. */
    class Utility
    {
        public function canProcessRule($rule, $address)
        {
            return (bool) $rule->getIsActive() && $rule->validate($address);
        }

        public function mergeIds($a1, $a2, $asString = true)
        {
            $a = \is_array($a1) ? $a1 : array_filter(explode(',', (string) $a1), 'strlen');
            $b = \is_array($a2) ? $a2 : array_filter(explode(',', (string) $a2), 'strlen');
            $ids = array_values(array_unique(array_merge($a, $b)));

            return $asString ? implode(',', $ids) : $ids;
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

namespace Laminas\Validator {
    interface ValidatorInterface
    {
        public function isValid($value);

        public function getMessages();
    }
}

namespace Magento\SalesRule\Model\Rule\Action\Discount {
    interface DiscountInterface
    {
        public function calculate($rule, $item, $qty);

        public function fixQuantity($qty, $rule);
    }

    class Data
    {
        private float $amount;
        private float $baseAmount;
        private float $originalAmount;
        private float $baseOriginalAmount;

        public function __construct($amount = 0.0, $baseAmount = 0.0, $originalAmount = 0.0, $baseOriginalAmount = 0.0)
        {
            $this->amount = (float) $amount;
            $this->baseAmount = (float) $baseAmount;
            $this->originalAmount = (float) $originalAmount;
            $this->baseOriginalAmount = (float) $baseOriginalAmount;
        }

        public function setAmount($amount) { $this->amount = (float) $amount; return $this; }
        public function getAmount() { return $this->amount; }
        public function setBaseAmount($amount) { $this->baseAmount = (float) $amount; return $this; }
        public function getBaseAmount() { return $this->baseAmount; }
        public function setOriginalAmount($amount) { $this->originalAmount = (float) $amount; return $this; }
        public function getOriginalAmount() { return $this->originalAmount; }
        public function setBaseOriginalAmount($amount) { $this->baseOriginalAmount = (float) $amount; return $this; }
        public function getBaseOriginalAmount() { return $this->baseOriginalAmount; }
    }

    class DataFactory
    {
        public function create(array $data = [])
        {
            return new Data($data['amount'] ?? 0.0, $data['baseAmount'] ?? 0.0, $data['originalAmount'] ?? 0.0, $data['baseOriginalAmount'] ?? 0.0);
        }
    }

    /** Magento's own actions, as its calculators compute them for one item (by_percent, by_fixed, cart_fixed). */
    class ByPercent implements DiscountInterface
    {
        public function calculate($rule, $item, $qty)
        {
            $pct = min(100.0, (float) $rule->getDiscountAmount()) / 100;
            $amount = round((float) $item->getPrice() * (float) $qty * $pct, 4);

            return new Data($amount, $amount, $amount, $amount);
        }

        public function fixQuantity($qty, $rule)
        {
            $max = (float) $rule->getDiscountQty();

            return $max > 0 ? min((float) $qty, $max) : $qty;
        }
    }

    class ByFixed extends ByPercent
    {
        public function calculate($rule, $item, $qty)
        {
            $amount = round(min((float) $item->getPrice(), (float) $rule->getDiscountAmount()) * (float) $qty, 4);

            return new Data($amount, $amount, $amount, $amount);
        }
    }

    class CartFixed extends ByPercent
    {
        public function calculate($rule, $item, $qty)
        {
            // the rule's amount, shared among the items in proportion to their rows (Magento: CartFixed)
            $rows = (float) $rule->getData('zx_rows_total');
            $row = (float) $item->getPrice() * (float) $qty;
            $amount = $rows > 0 ? round(min($row, (float) $rule->getDiscountAmount() * $row / $rows), 4) : 0.0;

            return new Data($amount, $amount, $amount, $amount);
        }
    }
}

namespace Magento\SalesRule\Model\Rule\Action\Discount {
    class CalculatorFactory
    {
        public const BUILT_IN = ['by_percent' => ByPercent::class, 'by_fixed' => ByFixed::class, 'cart_fixed' => CartFixed::class];

        /** @param array<string, string> $discountRules the actions modules add (di.xml) */
        public function __construct(private array $discountRules = [])
        {
        }

        public function create($type)
        {
            $class = $this->discountRules[$type] ?? self::BUILT_IN[$type] ?? null;
            if ($class === null) {
                throw new \InvalidArgumentException(sprintf('There is no action %s: no module adds it.', $type));
            }

            return \Zx\Mg\Mg::$om->get($class);
        }

        /** @return list<string> */
        public function actions(): array
        {
            return array_keys($this->discountRules + self::BUILT_IN);
        }
    }
}

namespace Magento\SalesRule\Model\Validator {
    class Pool
    {
        /** @param array<string, array<string, object>> $validators by type ("discount"): the validators modules add */
        public function __construct(private array $validators = [])
        {
        }

        public function getValidators($type)
        {
            $out = [];
            foreach ((array) ($this->validators[$type] ?? []) as $v) {
                $out[] = \is_string($v) ? \Zx\Mg\Mg::$om->get($v) : $v;
            }

            return $out;
        }
    }
}

namespace Zx\Mg {
    /**
     * Magento's cart price rules, run as its discount total runs them (Magento\SalesRule\Model\Quote\Discount):
     * the rules are the merchant's (they live in Magento's database, here in each module's configuration,
     * mgSalesRules: a JSON list of salesrule rows), the actions are Magento's and the modules' (CalculatorFactory
     * of di.xml), the conditions Magento's rule editor's (Zx\Mg\Conditions). What a rule discounts is a line
     * of the module that carries the rule; a product a rule adds (a gift) is a line with `gift`.
     */
    final class SalesRules
    {
        public static bool $running = false;

        /** @var null|\Closure(): list<array> the rules of the modules that take part, each with zx_module */
        public static ?\Closure $source = null;

        /** @return list<array> lines of Totals::collect */
        public static function apply(\Magento\Quote\Model\Quote $quote, $address, $total): array
        {
            $rules = self::$source !== null ? (self::$source)() : [];
            if ($rules === []) {
                return [];
            }
            $factory = Mg::$om->get(\Magento\SalesRule\Model\Rule\Action\Discount\CalculatorFactory::class);
            $pool = Mg::$om->get(\Magento\SalesRule\Model\Validator\Pool::class);
            $events = Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class);
            $before = [];
            foreach ($quote->getAllItems() as $item) {
                $before[spl_object_id($item)] = true;
            }
            $out = [];
            self::$running = true;
            try {
                foreach (self::rules($quote, $address) as $rule) {
                    $module = $rule->getData('zx_module');
                    try {
                        $calculator = $factory->create((string) $rule->getSimpleAction());
                    } catch (\InvalidArgumentException $e) {
                        Mg::note('sales rule', $e->getMessage());
                        continue;
                    }
                    try {
                        self::one($rule, $calculator, $quote, $address, $total, $pool, $events, $module, $before, $out);
                    } catch (\Throwable $e) {
                        // a rule whose action fails is noted and left out; the other rules and the cart go on
                        Mg::note('sales rule', 'rule ' . ($rule->getId() ?? '?') . ' (' . $rule->getSimpleAction() . '): ' . $e::class . ': ' . $e->getMessage());
                        continue;
                    }
                    if ($rule->getStopRulesProcessing()) {
                        break;
                    }
                }
            } finally {
                self::$running = false;
            }

            return $out;
        }

        /** One rule that applies: its action on each item it takes, the discount line and what it added (gifts). */
        private static function one(\Magento\SalesRule\Model\Rule $rule, $calculator, \Magento\Quote\Model\Quote $quote, $address, $total, $pool, $events,
            ?string $module, array &$before, array &$out): void
        {
            $actions = new Conditions(Conditions::decode($rule->getData('actions_serialized')));
            $items = array_values(array_filter($quote->getAllVisibleItems(), static fn ($i) => isset($before[spl_object_id($i)]) && $actions->validate($i)));
            $rule->setData('zx_rows_total', array_sum(array_map(static fn ($i) => (float) $i->getPrice() * (float) $i->getQty(), $items)));
            $discount = 0.0;
            foreach ($items as $item) {
                foreach ($pool->getValidators('discount') as $v) {
                    if (!$v->isValid($item)) {
                        continue 2;
                    }
                }
                $qty = $calculator->fixQuantity($item->getTotalQty() ?: $item->getQty(), $rule);
                $data = $calculator->calculate($rule, $item, $qty);
                $events->dispatch('salesrule_validator_process', ['rule' => $rule, 'item' => $item, 'address' => $address, 'quote' => $quote, 'qty' => $qty, 'result' => $data]);
                $amount = max(0.0, min((float) $data->getAmount(), (float) $item->getPrice() * (float) $qty - (float) $item->getDiscountAmount()));
                $item->setDiscountAmount((float) $item->getDiscountAmount() + $amount);
                $item->setBaseDiscountAmount((float) $item->getBaseDiscountAmount() + $amount);
                $discount += $amount;
            }
            if ($discount > 0.00001) {
                $total->setTotalAmount('discount', (float) $total->getTotalAmount('discount') - $discount);
                $total->setBaseTotalAmount('discount', (float) $total->getBaseTotalAmount('discount') - $discount);
                $out[] = ['code' => 'salesrule_' . ($rule->getId() ?? \count($out) + 1), 'title' => self::label($rule), 'amount' => -round($discount, 4),
                    'base' => -round($discount, 4), 'tax' => 0.0, 'collector' => 'discount', 'module' => $module, 'goods' => true];
            }
            // what the rule added: its gifts, for the shop's cart
            foreach ($quote->getAllVisibleItems() as $item) {
                if (isset($before[spl_object_id($item)])) {
                    continue;
                }
                $before[spl_object_id($item)] = true;
                $out[] = ['code' => 'gift_' . strtolower(preg_replace('/[^A-Za-z0-9]+/', '-', (string) $item->getSku())), 'title' => (string) ($item->getName() ?: $item->getSku()),
                    'amount' => 0.0, 'base' => 0.0, 'tax' => 0.0, 'collector' => 'discount', 'module' => $module,
                    'gift' => ['sku' => (string) $item->getSku(), 'qty' => (float) $item->getQty(), 'rule' => $rule->getId()]];
            }
        }

        /**
         * The rules that apply to the address, in their order: active, their coupon given, the customer's group
         * among theirs, their conditions met.
         * @return list<\Magento\SalesRule\Model\Rule>
         */
        public static function rules(\Magento\Quote\Model\Quote $quote, $address): array
        {
            $rows = self::$source !== null ? (self::$source)() : [];
            usort($rows, static fn ($a, $b) => ((int) ($a['sort_order'] ?? 0)) <=> ((int) ($b['sort_order'] ?? 0)));
            $coupons = array_map('strtolower', array_filter(array_merge([(string) ($quote->getCouponCode() ?? '')], (array) (Mg::$request['coupons'] ?? []))));
            $group = (string) ($quote->getCustomerGroupId() ?? 0);
            $out = [];
            foreach ($rows as $row) {
                $rule = new \Magento\SalesRule\Model\Rule(self::row($row));
                if (!$rule->getIsActive()
                    || ($rule->getCouponCode() !== null && $rule->getCouponCode() !== '' && !\in_array(strtolower((string) $rule->getCouponCode()), $coupons, true))
                    || ((array) $rule->getCustomerGroupIds() !== [] && !\in_array($group, array_map('strval', (array) $rule->getCustomerGroupIds()), true))
                    || !$rule->validate($address)) {
                    continue;
                }
                $out[] = $rule;
            }

            return $out;
        }

        /** A rule as the merchant writes it: Magento's salesrule columns; conditions/actions as trees or serialized. */
        private static function row(array $r): array
        {
            $r['rule_id'] ??= $r['id'] ?? null;
            $r['simple_action'] ??= $r['action'] ?? 'by_percent';
            $r['is_active'] ??= 1;
            if (isset($r['conditions']) && !isset($r['conditions_serialized'])) {
                $r['conditions_serialized'] = $r['conditions'];
            }
            if (isset($r['actions']) && !isset($r['actions_serialized'])) {
                $r['actions_serialized'] = $r['actions'];
            }
            unset($r['conditions'], $r['actions']);

            return $r;
        }

        private static function label(\Magento\SalesRule\Model\Rule $rule): string
        {
            $label = $rule->getData('store_label') ?? $rule->getData('label') ?? $rule->getName();

            return (string) ($label ?: 'Discount');
        }
    }
}
