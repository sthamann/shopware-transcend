<?php
/**
 * WooCommerce's objects as the extension sees them, read from the port request (zx/portkit/Port.php):
 * WC_Cart over the request's items, lines and totals, WC_Product over an item or a loaded product,
 * WC_Customer over its customer and addresses, WC_Order over the placed order. Nothing here knows the
 * shop. A method WooCommerce has and this runtime has not fails as an undefined method: the shop goes on
 * as for a host that is down (the hook's failure mode).
 */

use Zx\Wp\Wp;

final class WooCommerce
{
    private static ?self $instance = null;

    public string $version = WC_VERSION;

    public static function instance(): self
    {
        return self::$instance ??= new self();
    }

    public function __get(string $name): mixed
    {
        return match ($name) {
            'cart' => Wp::$cart,
            'customer' => Wp::$customer,
            'session' => Wp::$session,
            'payment_gateways' => $this->payment_gateways(),
            'shipping' => $this->shipping(),
            'countries' => new WC_Countries(),
            default => null,
        };
    }

    public function __isset(string $name): bool
    {
        return $this->__get($name) !== null;
    }

    public function plugin_path(): string { return \dirname(Wp::$dir) . '/woocommerce'; }
    public function plugin_url(): string { return plugins_url('woocommerce'); }
    public function template_path(): string { return 'woocommerce/'; }
    public function payment_gateways(): WC_Payment_Gateways { return new WC_Payment_Gateways(); }
    public function shipping(): WC_Shipping { return new WC_Shipping(); }
    public function is_rest_api_request(): bool { return false; }
    public function is_store_api_request(): bool { return false; }
    public function initialize_session(): void {}
    public function initialize_cart(): void {}
}

/**
 * WooCommerce's session of the request, from the shop's context: the payment and shipping method the
 * customer chose. What the extension sets in it lives for the request (the shop keeps the customer's
 * state in its own cart and context).
 */
final class WC_Session
{
    /** @param array<string, mixed> $data */
    public function __construct(private array $data = []) {}

    public function get($key, $default = null) { return $this->data[(string) $key] ?? $default; }
    public function set($key, $value): void { $this->data[(string) $key] = $value; }
    public function __get($key) { return $this->get($key); }
    public function __set($key, $value): void { $this->set($key, $value); }
    public function __isset($key): bool { return isset($this->data[(string) $key]); }
    public function __unset($key): void { unset($this->data[(string) $key]); }
    public function get_customer_id() { return (string) (Wp::$customer?->get_id() ?: ''); }
    public function has_session() { return true; }
    public function set_customer_session_cookie($set) {}
    public function get_session_data() { return $this->data; }
}

/**
 * The shop's payment methods as WooCommerce's gateways: the context's own and what the bridge read for
 * the request (Wp::$gateways). A gateway's id is the payment method's technical name, with the shop's
 * cash on delivery and prepayment named as WooCommerce names its own (cod, bacs).
 */
final class WC_Payment_Gateways
{
    public static function instance(): self { return new self(); }

    /** @return array<string, WC_Payment_Gateway> */
    public function payment_gateways() { return Wp::$gateways; }
    /** @return array<string, WC_Payment_Gateway> */
    public function get_available_payment_gateways() { return array_filter(Wp::$gateways, static fn ($g) => $g->enabled === 'yes'); }
    public function get_payment_gateway_ids() { return array_keys(Wp::$gateways); }
    public function set_current_gateway($gateways) {}
    public function init() {}
}

class WC_Payment_Gateway
{
    public string $enabled = 'yes';
    public string $description = '';
    public string $method_title = '';
    public string $method_description = '';
    public bool $chosen = false;
    public string $icon = '';
    public bool $has_fields = false;
    public string $order_button_text = '';
    /** @var list<string> */
    public array $supports = ['products'];
    /** @var array<string, mixed> */
    public array $settings = [];

    public function __construct(public string $id = '', public string $title = '', public string $uuid = '')
    {
        $this->method_title = $title;
    }

    public function get_title() { return $this->title; }
    public function get_method_title() { return $this->method_title; }
    public function get_description() { return $this->description; }
    public function is_available() { return $this->enabled === 'yes'; }
    public function supports($feature) { return \in_array($feature, $this->supports, true); }
    public function get_option($key, $empty_value = null) { return $this->settings[(string) $key] ?? $empty_value; }
    public function get_option_key() { return 'woocommerce_' . $this->id . '_settings'; }
}

