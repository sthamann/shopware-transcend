<?php declare(strict_types=1);

namespace Zx\Mg;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\CartPrice;
use Shopware\Core\Checkout\Order\OrderEntity;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\System\SalesChannel\SalesChannelContext;

/**
 * The shop's objects as Magento's request (Mg::$request): the cart and its context for a quote, the placed
 * order for an order. Only this file knows Shopware; the rest of the runtime knows the request.
 */
final class Shop
{
    /** @var array<string, array{at: int, payment: list<array>, shipping: list<array>}> methods of a sales channel, for five minutes */
    private static array $methods = [];

    /** @var array<string, array{at: int, fields: array<string, mixed>}> a product's custom fields, for five minutes */
    private static array $products = [];

    public static function cart(Cart $cart, SalesChannelContext $context, ?EntityRepository $payments, ?EntityRepository $shippings, ?EntityRepository $countries = null, ?EntityRepository $products = null): array
    {
        $gross = $context->getTaxState() === CartPrice::TAX_STATE_GROSS;
        if ($products !== null) {
            self::productFields(array_values(array_filter(array_map(
                static fn (LineItem $li) => $li->getType() === LineItem::PRODUCT_LINE_ITEM_TYPE ? $li->getReferencedId() : null,
                $cart->getLineItems()->getElements()))), $context->getContext(), $products);
        }
        $items = [];
        $subtotal = $subtotalIncl = $discount = $tax = 0.0;
        foreach ($cart->getLineItems() as $li) {
            $price = $li->getPrice();
            if ($price === null) {
                continue;
            }
            $total = $price->getTotalPrice();
            $itemTax = $price->getCalculatedTaxes()->getAmount();
            $net = $gross ? $total - $itemTax : $total;
            $incl = $gross ? $total : $total + $itemTax;
            if ($li->getType() === 'mg-total') {
                continue;
            }
            if (!$li->isGood()) {
                $discount += $net;
                $tax += $itemTax;
                continue;
            }
            $qty = max(1, $li->getQuantity());
            $rate = $price->getTaxRules()->first()?->getTaxRate() ?? 0.0;
            $items[] = [
                'id' => $li->getId(), 'productId' => $li->getReferencedId(), 'sku' => (string) ($li->getPayloadValue('productNumber') ?? $li->getReferencedId()),
                'name' => (string) $li->getLabel(), 'qty' => $qty, 'type' => self::type($li),
                'price' => round($net / $qty, 4), 'priceInclTax' => round($incl / $qty, 4), 'rowTotal' => $net, 'rowTotalInclTax' => $incl,
                'taxPercent' => $rate, 'taxAmount' => $itemTax, 'weight' => (float) ($li->getDeliveryInformation()?->getWeight() ?? 0),
                'freeShipping' => (bool) ($li->getDeliveryInformation()?->getFreeDelivery() ?? false),
                'virtual' => $li->getStates() !== [] && !\in_array('is-physical', $li->getStates(), true),
                'attributes' => self::attributes($li),
            ];
            $subtotal += $net;
            $subtotalIncl += $incl;
            $tax += $itemTax;
        }
        $delivery = $cart->getDeliveries()->first();
        $ship = $delivery?->getShippingCosts();
        $shipTax = $ship?->getCalculatedTaxes()->getAmount() ?? 0.0;
        $shipping = $ship !== null ? ($gross ? $ship->getTotalPrice() - $shipTax : $ship->getTotalPrice()) : 0.0;
        $shippingIncl = $ship !== null ? ($gross ? $ship->getTotalPrice() : $ship->getTotalPrice() + $shipTax) : 0.0;
        $request = self::context($context, $payments, $shippings, $countries);
        $request['quoteId'] = $cart->getToken();
        $request['items'] = $items;
        $request['totals'] = [
            'subtotal' => round($subtotal, 4), 'subtotalInclTax' => round($subtotalIncl, 4), 'discount' => round($discount, 4),
            'shipping' => round($shipping, 4), 'shippingInclTax' => round($shippingIncl, 4), 'tax' => round($tax + $shipTax, 4),
            'grand' => round($subtotalIncl + $discount + ($gross ? 0 : 0) + $shippingIncl, 4),
            'taxRate' => $subtotal > 0 ? round(($subtotalIncl - $subtotal) / $subtotal * 100, 4) : 0.0,
        ];
        $request['coupon'] = null;
        foreach ($cart->getLineItems()->filterType('promotion') as $promo) {
            $request['coupon'] = $promo->getReferencedId();
        }

        return $request;
    }

