<?php declare(strict_types=1);

namespace Zx\Wp;

require_once __DIR__ . '/Wp.php';

/**
 * WooCommerce's side of the port contract (zx/portkit/Port.php): the WooCommerce extensions of a bundle,
 * loaded together in one WordPress, and the places of the contract as WooCommerce's hooks:
 *
 *   cart     woocommerce_before_calculate_totals, woocommerce_cart_calculate_fees, woocommerce_after_calculate_totals:
 *            each fee (WC_Cart::add_fee) is a line of the extension that added it
 *   check    woocommerce_update_cart_validation / woocommerce_add_to_cart_validation for each line,
 *            woocommerce_check_cart_items, woocommerce_after_checkout_validation (the notices are messages);
 *            woocommerce_available_payment_gateways and woocommerce_package_rates (the methods left)
 *   product  the quantity filters of the classic and the Store API quantity field
 *   order    woocommerce_checkout_create_order, woocommerce_new_order, woocommerce_checkout_order_created,
 *            woocommerce_checkout_order_processed, woocommerce_checkout_update_order_meta, extension by extension
 */
final class Port implements \Zx\Port\Platform
{
    /** @var array<string, array<string, mixed>> the bundle's extensions by WordPress's basename (folder/main.php) */
    private array $exts = [];

    public function __construct(array $extensions)
    {
        $mains = [];
        $options = [];
        $owner = [];
        foreach ($extensions as $ext) {
            $conf = (array) $ext['conf'];
            $main = $ext['dir'] . '/' . ltrim((string) $conf['main'], '/');
            $basename = basename(\dirname($main)) . '/' . basename($main);
            $this->exts[$basename] = $ext;
            $mains[] = $main;
            foreach ((array) ($conf['options'] ?? []) as $name => $spec) {
                $options[$name] ??= $spec;
                $owner[$name] ??= $basename;
            }
        }
        $exts = $this->exts;
        Wp::$config = static function (string $option) use ($exts, $options, $owner): mixed {
            $ext = $exts[$owner[$option] ?? ''] ?? null;

            return $ext !== null ? ($ext['config'])((string) $options[$option]['config']) : null;
        };
        Wp::$configWrite = null; // an option written in a request lives for the request (the shop's configuration is the merchant's)
        Wp::bootAll($mains, $options);
    }

    /** The request: WooCommerce's objects over it, with the extensions the merchant switched on. */
    private function begin(array $request, bool $cart): void
    {
        $on = [];
        foreach ($this->exts as $basename => $ext) {
            $on[$basename] = \Zx\Port\Port::active($ext);
        }
        Wp::$enabled = $on;
        Wp::$only = null;
        $extra = [];
        foreach ($this->exts as $ext) {
            $json = json_decode((string) ($ext['config'])('wpOptions'), true);
            $extra += \is_array($json) ? $json : [];
        }
        Wp::$extra = $extra;
        $store = (array) ($request['store'] ?? []);
        $locale = (string) ($store['locale'] ?? 'en_GB');
        $comma = !str_starts_with($locale, 'en');
        Wp::$site = (string) ($store['url'] ?? '');
        Wp::$locale = $locale;
        $gateways = [];
        foreach ((array) ($request['paymentMethods'] ?? []) as $m) {
            $g = new \WC_Payment_Gateway(Wp::gatewayId($m), (string) ($m['title'] ?? ''), (string) ($m['id'] ?? ''));
            $g->chosen = ($m['id'] ?? null) === ($request['payment']['id'] ?? false);
            $gateways[$g->id] = $g;
        }
        $session = [];
        if (!empty($request['payment'])) {
            $session['chosen_payment_method'] = Wp::gatewayId((array) $request['payment']);
        }
        if (!empty($request['shippingMethod'])) {
            $session['chosen_shipping_methods'] = [Wp::rateId((array) $request['shippingMethod'])];
        }
        Wp::$gross = ($request['taxState'] ?? 'gross') === 'gross';
        Wp::request($cart ? new \WC_Cart($request) : null, new \WC_Customer($request), [
            'symbol' => (string) ($store['symbol'] ?? '€'), 'iso' => (string) ($store['currency'] ?? 'EUR'), 'decimals' => (int) ($store['decimals'] ?? 2),
            'decimal' => $comma ? ',' : '.', 'thousand' => $comma ? '.' : ',', 'position' => $comma ? 'right_space' : 'left',
        ], $session, $gateways);
        Wp::$request = $request;
    }