/** WooCommerce's shipping: the method the shop's context has, as WooCommerce names a rate (method_id:instance_id). */
final class WC_Shipping
{
    public static function instance(): self { return new self(); }
    public function get_packages() { return Wp::$cart?->get_shipping_packages() ?? []; }
    public function get_shipping_methods() { return []; }
    public function calculate_shipping($packages = []) {}
}

final class WC_Countries
{
    public function get_base_country() { return wc_get_base_location()['country']; }
    public function get_base_state() { return ''; }
    public function get_countries() { return []; }
    public function get_allowed_countries() { return []; }
    public function get_shipping_countries() { return []; }
    public function get_states($cc = null) { return []; }
    public function get_european_union_countries($type = '') { return ['AT', 'BE', 'BG', 'CY', 'CZ', 'DE', 'DK', 'EE', 'ES', 'FI', 'FR', 'GR', 'HR', 'HU', 'IE', 'IT', 'LT', 'LU', 'LV', 'MT', 'NL', 'PL', 'PT', 'RO', 'SE', 'SI', 'SK']; }
}

/** WordPress's error object. */
class WP_Error
{
    /** @var array<string|int, list<string>> */
    public array $errors = [];
    /** @var array<string|int, mixed> */
    public array $error_data = [];

    public function __construct($code = '', $message = '', $data = '')
    {
        if ($code !== '') {
            $this->add($code, $message, $data);
        }
    }

    public function add($code, $message, $data = '') { $this->errors[$code][] = (string) $message; if ($data !== '') { $this->error_data[$code] = $data; } }
    public function get_error_codes() { return array_keys($this->errors); }
    public function get_error_code() { return $this->get_error_codes()[0] ?? ''; }
    public function get_error_messages($code = '') { return $code === '' ? array_merge([], ...array_values($this->errors)) : ($this->errors[$code] ?? []); }
    public function get_error_message($code = '') { return $this->get_error_messages($code === '' ? $this->get_error_code() : $code)[0] ?? ''; }
    public function get_error_data($code = '') { return $this->error_data[$code === '' ? $this->get_error_code() : $code] ?? null; }
    public function has_errors() { return $this->errors !== []; }
    public function remove($code) { unset($this->errors[$code], $this->error_data[$code]); }
}

/** A user: the shop's customer of the request, or nobody (ID 0). */
class WP_User
{
    public int|string $ID;
    /** @var list<string> */
    public array $roles;
    public string $user_email;
    public string $display_name;
    public object $data;

    public function __construct($id = 0, $name = '', $site_id = '')
    {
        $this->ID = $id;
        $known = $id !== 0 && $id !== '' && Wp::$customer !== null && (string) Wp::$customer->get_id() === (string) $id;
        $this->roles = $known ? ['customer'] : [];
        $this->user_email = $known ? Wp::$customer->get_email() : '';
        $this->display_name = $known ? trim(Wp::$customer->get_first_name() . ' ' . Wp::$customer->get_last_name()) : '';
        $this->data = (object) ['ID' => $id, 'user_email' => $this->user_email, 'display_name' => $this->display_name];
    }

    public function exists() { return $this->ID !== 0 && $this->ID !== ''; }
    public function has_cap($cap, ...$args) { return false; }
    public function get($key) { return $this->data->$key ?? ''; }
    public function to_array() { return (array) $this->data; }
}

/** A term: a category or tag of the shop, by its id. */
class WP_Term
{
    public int $term_id;
    public string $name;
    public string $slug;
    public int $parent = 0;
    public int $count = 0;
    public string $description = '';

    public function __construct(public string $uuid, public string $taxonomy = '')
    {
        $this->term_id = Wp::id($uuid);
        $this->name = $uuid;
        $this->slug = $uuid;
    }
}

/** A post: in the host, only a product of the request is one. */
class WP_Post
{
    public int $ID;
    public string $post_type = 'product';
    public string $post_status = 'publish';
    public string $post_title = '';
    public int $post_parent = 0;

    public function __construct(string $id)
    {
        $product = WC_Product::$known[$id] ?? null;
        $this->ID = (int) $id;
        $this->post_title = $product?->get_name() ?? '';
        $this->post_parent = (int) ($product?->get_parent_id() ?? 0);
    }
}

