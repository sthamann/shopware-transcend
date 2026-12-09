<?php declare(strict_types=1);

// php zx/wpkit/tests/runtime.php [extension main file]: the WordPress runtime on its own (no shop needed).

require __DIR__ . '/../Wp.php';

use Zx\Wp\Wp;

$failed = 0;
$check = static function (string $what, bool $ok) use (&$failed): void {
    echo ($ok ? 'ok   ' : 'FAIL ') . $what . "\n";
    $failed += $ok ? 0 : 1;
};

$main = $argv[1] ?? __DIR__ . '/../../../tests/fixtures/woocommerce/wc-smart-fees/wc-smart-fees.php';
$options = [
    'wcsf_enabled' => ['type' => 'checkbox', 'default' => 'yes'],
    'wcsf_threshold' => ['type' => 'number', 'default' => '50'],
    'wcsf_label' => ['type' => 'text', 'default' => ''],
];
$config = ['wcsf_enabled' => false, 'wcsf_threshold' => 75.5];
Wp::$config = static fn (string $o) => $config[$o] ?? null;
Wp::boot($main, $options);

$check('boot: the extension registered its hooks on plugins_loaded', has_action('woocommerce_cart_calculate_fees') && has_action('woocommerce_check_cart_items'));
$check('boot: plugins_loaded and init were fired once', did_action('plugins_loaded') === 1 && did_action('init') === 1);
$settings = apply_filters('woocommerce_get_settings_products', [], 'wcsf');
$check('filter: the extension\'s settings section is what it declares', count($settings) === 7 && $settings[1]['id'] === 'wcsf_enabled');
$check('filter: another section is left alone', apply_filters('woocommerce_get_settings_products', ['x'], 'other') === ['x']);

$order = [];
add_action('zx_t', static function () use (&$order) { $order[] = 'late'; }, 20);
add_action('zx_t', static function () use (&$order) { $order[] = 'early'; }, 5);
add_action('zx_t', static function ($a, $b = null) use (&$order) { $order[] = 'args:' . $a . ':' . var_export($b, true); }, 10, 1);
do_action('zx_t', 'A', 'B');
$check('actions: by priority, each with as many arguments as it accepts', $order === ['early', 'args:A:NULL', 'late']);
add_filter('zx_f', static fn ($v) => $v . '1');
add_filter('zx_f', static fn ($v, $x) => $v . $x, 11, 2);
$check('filters: chained, extra arguments passed', apply_filters('zx_f', 'v', '2') === 'v12');
$cb = static fn ($v) => $v . 'x';
add_filter('zx_g', $cb);
remove_filter('zx_g', $cb);
$check('filters: a removed callback does not run', apply_filters('zx_g', 'v') === 'v');

$check('options: a checkbox the shop stores as false is "no"', get_option('wcsf_enabled') === 'no');
$check('options: a number of the shop\'s configuration', get_option('wcsf_threshold', 50) === '75.5');
$check('options: not set in the shop, the caller\'s default', get_option('wcsf_label', 'L') === 'L');
$check('options: not set and no default, the settings\' default', get_option('wcsf_label') === '');
update_option('wcsf_label', 'Fee');
$check('options: written in the request, read back', get_option('wcsf_label') === 'Fee');
$check('options: an option nobody knows is false', get_option('nobody') === false);

Wp::request(null, null, ['symbol' => '€', 'decimals' => 2, 'decimal' => ',', 'thousand' => '.', 'position' => 'right_space']);
$check('prices: wc_price in the request\'s currency', wp_strip_all_tags(wc_price(1234.5)) === "1.234,50\u{00A0}€");
$check('prices: wc_format_decimal', wc_format_decimal('4,956', 2) === '4.96' && wc_format_decimal('4.50', false, true) === '4.5');
wc_add_notice('No more than 10.', 'error');
wc_add_notice('Fine.');
$check('notices: counted by type', wc_notice_count('error') === 1 && wc_notice_count() === 2);
$check('notices: taken by the bridge once', count(Wp::takeNotices()) === 2 && Wp::takeNotices() === []);
$check('text: a translation is its msgid', __('Fee', 'd') === 'Fee' && sprintf(_n('%d item', '%d items', 2, 'd'), 2) === '2 items');
$check('text: escaping', esc_html('<b>"x"</b>') === '&lt;b&gt;&quot;x&quot;&lt;/b&gt;' && esc_url('javascript:alert(1)') === '');
$check('text: sanitize_title', sanitize_title('Small order fee (free from 50 €)') === 'small-order-fee-free-from-50-eur' || sanitize_title('Small order fee (free from 50 €)') === 'small-order-fee-free-from-50');
$check('request: no administrator, no AJAX', is_admin() === false && wp_doing_ajax() === false && current_user_can('manage_options') === false);

$rules = ['exempt_roles' => ['wholesale'], 'round_to' => 0.05];
$check('activation: run once at boot, what it writes are the defaults', get_option('wcsf_rules') === $rules && Wp::$installed === ['wcsf_rules' => $rules]);
$check('activation: add_option does not overwrite in a request', add_option('wcsf_rules', []) === false && get_option('wcsf_rules') === $rules);
Wp::$extra = ['wcsf_rules' => ['round_to' => 0.1]];
$check('options: the shop\'s JSON options before the activation defaults', get_option('wcsf_rules') === ['round_to' => 0.1]);
Wp::$extra = [];
$check('paths: the extension where WordPress keeps it', plugin_basename($main) === 'wc-smart-fees/wc-smart-fees.php' || str_ends_with(plugin_basename($main), '/wc-smart-fees.php'));
$check('core options: WooCommerce and the extension are the active plugins', \in_array('woocommerce/woocommerce.php', get_option('active_plugins'), true) && is_plugin_active('woocommerce/woocommerce.php'));
Wp::request(null, null, ['iso' => 'CHF', 'decimals' => 2, 'decimal' => '.', 'thousand' => "'", 'position' => 'left'], ['chosen_payment_method' => 'cod'], ['cod' => new WC_Payment_Gateway('cod', 'Cash on delivery')]);
$check('core options: the request\'s currency', get_option('woocommerce_currency') === 'CHF' && get_woocommerce_currency() === 'CHF');
$check('session: the payment method the customer chose', WC()->session->get('chosen_payment_method') === 'cod');
$check('gateways: the shop\'s payment method as WooCommerce\'s gateway', array_keys(WC()->payment_gateways()->get_available_payment_gateways()) === ['cod']);
$check('offline: an HTTP request is an error, as without a network', is_wp_error(wp_remote_get('https://example.com')));
$check('posts: a product the request does not know has no meta', get_post_meta(123, 'min_quantity', true) === '');
try {
    Wp::unsupported('wc_get_product_ids_on_sale');
    $check('unsupported: a missing function ends the hook', false);
} catch (\Zx\Wp\Unsupported $e) {
    $check('unsupported: a missing function ends the hook, named', str_contains($e->getMessage(), 'wc_get_product_ids_on_sale()'));
}

exit($failed === 0 ? 0 : 1);
