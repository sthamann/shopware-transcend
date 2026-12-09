<?php
/**
 * WooCommerce's objects as the extension sees them, read from the shop's own objects of the request:
 * WC_Cart over Shopware's Cart, WC_Product over a product line item, WC_Customer over the sales channel
 * context, WC_Order over the placed order. A method WooCommerce has and this runtime has not fails as
 * an undefined method: the shop goes on as for a host that is down (the hook's failure mode).
 */

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\CalculatedPrice;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTaxCollection;
use Shopware\Core\Checkout\Order\Aggregate\OrderLineItem\OrderLineItemEntity;
use Shopware\Core\Checkout\Order\OrderEntity;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Zx\Wp\Wp;

final class WooCommerce
{
    private static ?self $instance = null;

    public string $version = WC_VERSION;

    public ?WC_Session $session = null;

    public static function instance(): self
    {
        return self::$instance ??= new self();
    }

    public function __get(string $name): mixed
    {
        return match ($name) {
            'cart' => Wp::$cart,
            'customer' => Wp::$customer,
            default => null,
        };
    }

    public function __isset(string $name): bool
    {
        return \in_array($name, ['cart', 'customer'], true) && $this->__get($name) !== null;
    }

    public function plugin_path(): string { return Wp::$dir; }
}

/** WooCommerce's session: for the request only (the shop keeps the customer's state in its own cart). */
final class WC_Session
{
    /** @var array<string, mixed> */
    private array $data = [];

    public function get($key, $default = null) { return $this->data[(string) $key] ?? $default; }
    public function set($key, $value): void { $this->data[(string) $key] = $value; }
    public function __unset($key): void { unset($this->data[(string) $key]); }
}

final class WC_Logger
{
    public function log($level, $message, $context = []): void { fwrite(\STDERR, '[wc ' . $level . '] ' . $message . "\n"); }
    public function debug($message, $context = []): void { $this->log('debug', $message); }
    public function info($message, $context = []): void { $this->log('info', $message); }
    public function notice($message, $context = []): void { $this->log('notice', $message); }
    public function warning($message, $context = []): void { $this->log('warning', $message); }
    public function error($message, $context = []): void { $this->log('error', $message); }
    public function critical($message, $context = []): void { $this->log('critical', $message); }
}

/** Net and tax of a price of the shop, in either tax state of the request. */
final class WC_Zx_Price
{
    /** @return array{0: float, 1: float} [net, tax] of the total */
    public static function split(?CalculatedPrice $price): array
    {
        if ($price === null) {
            return [0.0, 0.0];
        }
        $tax = $price->getCalculatedTaxes()->getAmount();
        $total = $price->getTotalPrice();
        $gross = Wp::$cart?->context->getTaxState() !== 'net';

        return [$gross ? $total - $tax : $total, $tax];
    }

    public static function taxes(CalculatedTaxCollection $taxes): float
    {
        return $taxes->getAmount();
    }
}

class WC_Product
{
    /** @var array<string, WC_Product> by id, the products of the request */
    public static array $known = [];

    public function __construct(private readonly LineItem $item)
    {
        self::$known[(string) $this->get_id()] = $this;
    }

    public function get_id() { return (string) ($this->item->getReferencedId() ?? $this->item->getId()); }
    public function get_parent_id() { return (string) ($this->item->getPayloadValue('parentId') ?? ''); }
    public function get_name($context = 'view') { return (string) $this->item->getLabel(); }
    public function get_title() { return $this->get_name(); }
    public function get_sku($context = 'view') { return (string) ($this->item->getPayloadValue('productNumber') ?? ''); }
    public function get_type() { return $this->get_parent_id() !== '' ? 'variation' : 'simple'; }
    public function is_type($type) { return \in_array($this->get_type(), (array) $type, true); }
    public function get_price($context = 'view') { return (string) ($this->item->getPrice()?->getUnitPrice() ?? ''); }
    public function get_regular_price($context = 'view') { return (string) ($this->item->getPrice()?->getListPrice()?->getPrice() ?? $this->get_price()); }
    public function get_sale_price($context = 'view') { return $this->item->getPrice()?->getListPrice() !== null ? $this->get_price() : ''; }
    public function is_on_sale($context = 'view') { return $this->item->getPrice()?->getListPrice() !== null; }
    public function get_weight($context = 'view') { return (string) ($this->item->getDeliveryInformation()?->getWeight() ?? ''); }
    public function get_stock_quantity($context = 'view') { return $this->item->getDeliveryInformation()?->getStock(); }
    public function is_virtual() { return $this->item->getStates() !== [] && !\in_array('is-physical', $this->item->getStates(), true); }
    public function needs_shipping() { return !$this->is_virtual(); }
    public function get_shipping_class() { return ''; }
    public function get_category_ids($context = 'view') { return array_values((array) ($this->item->getPayloadValue('categoryIds') ?? [])); }
    public function get_tag_ids($context = 'view') { return array_values((array) ($this->item->getPayloadValue('tagIds') ?? [])); }
    public function get_meta($key = '', $single = true, $context = 'view') { $v = ((array) ($this->item->getPayloadValue('customFields') ?? []))[(string) $key] ?? ''; return $single ? $v : [$v]; }
    public function get_attribute($name) { return ''; }
    public function exists() { return true; }
}