/** The theme: the shop's storefront, which WordPress does not render. */
class WP_Theme
{
    public function get($header) { return match ($header) { 'Name' => 'Storefront', 'Version' => '1.0', default => '' }; }
    public function get_stylesheet() { return 'storefront'; }
    public function get_template() { return 'storefront'; }
    public function parent() { return false; }
    public function exists() { return true; }
    public function __get($name) { return $this->get(ucfirst((string) $name)); }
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

/**
 * A product of the request: an item of the cart, or a product the shop loaded (a product page, a
 * listing). Its id is a number, as WooCommerce's are (Wp::id of the shop's UUID); its meta data
 * are the product's custom fields.
 */
class WC_Product
{
    /** @var array<string, WC_Product> by WooCommerce id, the products of the request */
    public static array $known = [];

    /** @var array<string, mixed> */
    private array $d;

    /** @param array<string, mixed> $item an item of the request (a line of the cart, a product the shop loaded) */
    public function __construct(array $item)
    {
        $this->d = [
            'uuid' => (string) ($item['productId'] ?? $item['id'] ?? ''), 'parent' => (string) ($item['parentId'] ?? ''),
            'name' => (string) ($item['name'] ?? ''), 'sku' => (string) ($item['sku'] ?? ''),
            'price' => isset($item['price']) ? (float) (Wp::$gross ? ($item['priceInclTax'] ?? $item['price']) : $item['price']) : null,
            'list' => $item['listPrice'] ?? null, 'weight' => $item['weight'] ?? null, 'stock' => $item['stock'] ?? null,
            'virtual' => (bool) ($item['virtual'] ?? false), 'categories' => array_values((array) ($item['categories'] ?? [])),
            'tags' => array_values((array) ($item['tags'] ?? [])), 'meta' => (array) ($item['attributes'] ?? []),
            'min' => $item['minPurchase'] ?? null, 'max' => $item['maxPurchase'] ?? null, 'step' => $item['purchaseSteps'] ?? null,
        ];
        self::$known[(string) $this->get_id()] = $this;
        if ($this->d['parent'] !== '') {
            self::$known[(string) Wp::id($this->d['parent'])] ??= $this;
        }
    }

    /** WooCommerce's product properties the shop has no field for, as a new WooCommerce product has them. */
    private const PROPS = [
        'slug' => '', 'status' => 'publish', 'featured' => false, 'catalog_visibility' => 'visible', 'description' => '',
        'short_description' => '', 'date_created' => null, 'date_modified' => null, 'date_on_sale_from' => null, 'date_on_sale_to' => null,
        'total_sales' => 0, 'backorders' => 'no', 'low_stock_amount' => '', 'length' => '', 'width' => '', 'height' => '',
        'upsell_ids' => [], 'cross_sell_ids' => [], 'reviews_allowed' => true, 'purchase_note' => '', 'default_attributes' => [],
        'menu_order' => 0, 'post_password' => '', 'downloads' => [], 'image_id' => 0, 'gallery_image_ids' => [], 'download_limit' => -1,
        'download_expiry' => -1, 'rating_counts' => [], 'average_rating' => 0, 'review_count' => 0, 'image' => '', 'button_text' => 'Add to cart',
        'product_url' => '', 'children' => [], 'variation_attributes' => [], 'available_variations' => [], 'meta_data' => [],
    ];

    /** @var array<string, mixed> what the extension set on the product in the request */
    private array $set = [];

    /** WooCommerce's getters and setters of a property the shop has no field for. */
    public function __call(string $name, array $args): mixed
    {
        if (str_starts_with($name, 'get_') && \array_key_exists($prop = substr($name, 4), self::PROPS + $this->set)) {
            return \array_key_exists($prop, $this->set) ? $this->set[$prop] : self::PROPS[$prop];
        }
        if (str_starts_with($name, 'set_')) {
            $this->set[substr($name, 4)] = $args[0] ?? null;

            return null;
        }
        throw new \Zx\Wp\Unsupported('WC_Product::' . $name . '() is called and the WordPress runtime of the host does not provide it');
    }

    /** The shop's id of the product. */
    public function uuid(): string { return $this->d['uuid']; }
    /** @return array<string, mixed> */
    public function meta(): array { return $this->d['meta']; }