    /** The extension id of a basename (the bundle's id of the extension). */
    private function port(?string $basename): string
    {
        return (string) ($this->exts[(string) $basename]['id'] ?? array_values($this->exts)[0]['id']);
    }

    /** @return list<array{port: string, type: string, text: string}> */
    private function notices(): array
    {
        $out = [];
        foreach (Wp::takeNotices() as $n) {
            $text = trim(wp_kses((string) $n['message'], ['strong' => [], 'b' => [], 'em' => [], 'i' => [], 'br' => []]));
            $out[] = ['port' => $this->port($n['plugin'] ?? null), 'type' => $n['type'] === 'error' ? 'error' : ($n['type'] === 'success' ? 'success' : 'notice'), 'text' => $text];
        }

        return $out;
    }

    public function cart(array $request): array
    {
        $this->begin($request, true);
        $cart = Wp::$cart;
        do_action('woocommerce_before_calculate_totals', $cart);
        do_action('woocommerce_cart_calculate_fees', $cart);
        do_action('woocommerce_after_calculate_totals', $cart);
        $lines = [];
        foreach ($cart->get_fees() as $fee) {
            // a taxable fee is net, as in WooCommerce, and taxed like the cart's goods (in proportion to their rates)
            $lines[] = ['port' => $this->port($fee->plugin), 'code' => $fee->id, 'label' => $fee->name, 'amount' => $fee->amount, 'tax' => $fee->taxable ? 'goods' : 'none'];
        }

        return ['lines' => $lines, 'messages' => $this->notices()];
    }

    public function check(array $request): array
    {
        $this->begin($request, true);
        $cart = Wp::$cart;
        // each line as WooCommerce checks a quantity the customer sets: a false answer without a notice of its own is one
        foreach ($cart->get_cart() as $key => $values) {
            $before = \count(Wp::$notices);
            $ok = true;
            if (Wp::has('woocommerce_update_cart_validation')) {
                $ok = apply_filters('woocommerce_update_cart_validation', true, $key, $values, $values['quantity']);
            } elseif (Wp::has('woocommerce_add_to_cart_validation')) {
                $ok = apply_filters('woocommerce_add_to_cart_validation', true, $values['product_id'], $values['quantity'], $values['variation_id'], $values['variation']);
            }
            if (!$ok && \count(Wp::$notices) === $before) {
                wc_add_notice(sprintf('%s cannot be bought in this quantity.', $values['data']->get_name()), 'error');
            }
        }
        do_action('woocommerce_check_cart_items');
        if (Wp::has('woocommerce_after_checkout_validation')) {
            // the checkout's posted data, as WooCommerce's checkout collects it from the form
            $c = Wp::$customer;
            $data = ['billing_email' => $c->get_email(), 'billing_first_name' => $c->get_first_name(), 'billing_last_name' => $c->get_last_name(),
                'billing_country' => $c->get_billing_country(), 'billing_postcode' => $c->get_billing_postcode(), 'billing_city' => $c->get_billing_city(),
                'billing_address_1' => $c->get_billing_address(), 'billing_phone' => $c->get_billing_phone(), 'billing_company' => $c->get_billing_company(),
                'shipping_country' => $c->get_shipping_country(), 'shipping_postcode' => $c->get_shipping_postcode(), 'shipping_city' => $c->get_shipping_city(),
                'shipping_address_1' => $c->get_shipping_address(), 'order_comments' => (string) ($request['checkout']['comment'] ?? ''),
                'payment_method' => (string) (WC()->session->get('chosen_payment_method') ?? '')] + (array) ($request['checkout']['fields'] ?? []);
            $errors = new \WP_Error();
            do_action('woocommerce_after_checkout_validation', $data, $errors);
            foreach ($errors->get_error_messages() as $m) {
                wc_add_notice($m, 'error');
            }
        }
        $payments = null;
        if (Wp::has('woocommerce_available_payment_gateways')) {
            $left = (array) apply_filters('woocommerce_available_payment_gateways', Wp::$gateways);
            $payments = array_values(array_map(static fn ($g) => $g->uuid, array_filter($left, static fn ($g) => $g instanceof \WC_Payment_Gateway)));
        }
        $shipping = null;
        if (Wp::has('woocommerce_package_rates')) {
            $rates = [];
            foreach ((array) ($request['shippingMethods'] ?? []) as $m) {
                $id = Wp::rateId($m);
                [$method, $instance] = explode(':', $id, 2);
                $rates[$id] = new \WC_Shipping_Rate($id, (string) ($m['title'] ?? ''), (string) ($m['price'] ?? 0), [], $method, $instance, (string) ($m['id'] ?? ''));
            }
            $package = $cart->get_shipping_packages()[0];
            $left = (array) apply_filters('woocommerce_package_rates', $rates, $package);
            $shipping = array_values(array_map(static fn ($r) => $r->uuid, array_filter($left, static fn ($r) => $r instanceof \WC_Shipping_Rate)));
        }

        return ['messages' => $this->notices(), 'payments' => $payments, 'shipping' => $shipping];
    }