/** The customer of the request: the sales channel context's. */
final class WC_Customer
{
    public function __construct(private readonly SalesChannelContext $context) {}

    public function get_id() { return $this->context->getCustomer()?->getId() ?? 0; }
    public function get_email() { return (string) ($this->context->getCustomer()?->getEmail() ?? ''); }
    public function get_billing_email() { return $this->get_email(); }
    public function get_first_name() { return (string) ($this->context->getCustomer()?->getFirstName() ?? ''); }
    public function get_last_name() { return (string) ($this->context->getCustomer()?->getLastName() ?? ''); }
    public function get_billing_country() { return (string) ($this->context->getCustomer()?->getActiveBillingAddress()?->getCountry()?->getIso() ?? $this->get_shipping_country()); }
    public function get_shipping_country() { return (string) ($this->context->getShippingLocation()->getCountry()->getIso() ?? ''); }
    public function get_billing_postcode() { return (string) ($this->context->getCustomer()?->getActiveBillingAddress()?->getZipcode() ?? ''); }
    public function get_shipping_postcode() { return (string) ($this->context->getShippingLocation()->getAddress()?->getZipcode() ?? ''); }
    public function get_is_vat_exempt() { return $this->context->getTaxState() === 'tax-free'; }
    public function is_vat_exempt() { return $this->get_is_vat_exempt(); }
    public function get_is_paying_customer() { return $this->context->getCustomer() !== null && $this->context->getCustomer()->getOrderCount() > 0; }
    public function get_role() { return $this->context->getCustomer() !== null ? 'customer' : 'guest'; }
}

/** A fee as WC_Cart::add_fee() records it. */
final class WC_Zx_Fee
{
    public string $id;

    public float $total = 0.0;

    public float $tax = 0.0;

    public function __construct(public string $name, public float $amount, public bool $taxable, public string $tax_class)
    {
        $this->id = sanitize_title($name);
        $this->total = $amount;
    }
}

/** The cart being calculated, over Shopware's cart. Fees the extension adds become line items of the shop. */
final class WC_Cart
{
    /** @var array<string, WC_Zx_Fee> */
    private array $fees = [];

    public function __construct(public readonly Cart $cart, public readonly SalesChannelContext $context) {}

    /** @return array<string, array<string, mixed>> */
    public function get_cart()
    {
        $items = [];
        foreach ($this->cart->getLineItems()->filterType(LineItem::PRODUCT_LINE_ITEM_TYPE) as $item) {
            [$net, $tax] = WC_Zx_Price::split($item->getPrice());
            $items[$item->getId()] = [
                'key' => $item->getId(),
                'product_id' => (string) $item->getReferencedId(),
                'variation_id' => (string) ($item->getPayloadValue('parentId') !== null ? $item->getReferencedId() : 0),
                'quantity' => $item->getQuantity(),
                'data' => new WC_Product($item),
                'line_subtotal' => $net, 'line_subtotal_tax' => $tax,
                'line_total' => $net, 'line_tax' => $tax,
            ];
        }

        return $items;
    }