    public function get_id() { return Wp::id($this->d['uuid']); }
    public function get_parent_id() { return Wp::id($this->d['parent']); }
    public function get_name($context = 'view') { return $this->d['name']; }
    public function get_title() { return $this->get_name(); }
    public function get_formatted_name() { return $this->get_name(); }
    public function get_sku($context = 'view') { return $this->d['sku']; }
    public function get_type() { return $this->d['parent'] !== '' ? 'variation' : 'simple'; }
    public function is_type($type) { return \in_array($this->get_type(), (array) $type, true); }
    public function get_price($context = 'view') { return $this->d['price'] === null ? '' : (string) $this->d['price']; }
    public function get_regular_price($context = 'view') { return (string) ($this->d['list'] ?? $this->get_price()); }
    public function get_sale_price($context = 'view') { return $this->d['list'] !== null ? $this->get_price() : ''; }
    public function is_on_sale($context = 'view') { return $this->d['list'] !== null; }
    public function get_weight($context = 'view') { return $this->d['weight'] === null ? '' : (string) $this->d['weight']; }
    public function get_stock_quantity($context = 'view') { return $this->d['stock']; }
    public function managing_stock() { return $this->d['stock'] !== null; }
    public function get_manage_stock($context = 'view') { return $this->managing_stock(); }
    public function get_stock_status($context = 'view') { return $this->d['stock'] === null || $this->d['stock'] > 0 ? 'instock' : 'outofstock'; }
    public function is_in_stock() { return $this->get_stock_status() === 'instock'; }
    public function backorders_allowed() { return false; }
    public function is_sold_individually() { return $this->d['max'] === 1; }
    public function get_sold_individually($context = 'view') { return $this->is_sold_individually(); }
    public function get_min_purchase_quantity() { return (int) ($this->d['min'] ?? 1); }
    public function get_max_purchase_quantity() { return $this->d['max'] !== null ? (int) $this->d['max'] : -1; }
    public function is_purchasable() { return true; }
    public function is_visible() { return true; }
    public function is_virtual() { return $this->d['virtual']; }
    public function is_downloadable() { return false; }
    public function needs_shipping() { return !$this->is_virtual(); }
    public function get_shipping_class() { return ''; }
    public function get_shipping_class_id($context = 'view') { return 0; }
    public function get_tax_class($context = 'view') { return ''; }
    public function get_tax_status($context = 'view') { return 'taxable'; }
    public function is_taxable() { return true; }
    public function get_category_ids($context = 'view') { return array_map([Wp::class, 'id'], $this->d['categories']); }
    public function get_tag_ids($context = 'view') { return array_map([Wp::class, 'id'], $this->d['tags']); }
    public function get_meta($key = '', $single = true, $context = 'view') { $v = Wp::meta((string) $this->get_id())[(string) $key] ?? ''; return $single ? $v : ($v === '' ? [] : [$v]); }
    public function meta_exists($key = '') { return \array_key_exists((string) $key, Wp::meta((string) $this->get_id())); }
    public function get_attribute($name) { return ''; }
    public function get_attributes($context = 'view') { return []; }
    public function get_children() { return []; }
    public function get_permalink($item_object = null) { return home_url('detail/' . $this->d['uuid']); }
    public function exists() { return true; }
    public function get_status($context = 'view') { return 'publish'; }
}

/** A variation is a product with a parent: in the shop, a variant. */
class WC_Product_Variation extends WC_Product
{
}

/** The customer of the request. */
final class WC_Customer
{
    /** @param array<string, mixed> $r the request */
    public function __construct(private readonly array $r) {}

    private function c(string $k): mixed { return $this->r['customer'][$k] ?? null; }
    private function a(string $which, string $k): string { return (string) (($this->r[$which] ?? [])[$k] ?? ''); }