    public const QUANTITY = ['woocommerce_quantity_input_args', 'woocommerce_quantity_input_min', 'woocommerce_quantity_input_max',
        'woocommerce_quantity_input_step', 'woocommerce_store_api_product_quantity_minimum', 'woocommerce_store_api_product_quantity_maximum',
        'woocommerce_store_api_product_quantity_multiple_of'];

    public function product(array $request, array $product): ?array
    {
        if (array_filter(self::QUANTITY, [Wp::class, 'has']) === []) {
            return null;
        }
        $this->begin($request, false);
        $p = !empty($product['parentId']) ? new \WC_Product_Variation($product) : new \WC_Product($product);
        Wp::$post = $p->get_id();
        try {
            $min = apply_filters('woocommerce_quantity_input_min', $p->get_min_purchase_quantity(), $p);
            $max = apply_filters('woocommerce_quantity_input_max', $p->get_max_purchase_quantity(), $p);
            $step = apply_filters('woocommerce_quantity_input_step', (int) ($product['purchaseSteps'] ?? 1) ?: 1, $p);
            $args = apply_filters('woocommerce_quantity_input_args', ['input_value' => $min, 'min_value' => $min, 'max_value' => $max, 'step' => $step], $p);
            $min = apply_filters('woocommerce_store_api_product_quantity_minimum', $args['min_value'] ?? $min, $p, null);
            $max = apply_filters('woocommerce_store_api_product_quantity_maximum', $args['max_value'] ?? $max, $p, null);
            $step = apply_filters('woocommerce_store_api_product_quantity_multiple_of', $args['step'] ?? $step, $p, null);
        } finally {
            Wp::$post = null;
        }
        $max = (int) $max;

        return ['minPurchase' => max(1, (int) $min), 'purchaseSteps' => max(1, (int) $step), 'maxPurchase' => $max > 0 ? $max : null];
    }

    public const ORDER_HOOKS = ['woocommerce_checkout_create_order', 'woocommerce_new_order', 'woocommerce_checkout_order_created',
        'woocommerce_checkout_update_order_meta', 'woocommerce_checkout_order_processed'];

    public function order(array $request): array
    {
        $ports = [];
        $messages = [];
        foreach ($this->exts as $basename => $ext) {
            if (!\Zx\Port\Port::active($ext)) {
                continue;
            }
            // extension by extension, each on its own WC_Order: what it writes is its own custom field of the order
            $this->begin($request, false);
            Wp::$only = $basename;
            $order = new \WC_Order($request);
            $posted = ['order_comments' => (string) ($request['checkout']['comment'] ?? '')] + (array) ($request['checkout']['fields'] ?? []);
            do_action('woocommerce_checkout_create_order', $order, $posted);
            do_action('woocommerce_new_order', $order->get_id(), $order);
            do_action('woocommerce_checkout_order_created', $order);
            do_action('woocommerce_checkout_update_order_meta', $order->get_id(), $posted);
            do_action('woocommerce_checkout_order_processed', $order->get_id(), $posted, $order);
            // update_post_meta() on the order's id, as extensions written before HPOS keep their order data
            $data = $order->written + (array) (Wp::$metaWrites[(string) $order->get_id()] ?? []);
            $ports[(string) $ext['id']] = ['data' => $data, 'comments' => $order->notes];
            $messages = array_merge($messages, $this->notices());
        }
        Wp::$only = null;

        return ['ports' => $ports, 'messages' => $messages];
    }
}