    public function get_cart_contents() { return $this->get_cart(); }
    public function get_cart_item($key) { return $this->get_cart()[(string) $key] ?? []; }
    public function is_empty() { return $this->get_cart() === []; }
    public function get_cart_contents_count() { return array_sum(array_column($this->get_cart(), 'quantity')); }
    public function get_cart_item_quantities() { $q = []; foreach ($this->get_cart() as $i) { $q[$i['product_id']] = ($q[$i['product_id']] ?? 0) + $i['quantity']; } return $q; }
    public function find_product_in_cart($cart_id = false) { return isset($this->get_cart()[(string) $cart_id]) ? (string) $cart_id : ''; }
    public function get_subtotal() { return array_sum(array_column($this->get_cart(), 'line_subtotal')); }
    public function get_subtotal_tax() { return array_sum(array_column($this->get_cart(), 'line_subtotal_tax')); }
    public function get_cart_contents_total() { return $this->get_subtotal(); }
    public function get_cart_contents_tax() { return $this->get_subtotal_tax(); }
    public function get_cart_contents_weight() { $w = 0.0; foreach ($this->get_cart() as $i) { $w += (float) $i['data']->get_weight() * $i['quantity']; } return $w; }
    public function get_displayed_subtotal() { return $this->display_prices_including_tax() ? $this->get_subtotal() + $this->get_subtotal_tax() : $this->get_subtotal(); }
    public function display_prices_including_tax() { return $this->context->getTaxState() === 'gross'; }
    public function get_shipping_total() { $t = 0.0; foreach ($this->cart->getDeliveries() as $d) { $t += WC_Zx_Price::split($d->getShippingCosts())[0]; } return $t; }
    public function get_shipping_tax() { $t = 0.0; foreach ($this->cart->getDeliveries() as $d) { $t += WC_Zx_Price::split($d->getShippingCosts())[1]; } return $t; }
    public function get_fee_total() { return array_sum(array_map(static fn ($f) => $f->amount, $this->fees)); }
    public function get_total($context = 'view')
    {
        $total = $this->get_subtotal() + $this->get_subtotal_tax() + $this->get_shipping_total() + $this->get_shipping_tax() + $this->get_fee_total();

        return $context === 'edit' ? $total : wc_price($total);
    }
    public function needs_shipping() { foreach ($this->get_cart() as $i) { if ($i['data']->needs_shipping()) { return true; } } return false; }
    public function get_customer() { return Wp::$customer; }
    public function get_applied_coupons() { return array_values(array_filter(array_map(static fn (LineItem $l) => $l->getReferencedId(), $this->cart->getLineItems()->filterType(LineItem::PROMOTION_LINE_ITEM_TYPE)->getElements()))); }
    public function has_discount($code = '') { return \in_array($code, $this->get_applied_coupons(), true); }

    public function add_fee($name, $amount, $taxable = false, $tax_class = '')
    {
        $fee = new WC_Zx_Fee((string) $name, (float) $amount, (bool) $taxable, (string) $tax_class);
        if (!isset($this->fees[$fee->id])) {
            $this->fees[$fee->id] = $fee;
        }
    }

    /** @return array<string, WC_Zx_Fee> */
    public function get_fees() { return $this->fees; }
    public function fees_api() { return $this; }
    public function remove_all_fees() { $this->fees = []; }
}

/** A line of the placed order. */
final class WC_Order_Item_Product
{
    public function __construct(private readonly OrderLineItemEntity $item) {}

    public function get_id() { return $this->item->getId(); }
    public function get_type() { return 'line_item'; }
    public function get_name() { return (string) $this->item->getLabel(); }
    public function get_quantity() { return $this->item->getQuantity(); }
    public function get_product_id() { return (string) ($this->item->getProductId() ?? $this->item->getReferencedId()); }
    public function get_variation_id() { return 0; }
    public function get_total() { return WC_Zx_Order_Price::net($this->item->getPrice(), $this->item); }
    public function get_subtotal() { return $this->get_total(); }
    public function get_total_tax() { return $this->item->getPrice()?->getCalculatedTaxes()->getAmount() ?? 0.0; }
    public function get_meta($key = '', $single = true) { $v = ((array) ($this->item->getPayload()['customFields'] ?? []))[(string) $key] ?? ''; return $single ? $v : [$v]; }
}

final class WC_Order_Item_Fee
{
    public function __construct(private readonly OrderLineItemEntity $item) {}

    public function get_id() { return $this->item->getId(); }
    public function get_type() { return 'fee'; }
    public function get_name() { return (string) $this->item->getLabel(); }
    public function get_amount() { return $this->get_total(); }
    public function get_total() { return WC_Zx_Order_Price::net($this->item->getPrice(), $this->item); }
    public function get_total_tax() { return $this->item->getPrice()?->getCalculatedTaxes()->getAmount() ?? 0.0; }
}

final class WC_Zx_Order_Price
{
    public static ?string $taxStatus = null;

    public static function net(?CalculatedPrice $price, OrderLineItemEntity $item): float
    {
        if ($price === null) {
            return 0.0;
        }

        return self::$taxStatus === 'net' || self::$taxStatus === 'tax-free' ? $price->getTotalPrice() : $price->getTotalPrice() - $price->getCalculatedTaxes()->getAmount();
    }
}

/**
 * The placed order. Its meta data and notes are the order's custom fields in the shop (`wc_meta`,
 * `wc_order_notes`): Shopware orders have no notes of their own. save() writes them to the shop.
 */
final class WC_Order
{
    /** @var array<string, WC_Order> */
    public static array $known = [];

    /** @var array<string, mixed> */
    private array $meta;