    public function get_id() { return !empty($this->r['customer']['loggedIn']) ? (string) $this->c('id') : 0; }
    public function get_email() { return (string) ($this->c('email') ?? ''); }
    public function get_billing_email() { return $this->get_email(); }
    public function get_first_name() { return (string) ($this->c('firstname') ?? ''); }
    public function get_last_name() { return (string) ($this->c('lastname') ?? ''); }
    public function get_display_name() { return trim($this->get_first_name() . ' ' . $this->get_last_name()); }
    public function get_billing_country() { return $this->a('billing', 'country') ?: $this->get_shipping_country(); }
    public function get_billing_postcode() { return $this->a('billing', 'postcode'); }
    public function get_billing_city() { return $this->a('billing', 'city'); }
    public function get_billing_state() { return $this->a('billing', 'regionCode'); }
    public function get_billing_company() { return $this->a('billing', 'company'); }
    public function get_billing_phone() { return $this->a('billing', 'telephone'); }
    public function get_billing_address() { return (string) ((($this->r['billing'] ?? [])['street'] ?? [])[0] ?? ''); }
    public function get_billing_address_1() { return $this->get_billing_address(); }
    public function get_shipping_country() { return $this->a('shipping', 'country') ?: (string) ($this->r['store']['country'] ?? ''); }
    public function get_shipping_postcode() { return $this->a('shipping', 'postcode'); }
    public function get_shipping_city() { return $this->a('shipping', 'city'); }
    public function get_shipping_state() { return $this->a('shipping', 'regionCode'); }
    public function get_shipping_address() { return (string) ((($this->r['shipping'] ?? [])['street'] ?? [])[0] ?? ''); }
    public function get_shipping_address_1() { return $this->get_shipping_address(); }
    public function get_taxable_address() { return [$this->get_shipping_country(), $this->get_shipping_state(), $this->get_shipping_postcode(), $this->get_shipping_city()]; }
    public function get_is_vat_exempt() { return ($this->r['taxState'] ?? 'gross') === 'tax-free'; }
    public function is_vat_exempt() { return $this->get_is_vat_exempt(); }
    public function get_is_paying_customer() { return (int) ($this->c('orderCount') ?? 0) > 0; }
    public function get_order_count() { return (int) ($this->c('orderCount') ?? 0); }
    public function get_role() { return !empty($this->r['customer']['loggedIn']) ? 'customer' : 'guest'; }
    public function get_meta($key = '', $single = true) { $v = ((array) ($this->c('attributes') ?? []))[(string) $key] ?? ''; return $single ? $v : [$v]; }
}

/** A fee as WC_Cart::add_fee() records it, with the extension that added it. */
final class WC_Zx_Fee
{
    public string $id;

    public float $total = 0.0;

    public float $tax = 0.0;

    public ?string $plugin;

    public function __construct(public string $name, public float $amount, public bool $taxable, public string $tax_class)
    {
        $this->id = sanitize_title($name);
        $this->total = $amount;
        $this->plugin = Wp::owner();
    }
}

/** The cart being calculated: the request's items, lines and totals. Fees the extension adds become lines of the shop's cart. */
final class WC_Cart
{
    /** @var array<string, WC_Zx_Fee> */
    private array $fees = [];

    /** @var array<string, array<string, mixed>>|null */
    private ?array $items = null;

    /** @param array<string, mixed> $r the request */
    public function __construct(public readonly array $r) {}

    /** WooCommerce's cart properties (WC_Cart keeps its totals as public properties too). */
    public function __get(string $name): mixed
    {
        return match ($name) {
            'cart_contents' => $this->get_cart(), 'shipping_total' => $this->get_shipping_total(), 'shipping_tax_total' => $this->get_shipping_tax(),
            'subtotal' => $this->get_subtotal() + $this->get_subtotal_tax(), 'subtotal_ex_tax' => $this->get_subtotal(),
            'cart_contents_total' => $this->get_cart_contents_total(), 'cart_contents_tax' => $this->get_cart_contents_tax(),
            'fee_total' => $this->get_fee_total(), 'discount_cart' => $this->get_discount_total(), 'discount_cart_tax' => $this->get_discount_tax(),
            'total' => $this->get_total('edit'), 'tax_total' => $this->get_cart_contents_tax(), 'applied_coupons' => $this->get_applied_coupons(),
            'tax_display_cart' => $this->display_prices_including_tax() ? 'incl' : 'excl', 'prices_include_tax' => $this->display_prices_including_tax(),
            default => null,
        };
    }

    public function __isset(string $name): bool { return $this->__get($name) !== null; }

    /** @return array<string, array<string, mixed>> */
    public function get_cart()
    {
        if ($this->items !== null) {
            return $this->items;
        }
        $items = [];
        foreach ((array) ($this->r['items'] ?? []) as $item) {
            $product = !empty($item['parentId']) ? new WC_Product_Variation($item) : new WC_Product($item);
            $net = (float) ($item['rowTotal'] ?? 0);
            $tax = (float) ($item['taxAmount'] ?? 0);
            $items[(string) $item['id']] = [
                'key' => (string) $item['id'],
                'product_id' => $product->get_parent_id() ?: $product->get_id(),
                'variation_id' => $product->get_parent_id() ? $product->get_id() : 0,
                'variation' => [],
                'quantity' => (int) ($item['qty'] ?? 1),
                'data' => $product,
                'data_hash' => md5((string) $item['id']),
                'line_subtotal' => $net, 'line_subtotal_tax' => $tax,
                'line_total' => $net, 'line_tax' => $tax,
                'line_tax_data' => ['subtotal' => [], 'total' => []],
            ];
        }

        return $this->items = $items;
    }