    /** A Magento order made from the quote, before it is placed: what sales_model_service_quote_submit_before gets. */
    public static function draftOrder(): \Magento\Sales\Model\Order
    {
        $r = Mg::$request;
        $q = Mg::quote();

        return new \Magento\Sales\Model\Order([
            'entity_id' => null, 'increment_id' => null, 'quote_id' => $q->getId(), 'store_id' => $q->getStoreId(),
            'customer_id' => $q->getCustomerId(), 'customer_email' => $q->getCustomerEmail(), 'customer_firstname' => $q->getCustomerFirstname(),
            'customer_lastname' => $q->getCustomerLastname(), 'customer_group_id' => $q->getCustomerGroupId(), 'customer_is_guest' => $q->getCustomerIsGuest(),
            'grand_total' => $r['totals']['grand'] ?? 0, 'base_grand_total' => $r['totals']['grand'] ?? 0, 'subtotal' => $r['totals']['subtotal'] ?? 0,
            'shipping_amount' => $r['totals']['shipping'] ?? 0, 'tax_amount' => $r['totals']['tax'] ?? 0, 'order_currency_code' => $r['store']['currency'] ?? 'EUR',
            'state' => 'new', 'status' => 'pending', 'shipping_method' => $r['shippingMethod']['code'] ?? null,
            'zx_items' => array_map(static fn ($i) => ['item_id' => $i['id'], 'product_id' => $i['productId'], 'sku' => $i['sku'], 'name' => $i['name'],
                'qty_ordered' => $i['qty'], 'price' => $i['price'], 'row_total' => $i['rowTotal'], 'price_incl_tax' => $i['priceInclTax'],
                'product_type' => $i['type'], 'weight' => $i['weight']], (array) ($r['items'] ?? [])),
            'zx_payment' => $r['payment'] ?? [], 'zx_shipping' => $r['shipping'] ?? [], 'zx_billing' => $r['billing'] ?? [],
        ]);
    }