    /** @var list<array{note: string, customer: bool, date: string}> */
    private array $notes;

    private bool $changed = false;

    /** @param \Closure(string, array<string, mixed>): void $save */
    public function __construct(public readonly OrderEntity $order, private readonly \Closure $save)
    {
        $custom = (array) ($order->getCustomFields() ?? []);
        $this->meta = (array) ($custom['wc_meta'] ?? []);
        $this->notes = array_values((array) ($custom['wc_order_notes'] ?? []));
        WC_Zx_Order_Price::$taxStatus = $order->getTaxStatus() ?? $order->getPrice()->getTaxStatus();
        self::$known[$order->getId()] = $this;
    }

    public function get_id() { return $this->order->getId(); }
    public function get_order_number() { return (string) $this->order->getOrderNumber(); }
    public function get_order_key() { return $this->order->getDeepLinkCode() ?? ''; }
    public function get_currency() { return (string) ($this->order->getCurrency()?->getIsoCode() ?? ''); }
    public function get_total($context = 'view') { return $this->order->getAmountTotal(); }
    public function get_subtotal() { return $this->order->getPositionPrice(); }
    public function get_total_tax($context = 'view') { return $this->order->getPrice()->getCalculatedTaxes()->getAmount(); }
    public function get_shipping_total($context = 'view') { return $this->order->getShippingTotal(); }
    public function get_status($context = 'view')
    {
        return match ($this->order->getStateMachineState()?->getTechnicalName()) {
            'in_progress' => 'processing', 'completed' => 'completed', 'cancelled' => 'cancelled', default => 'pending',
        };
    }
    public function has_status($status) { return \in_array($this->get_status(), (array) $status, true); }
    public function get_customer_id() { return $this->order->getOrderCustomer()?->getCustomerId() ?? 0; }
    public function get_billing_email() { return (string) ($this->order->getOrderCustomer()?->getEmail() ?? ''); }
    public function get_billing_first_name() { return (string) ($this->order->getOrderCustomer()?->getFirstName() ?? ''); }
    public function get_billing_last_name() { return (string) ($this->order->getOrderCustomer()?->getLastName() ?? ''); }
    public function get_billing_country() { return (string) ($this->order->getBillingAddress()?->getCountry()?->getIso() ?? ''); }
    public function get_customer_note() { return (string) ($this->order->getCustomerComment() ?? ''); }
    public function get_payment_method() { return (string) ($this->order->getTransactions()?->last()?->getPaymentMethod()?->getTechnicalName() ?? ''); }
    public function get_date_created() { return $this->order->getOrderDateTime(); }

    /** @return array<string, WC_Order_Item_Product|WC_Order_Item_Fee> */
    public function get_items($types = 'line_item')
    {
        $out = [];
        foreach ($this->order->getLineItems() ?? [] as $item) {
            if ($item->getType() === LineItem::PRODUCT_LINE_ITEM_TYPE && \in_array('line_item', (array) $types, true)) {
                $out[$item->getId()] = new WC_Order_Item_Product($item);
            } elseif ($item->getType() === 'wc-fee' && \in_array('fee', (array) $types, true)) {
                $out[$item->getId()] = new WC_Order_Item_Fee($item);
            }
        }

        return $out;
    }

    public function get_fees() { return $this->get_items('fee'); }
    public function get_item_count() { return array_sum(array_map(static fn ($i) => $i->get_quantity(), $this->get_items())); }

    public function get_meta($key = '', $single = true, $context = 'view') { $v = $this->meta[(string) $key] ?? ''; return $single ? $v : ($v === '' ? [] : [$v]); }
    public function meta_exists($key = '') { return \array_key_exists((string) $key, $this->meta); }
    public function update_meta_data($key, $value, $meta_id = 0) { $this->meta[(string) $key] = $value; $this->changed = true; }
    public function add_meta_data($key, $value, $unique = false) { if (!$unique || !$this->meta_exists($key)) { $this->update_meta_data($key, $value); } }
    public function delete_meta_data($key) { unset($this->meta[(string) $key]); $this->changed = true; }

    public function add_order_note($note, $is_customer_note = 0, $added_by_user = false)
    {
        $this->notes[] = ['note' => (string) $note, 'customer' => (bool) $is_customer_note, 'date' => gmdate('c')];
        $this->changed = true;
        $this->save();

        return \count($this->notes);
    }

    public function save()
    {
        if ($this->changed) {
            $custom = (array) ($this->order->getCustomFields() ?? []);
            $custom['wc_meta'] = $this->meta;
            $custom['wc_order_notes'] = $this->notes;
            ($this->save)($this->order->getId(), $custom);
            $this->changed = false;
        }

        return $this->get_id();
    }
}