    private function t(string $k): float { return (float) (($this->r['totals'] ?? [])[$k] ?? 0); }

    /** @return list<array<string, mixed>> the request's discount lines (promotions) */
    private function discounts(): array { return array_values(array_filter((array) ($this->r['lines'] ?? []), static fn ($l) => ($l['type'] ?? '') === 'promotion')); }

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
    public function display_prices_including_tax() { return ($this->r['taxState'] ?? 'gross') === 'gross'; }
    public function get_shipping_total() { return $this->t('shipping'); }
    public function get_shipping_tax() { return $this->t('shippingTax'); }
    public function get_fee_total() { return array_sum(array_map(static fn ($f) => $f->amount, $this->fees)); }
    public function get_fee_tax() { return 0.0; }
    public function get_discount_total() { return -array_sum(array_map(static fn ($l) => (float) ($l['net'] ?? 0), $this->discounts())); }
    public function get_discount_tax() { return -array_sum(array_map(static fn ($l) => (float) ($l['tax'] ?? 0), $this->discounts())); }
    public function get_total_tax() { return $this->get_subtotal_tax() + $this->get_shipping_tax(); }
    public function get_taxes() { return (array) (($this->r['totals'] ?? [])['taxes'] ?? []); }
    public function get_cart_contents_taxes() { return $this->get_taxes(); }
    public function get_shipping_taxes() { return []; }
    public function get_tax_totals() { return []; }
    public function get_cart_hash() { return md5(json_encode(array_map(static fn ($i) => [$i['product_id'], $i['quantity']], $this->get_cart()))); }
    public function get_cart_subtotal($compound = false) { return wc_price($this->get_displayed_subtotal()); }
    public function get_cart_total() { return wc_price($this->get_cart_contents_total() + ($this->display_prices_including_tax() ? $this->get_cart_contents_tax() : 0)); }
    public function get_shipping_packages()
    {
        $c = Wp::$customer;

        return [['contents' => $this->get_cart(), 'contents_cost' => $this->get_cart_contents_total(), 'applied_coupons' => $this->get_applied_coupons(),
            'user' => ['ID' => get_current_user_id()],
            'destination' => ['country' => $c?->get_shipping_country() ?? '', 'state' => $c?->get_shipping_state() ?? '', 'postcode' => $c?->get_shipping_postcode() ?? '',
                'city' => $c?->get_shipping_city() ?? '', 'address' => $c?->get_shipping_address() ?? '', 'address_1' => $c?->get_shipping_address() ?? '', 'address_2' => '']]];
    }
    public function show_shipping() { return $this->needs_shipping(); }
    public function calculate_totals() {}
    public function calculate_fees() {}
    public function calculate_shipping() { return []; }
    public function get_coupons() { return []; }
    public function get_removed_cart_contents() { return []; }
    public function get_coupon_discount_totals() { return []; }
    public function get_total($context = 'view')
    {
        $total = $this->get_subtotal() + $this->get_subtotal_tax() + $this->get_shipping_total() + $this->get_shipping_tax() + $this->get_fee_total();

        return $context === 'edit' ? $total : wc_price($total);
    }
    public function needs_shipping() { foreach ($this->get_cart() as $i) { if ($i['data']->needs_shipping()) { return true; } } return false; }
    public function needs_payment() { return $this->get_total('edit') > 0; }
    public function get_customer() { return Wp::$customer; }
    public function get_applied_coupons() { return array_values(array_map('strval', (array) ($this->r['coupons'] ?? []))); }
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

/** A shipping method of the shop as WooCommerce's rate: method_id:instance_id, its cost where the shop knows it. */
class WC_Shipping_Rate
{
    /** @var array<string, mixed> */
    private array $meta = [];

    public function __construct(public string $id = '', public string $label = '', public $cost = 0, public $taxes = [], public string $method_id = '',
        public int|string $instance_id = 0, public string $uuid = '')
    {
    }

    public function get_id() { return $this->id; }
    public function get_label() { return $this->label; }
    public function get_cost() { return $this->cost; }
    public function get_taxes() { return $this->taxes; }
    public function get_shipping_tax() { return array_sum((array) $this->taxes); }
    public function get_method_id() { return $this->method_id; }
    public function get_instance_id() { return $this->instance_id; }
    public function set_cost($cost) { $this->cost = $cost; }
    public function set_label($label) { $this->label = (string) $label; }
    public function set_taxes($taxes) { $this->taxes = $taxes; }
    public function add_meta_data($key, $value) { $this->meta[(string) $key] = $value; }
    public function get_meta_data() { return $this->meta; }
}

/** A line of the placed order. */
final class WC_Order_Item_Product
{
    /** @param array<string, mixed> $line */
    public function __construct(private readonly array $line) {}