    /** The placed order as Magento's order (and the request of its quote: its line items as the items). */
    public static function order(OrderEntity $order, ?EntityRepository $products = null, ?Context $context = null): array
    {
        if ($products !== null && $context !== null) {
            self::productFields(array_values(array_filter(array_map(static fn ($li) => $li->getProductId(), ($order->getLineItems() ?? [])->getElements()))), $context, $products);
        }
        $customer = $order->getOrderCustomer();
        $items = [];
        $quoteItems = [];
        $mg = [];
        foreach ($order->getLineItems() ?? [] as $li) {
            $price = $li->getPrice();
            $tax = $price?->getCalculatedTaxes()->getAmount() ?? 0.0;
            $gross = $order->getTaxStatus() !== CartPrice::TAX_STATE_NET;
            $total = $li->getTotalPrice();
            $net = $gross ? $total - $tax : $total;
            $qty = max(1, $li->getQuantity());
            $sku = (string) ($li->getPayload()['productNumber'] ?? ($li->getType() === 'mg-total' ? ($li->getPayload()['code'] ?? $li->getIdentifier()) : $li->getIdentifier()));
            $items[] = ['item_id' => $li->getId(), 'product_id' => $li->getProductId(), 'sku' => $sku, 'name' => $li->getLabel(), 'qty_ordered' => $qty,
                'price' => round($net / $qty, 4), 'row_total' => $net, 'price_incl_tax' => round(($gross ? $total : $total + $tax) / $qty, 4),
                'row_total_incl_tax' => $gross ? $total : $total + $tax, 'tax_amount' => $tax, 'product_type' => $li->getType() === 'product' ? 'simple' : (string) $li->getType()];
            if ($li->getType() === 'mg-total') {
                $mg[$sku] = ($mg[$sku] ?? 0.0) + $net;
            }
            if ($li->getGood()) {
                $quoteItems[] = ['id' => $li->getId(), 'productId' => $li->getProductId(), 'sku' => $sku, 'name' => $li->getLabel(), 'qty' => $qty,
                    'price' => round($net / $qty, 4), 'priceInclTax' => round(($gross ? $total : $total + $tax) / $qty, 4), 'rowTotal' => $net,
                    'rowTotalInclTax' => $gross ? $total : $total + $tax, 'taxAmount' => $tax, 'type' => 'simple',
                    'attributes' => array_filter((array) ($li->getPayload()['customFields'] ?? []) + (array) (self::$products[(string) $li->getProductId()]['fields'] ?? []), 'is_scalar')];
            }
        }
        $payment = $order->getTransactions()?->last()?->getPaymentMethod();
        $delivery = $order->getDeliveries()?->first();
        $address = $delivery?->getShippingOrderAddress();
        $billing = $order->getBillingAddress() ?? $order->getAddresses()?->get((string) $order->getBillingAddressId());
        $paid = $payment !== null ? ['id' => $payment->getId(), 'code' => self::paymentCode($payment->getTechnicalName(), $payment->getId()), 'title' => (string) ($payment->getTranslation('name') ?? $payment->getName())] : [];
        $shippingMethod = $delivery?->getShippingMethod();
        $request = [
            'store' => ['id' => $order->getSalesChannelId(), 'code' => 'default', 'currency' => $order->getCurrency()?->getIsoCode() ?? 'EUR',
                'symbol' => $order->getCurrency()?->getSymbol() ?? '', 'decimals' => $order->getItemRounding()?->getDecimals() ?? 2,
                'locale' => str_replace('-', '_', (string) ($order->getLanguage()?->getLocale()?->getCode() ?? 'en-GB'))],
            'customer' => ['id' => $customer?->getCustomerId(), 'email' => $customer?->getEmail(), 'firstname' => $customer?->getFirstName(),
                'lastname' => $customer?->getLastName(), 'loggedIn' => $customer?->getCustomer() !== null ? !$customer->getCustomer()->getGuest() : $customer?->getCustomerId() !== null,
                'group' => $customer?->getCustomer() === null || $customer->getCustomer()->getGuest() ? '0' : (string) $customer->getCustomer()->getGroupId()],
            'taxState' => $order->getTaxStatus() === CartPrice::TAX_STATE_NET ? 'net' : 'gross',
            'payment' => $paid,
            'shippingMethod' => $shippingMethod !== null ? self::shippingCode($shippingMethod->getTechnicalName(), (string) ($shippingMethod->getTranslation('name') ?? $shippingMethod->getName()), $shippingMethod->getId()) : [],
            'shipping' => self::address($address),
            'billing' => self::address($billing),
            'items' => $quoteItems,
            'totals' => ['subtotal' => $order->getPositionPrice() - ($order->getTaxStatus() === CartPrice::TAX_STATE_NET ? 0 : 0), 'grand' => $order->getAmountTotal(),
                'shipping' => $order->getShippingTotal(), 'tax' => $order->getAmountTotal() - $order->getAmountNet(), 'mg' => $mg],
        ];
        $request['order'] = [
            'entity_id' => $order->getId(), 'increment_id' => $order->getOrderNumber(), 'quote_id' => null, 'store_id' => $order->getSalesChannelId(),
            'customer_id' => $customer?->getCustomerId(), 'customer_email' => $customer?->getEmail(), 'customer_firstname' => $customer?->getFirstName(),
            'customer_lastname' => $customer?->getLastName(), 'customer_group_id' => $request['customer']['group'], 'customer_is_guest' => $request['customer']['loggedIn'] ? 0 : 1,
            'grand_total' => $order->getAmountTotal(), 'base_grand_total' => $order->getAmountTotal(), 'subtotal' => $order->getPositionPrice(),
            'shipping_amount' => $order->getShippingTotal(), 'tax_amount' => $order->getAmountTotal() - $order->getAmountNet(), 'total_qty_ordered' => array_sum(array_column($items, 'qty_ordered')),
            'order_currency_code' => $request['store']['currency'], 'base_currency_code' => $request['store']['currency'], 'state' => 'new', 'status' => 'pending',
            'created_at' => $order->getCreatedAt()?->format('Y-m-d H:i:s'), 'shipping_method' => $request['shippingMethod']['code'] ?? null,
            'shipping_description' => $request['shippingMethod']['title'] ?? null, 'customer_note' => $order->getCustomerComment(),
            'zx_items' => $items, 'zx_payment' => $paid, 'zx_shipping' => $request['shipping'], 'zx_billing' => $request['billing'],
        ];

        return $request;
    }