    public function get_id() { return $this->line['id']; }
    public function get_type() { return 'line_item'; }
    public function get_name() { return (string) $this->line['name']; }
    public function get_quantity() { return (int) $this->line['qty']; }
    public function get_product_id() { return Wp::id((string) ($this->line['productId'] ?? '')); }
    public function get_variation_id() { return 0; }
    public function get_product() { return WC_Product::$known[(string) $this->get_product_id()] ?? new WC_Product($this->line); }
    public function get_total() { return (float) $this->line['rowTotal']; }
    public function get_subtotal() { return $this->get_total(); }
    public function get_total_tax() { return (float) ($this->line['taxAmount'] ?? 0); }
    public function get_meta($key = '', $single = true) { $v = ((array) ($this->line['attributes'] ?? []))[(string) $key] ?? ''; return $single ? $v : [$v]; }
}

final class WC_Order_Item_Fee
{
    /** @param array<string, mixed> $line */
    public function __construct(private readonly array $line) {}

    public function get_id() { return $this->line['id']; }
    public function get_type() { return 'fee'; }
    public function get_name() { return (string) $this->line['name']; }
    public function get_amount() { return $this->get_total(); }
    public function get_total() { return (float) $this->line['rowTotal']; }
    public function get_total_tax() { return (float) ($this->line['taxAmount'] ?? 0); }
}

/**
 * The placed order. What an extension writes to it (meta data, notes) is kept by the bridge as the
 * order's custom field of that extension (data, comments): Shopware orders have no notes of their own.
 */
final class WC_Order
{
    /** @var array<string, WC_Order> */
    public static array $known = [];

    /** @var array<string, mixed> */
    private array $meta = [];

    /** @var array<string, mixed> what the extension wrote, read by the bridge */
    public array $written = [];

    /** @var list<string> */
    public array $notes = [];

    /** @param array<string, mixed> $r the request of order.placed */
    public function __construct(public readonly array $r)
    {
        foreach ((array) ($r['order']['customFields'] ?? []) as $field) {
            if (\is_array($field) && \is_array($field['data'] ?? null)) {
                $this->meta += $field['data']; // what the extensions of the bundle wrote before
            }
        }
        self::$known[(string) $r['order']['id']] = $this;
        self::$known[(string) Wp::id((string) $r['order']['id'])] = $this;
    }

    private function o(string $k): mixed { return $this->r['order'][$k] ?? null; }
    private function a(string $which, string $k): string { return (string) (($this->r[$which] ?? [])[$k] ?? ''); }

    public function get_id() { return Wp::id((string) $this->o('id')); }
    public function get_order_number() { return (string) $this->o('number'); }
    public function get_order_key() { return (string) ($this->o('deepLinkCode') ?? ''); }
    public function get_currency() { return (string) ($this->r['store']['currency'] ?? ''); }
    public function get_total($context = 'view') { return (float) $this->o('amountTotal'); }
    public function get_subtotal() { return (float) $this->o('positionPrice'); }
    public function get_total_tax($context = 'view') { return (float) $this->o('amountTotal') - (float) $this->o('amountNet'); }
    public function get_shipping_total($context = 'view') { return (float) $this->o('shippingTotal'); }
    public function get_shipping_method() { return (string) ($this->r['shippingMethod']['title'] ?? ''); }
    public function get_status($context = 'view')
    {
        return match ($this->o('state')) {
            'in_progress' => 'processing', 'completed' => 'completed', 'cancelled' => 'cancelled', default => 'pending',
        };
    }
    public function has_status($status) { return \in_array($this->get_status(), (array) $status, true); }
    public function get_customer_id() { return !empty($this->r['customer']['loggedIn']) ? (string) ($this->r['customer']['id'] ?? '') : 0; }
    public function get_user_id() { return $this->get_customer_id(); }
    public function get_billing_email() { return (string) ($this->r['customer']['email'] ?? ''); }
    public function get_billing_first_name() { return $this->a('billing', 'firstname') ?: (string) ($this->r['customer']['firstname'] ?? ''); }
    public function get_billing_last_name() { return $this->a('billing', 'lastname') ?: (string) ($this->r['customer']['lastname'] ?? ''); }
    public function get_billing_company() { return $this->a('billing', 'company'); }
    public function get_billing_phone() { return $this->a('billing', 'telephone'); }
    public function get_billing_country() { return $this->a('billing', 'country'); }
    public function get_billing_postcode() { return $this->a('billing', 'postcode'); }
    public function get_billing_city() { return $this->a('billing', 'city'); }
    public function get_billing_address_1() { return (string) ((($this->r['billing'] ?? [])['street'] ?? [])[0] ?? ''); }
    public function get_shipping_country() { return $this->a('shipping', 'country'); }
    public function get_shipping_postcode() { return $this->a('shipping', 'postcode'); }
    public function get_shipping_city() { return $this->a('shipping', 'city'); }
    public function get_shipping_address_1() { return (string) ((($this->r['shipping'] ?? [])['street'] ?? [])[0] ?? ''); }
    public function get_customer_note() { return (string) ($this->o('comment') ?? ''); }
    public function get_payment_method() { return Wp::gatewayId((array) ($this->r['payment'] ?? [])); }
    public function get_payment_method_title() { return (string) ($this->r['payment']['title'] ?? ''); }
    public function get_date_created() { $at = $this->o('createdAt'); return $at !== null ? new \DateTimeImmutable((string) $at) : null; }
    public function get_coupon_codes() { return array_values(array_map('strval', (array) ($this->r['coupons'] ?? []))); }

    /** @return array<string, WC_Order_Item_Product|WC_Order_Item_Fee> */
    public function get_items($types = 'line_item')
    {
        $out = [];
        foreach ((array) $this->o('lines') as $line) {
            $kind = self::kind($line);
            if ($kind !== null && \in_array($kind, (array) $types, true)) {
                $out[(string) $line['id']] = $kind === 'line_item' ? new WC_Order_Item_Product($line) : new WC_Order_Item_Fee($line);
            }
        }

        return $out;
    }

    /**
     * What a line of the order is in WooCommerce: a product (a good, or a gift another extension added at 0) is a
     * line item; a charge of an extension (its own or another platform's) is a fee; a reduction (a promotion,
     * another extension's discount) is part of the order's discount, as a coupon's is, and not a fee.
     */
    private static function kind(array $line): ?string
    {
        $type = (string) ($line['type'] ?? '');
        if ($type === 'product' || ($type === 'zx-port' && !empty($line['gift']))) {
            return 'line_item';
        }
        if ($type === 'zx-port' && (float) ($line['rowTotal'] ?? 0) >= 0) {
            return 'fee';
        }

        return null;
    }

    /** @return list<array<string, mixed>> the order's reductions: promotions and extensions' negative lines */
    private function reductions(): array
    {
        return array_values(array_filter((array) $this->o('lines'), static fn ($l) => ($l['type'] ?? '') === 'promotion'
            || (($l['type'] ?? '') === 'zx-port' && empty($l['gift']) && (float) ($l['rowTotal'] ?? 0) < 0)));
    }

    public function get_discount_total($context = 'view') { return -array_sum(array_map(static fn ($l) => (float) ($l['rowTotal'] ?? 0), $this->reductions())); }
    public function get_discount_tax($context = 'view') { return -array_sum(array_map(static fn ($l) => (float) ($l['taxAmount'] ?? 0), $this->reductions())); }
    public function get_total_discount($ex_tax = true) { return $ex_tax ? $this->get_discount_total() : $this->get_discount_total() + $this->get_discount_tax(); }

    public function get_fees() { return $this->get_items('fee'); }
    public function get_item_count() { return array_sum(array_map(static fn ($i) => $i->get_quantity(), $this->get_items())); }

    public function get_meta($key = '', $single = true, $context = 'view') { $v = $this->meta[(string) $key] ?? ''; return $single ? $v : ($v === '' ? [] : [$v]); }
    public function meta_exists($key = '') { return \array_key_exists((string) $key, $this->meta); }
    public function update_meta_data($key, $value, $meta_id = 0) { $this->meta[(string) $key] = $value; $this->written[(string) $key] = $value; }
    public function add_meta_data($key, $value, $unique = false) { if (!$unique || !$this->meta_exists($key)) { $this->update_meta_data($key, $value); } }
    public function delete_meta_data($key) { unset($this->meta[(string) $key]); $this->written[(string) $key] = null; }

    public function add_order_note($note, $is_customer_note = 0, $added_by_user = false)
    {
        $this->notes[] = (string) $note;

        return \count($this->notes);
    }

    public function save() { return $this->get_id(); }
}