    private static function context(SalesChannelContext $context, ?EntityRepository $payments, ?EntityRepository $shippings, ?EntityRepository $countries = null): array
    {
        $customer = $context->getCustomer();
        $locale = str_replace('-', '_', $context->getLanguageInfo()->localeCode);
        $payment = $context->getPaymentMethod();
        $shippingMethod = $context->getShippingMethod();
        $location = $context->getShippingLocation();
        $shipping = $customer?->getActiveShippingAddress();
        $billing = $customer?->getActiveBillingAddress();
        $request = [
            'store' => ['id' => $context->getSalesChannelId(), 'code' => 'default', 'name' => (string) ($context->getSalesChannel()->getTranslation('name') ?? $context->getSalesChannel()->getName()),
                'currency' => $context->getCurrency()->getIsoCode(), 'symbol' => $context->getCurrency()->getSymbol(), 'rate' => 1.0,
                'decimals' => $context->getItemRounding()->getDecimals(), 'locale' => $locale, 'country' => $location->getCountry()->getIso(),
                'url' => (string) ($context->getSalesChannel()->getDomains()?->first()?->getUrl() ?? '')],
            'customer' => ['id' => $customer?->getId(), 'email' => $customer?->getEmail(), 'firstname' => $customer?->getFirstName(), 'lastname' => $customer?->getLastName(),
                'loggedIn' => $customer !== null && !$customer->getGuest(), 'group' => self::group($context),
                'groupId' => $context->getCurrentCustomerGroup()->getId(), 'groupName' => (string) ($context->getCurrentCustomerGroup()->getTranslation('name') ?? ''),
                'attributes' => (array) ($customer?->getCustomFields() ?? [])],
            'taxState' => $context->getTaxState() === CartPrice::TAX_STATE_NET ? 'net' : 'gross',
            'payment' => ['id' => $payment->getId(), 'code' => self::paymentCode($payment->getTechnicalName(), $payment->getId()), 'title' => (string) ($payment->getTranslation('name') ?? $payment->getName())],
            'shippingMethod' => self::shippingCode($shippingMethod->getTechnicalName(), (string) ($shippingMethod->getTranslation('name') ?? $shippingMethod->getName()), $shippingMethod->getId()),
            'shipping' => $shipping !== null ? self::address($shipping) : ['country' => $location->getCountry()->getIso(), 'regionCode' => $location->getState()?->getShortCode()],
            'billing' => $billing !== null ? self::address($billing) : null,
        ];
        // Magento's customer groups: 0 not logged in, 1 the sales channel's default group, any other group by its id
        $request['groupCodes'] = [$context->getSalesChannel()->getCustomerGroupId() => '1'];
        if ($countries !== null) {
            $request['countryCodes'] = self::countries($context, $countries);
        }
        if ($payments !== null && $shippings !== null) {
            $m = self::methods($context, $payments, $shippings);
            $request['paymentMethods'] = $m['payment'];
            $request['shippingMethods'] = $m['shipping'];
            $request['paymentCodes'] = array_column($m['payment'], 'code', 'id');
            $request['shippingCodes'] = array_column($m['shipping'], 'code', 'id');
        } else {
            $request['paymentMethods'] = [$request['payment']];
            $request['shippingMethods'] = [$request['shippingMethod']];
        }

        return $request;
    }

    /** @return array{payment: list<array>, shipping: list<array>} the sales channel's active methods (cached five minutes) */
    private static function methods(SalesChannelContext $context, EntityRepository $payments, EntityRepository $shippings): array
    {
        $key = $context->getSalesChannelId() . '|' . $context->getCurrencyId();
        if (isset(self::$methods[$key]) && self::$methods[$key]['at'] > time() - 300) {
            return self::$methods[$key];
        }
        $ctx = $context->getContext();
        $c = new Criteria();
        $c->addFilter(new EqualsFilter('active', true), new EqualsFilter('salesChannels.id', $context->getSalesChannelId()));
        $pay = [];
        foreach ($payments->search($c, $ctx)->getEntities() as $p) {
            $pay[] = ['id' => $p->getId(), 'code' => self::paymentCode($p->getTechnicalName(), $p->getId()), 'title' => (string) ($p->getTranslation('name') ?? $p->getName())];
        }
        $c = new Criteria();
        $c->addFilter(new EqualsFilter('active', true), new EqualsFilter('salesChannels.id', $context->getSalesChannelId()));
        $c->addAssociation('prices');
        $ship = [];
        foreach ($shippings->search($c, $ctx)->getEntities() as $s) {
            $row = self::shippingCode($s->getTechnicalName(), (string) ($s->getTranslation('name') ?? $s->getName()), $s->getId());
            $price = null;
            foreach ($s->getPrices() ?? [] as $sp) {
                if ($sp->getRuleId() === null && $sp->getCalculationRuleId() === null) {
                    $cp = $sp->getCurrencyPrice()?->getCurrencyPrice($context->getCurrencyId());
                    $price = $cp?->getGross();
                    break;
                }
            }
            $row['price'] = $price;
            $ship[] = $row;
        }

        return self::$methods[$key] = ['at' => time(), 'payment' => $pay, 'shipping' => $ship];
    }

    /** Magento's customer group of the request: 0 for a customer not logged in, 1 for the sales channel's default group. */
    private static function group(SalesChannelContext $context): string
    {
        $customer = $context->getCustomer();
        if ($customer === null || $customer->getGuest()) {
            return '0';
        }
        $id = $context->getCurrentCustomerGroup()->getId();

        return $id === $context->getSalesChannel()->getCustomerGroupId() ? '1' : $id;
    }

    /** @return array<string, string> country id => ISO code (cached per worker) */
    private static function countries(SalesChannelContext $context, EntityRepository $countries): array
    {
        static $map = null;
        if ($map === null) {
            $map = [];
            foreach ($countries->search(new Criteria(), $context->getContext())->getEntities() as $c) {
                $map[$c->getId()] = (string) $c->getIso();
            }
        }

        return $map;
    }

    /** A payment method's code as Magento names its own (cash on delivery, bank transfer, check / money order), else its technical name. */
    public static function paymentCode(?string $technical, string $id): string
    {
        return match ((string) $technical) {
            'payment_cashpayment' => 'cashondelivery',
            'payment_prepayment' => 'banktransfer',
            'payment_invoicepayment' => 'checkmo',
            'payment_debitpayment' => 'debit',
            'payment_defaultpayment' => 'purchaseorder',
            '' => $id,
            default => (string) preg_replace('/^payment_/', '', (string) $technical),
        };
    }

    /** A shipping method as Magento's rate: carrier_method from its technical name. */
    public static function shippingCode(?string $technical, string $title, string $id): array
    {
        $carrier = $technical !== null && $technical !== '' ? (string) preg_replace('/^shipping_/', '', $technical) : $id;
        $carrier = strtolower((string) preg_replace('/[^A-Za-z0-9]+/', '', $carrier));

        return ['id' => $id, 'code' => $carrier . '_' . $carrier, 'carrier' => $carrier, 'method' => $carrier, 'title' => $title];
    }

    private static function address(?object $a): array
    {
        if ($a === null) {
            return [];
        }

        return ['country' => $a->getCountry()?->getIso(), 'postcode' => $a->getZipcode(), 'city' => $a->getCity(),
            'region' => $a->getCountryState()?->getTranslation('name') ?? $a->getCountryState()?->getName(), 'regionCode' => $a->getCountryState()?->getShortCode(),
            'street' => array_values(array_filter([$a->getStreet(), $a->getAdditionalAddressLine1(), $a->getAdditionalAddressLine2()])),
            'firstname' => $a->getFirstName(), 'lastname' => $a->getLastName(), 'company' => $a->getCompany(), 'telephone' => $a->getPhoneNumber(),
            'vatId' => method_exists($a, 'getVatId') ? $a->getVatId() : null];
    }

    private static function type(LineItem $li): string
    {
        return match (true) {
            $li->getChildren()->count() > 0 => 'bundle',
            $li->getPayloadValue('parentId') !== null => 'configurable',
            default => 'simple',
        };
    }

    /**
     * The custom fields of the cart's products. The shop drops a line item's custom fields when it stores the cart
     * (it keeps those its rules use), so from the second calculation on the payload has none: read them, translated
     * and inherited from the parent, once in five minutes per product.
     */
    /** @param list<string> $ids */
    private static function productFields(array $ids, Context $context, EntityRepository $products): void
    {
        $now = time();
        $missing = array_values(array_filter($ids, static fn (string $id) => (self::$products[$id]['at'] ?? 0) < $now - 300));
        if ($missing === []) {
            return;
        }
        $found = $context->enableInheritance(static fn (Context $ctx) => $products->search(new Criteria($missing), $ctx)->getEntities());
        foreach ($found as $product) {
            $fields = $product->getTranslation('customFields') ?? $product->getCustomFields() ?? [];
            self::$products[$product->getId()] = ['at' => $now, 'fields' => (array) $fields];
        }
    }

    /** @return array<string, mixed> the product's custom fields and its main sizes, as Magento's attributes */
    private static function attributes(LineItem $li): array
    {
        $out = [];
        $fields = (array) ($li->getPayloadValue('customFields') ?? []) + (array) (self::$products[(string) $li->getReferencedId()]['fields'] ?? []);
        foreach ($fields as $k => $v) {
            if (\is_scalar($v)) {
                $out[(string) $k] = $v;
            }
        }
        $d = $li->getDeliveryInformation();
        if ($d !== null) {
            $out += ['height' => $d->getHeight(), 'width' => $d->getWidth(), 'length' => $d->getLength()];
        }

        return $out;
    }
}
