<?php
/**
 * The WordPress and WooCommerce functions the runtime provides, in the global namespace as WordPress
 * defines them. What they do in the host is stated where it differs from WordPress.
 */

use Zx\Wp\Wp;

// -- hooks -------------------------------------------------------------------------------------------

function add_action($hook, $callback, $priority = 10, $accepted_args = 1) { Wp::add((string) $hook, $callback, (int) $priority, (int) $accepted_args); return true; }
function add_filter($hook, $callback, $priority = 10, $accepted_args = 1) { Wp::add((string) $hook, $callback, (int) $priority, (int) $accepted_args); return true; }
function remove_action($hook, $callback, $priority = 10) { return Wp::remove((string) $hook, $callback, (int) $priority); }
function remove_filter($hook, $callback, $priority = 10) { return Wp::remove((string) $hook, $callback, (int) $priority); }
function do_action($hook, ...$args) { Wp::run((string) $hook, $args, false); }
function do_action_ref_array($hook, $args) { Wp::run((string) $hook, array_values((array) $args), false); }
function apply_filters($hook, $value, ...$args) { return Wp::run((string) $hook, array_merge([$value], $args), true); }
function apply_filters_ref_array($hook, $args) { return Wp::run((string) $hook, array_values((array) $args), true); }
function has_action($hook, $callback = false) { return Wp::has((string) $hook); }
function has_filter($hook, $callback = false) { return Wp::has((string) $hook); }
function did_action($hook) { return Wp::$done[(string) $hook] ?? 0; }
function doing_action($hook = null) { return $hook === null ? Wp::$current !== [] : in_array($hook, Wp::$current, true); }
function doing_filter($hook = null) { return doing_action($hook); }
function current_action() { return end(Wp::$current) ?: false; }
function current_filter() { return end(Wp::$current) ?: false; }
// activation: run once per worker when the host loads the extension, what it writes kept as defaults (Wp::boot)
function register_activation_hook($file, $callback) { add_action('activate_' . plugin_basename($file), $callback); }
// deactivation and uninstall are the app's: the shop removes the app and the host's data with it
function register_deactivation_hook($file, $callback) {}
function register_uninstall_hook($file, $callback) {}

// -- options -----------------------------------------------------------------------------------------

/** The extension's options are its configuration in the shop (Settings > Extensions); a WooCommerce option is the shop's. */
function get_option($option, $default = false) { return Wp::option((string) $option, $default); }
function update_option($option, $value, $autoload = null) { return Wp::write((string) $option, $value); }
function add_option($option, $value = '', $deprecated = '', $autoload = 'yes') { return Wp::write((string) $option, $value, true); }
function delete_option($option) { unset(Wp::$local[(string) $option]); return true; }
// transients live for the request in the host (a worker's memory is no cache the shop's nodes share)
function get_transient($name) { return Wp::$local['_transient_' . $name] ?? false; }
function set_transient($name, $value, $expiration = 0) { Wp::$local['_transient_' . $name] = $value; return true; }
function delete_transient($name) { unset(Wp::$local['_transient_' . $name]); return true; }

// -- the request -------------------------------------------------------------------------------------

function is_admin() { return false; }
function wp_doing_ajax() { return false; }
function wp_doing_cron() { return false; }
function is_cart() { return false; }
function is_checkout() { return false; }
function is_user_logged_in() { return Wp::$customer !== null && Wp::$customer->get_id() !== 0; }
function get_current_user_id() { return Wp::$customer !== null ? Wp::$customer->get_id() : 0; }
function current_user_can($capability, ...$args) { return false; }
function WC() { return WooCommerce::instance(); }
function wc_add_notice($message, $notice_type = 'success', $data = []) { Wp::$notices[] = ['message' => (string) $message, 'type' => (string) $notice_type, 'plugin' => Wp::owner()]; }
function wc_has_notice($message, $notice_type = 'success') { foreach (Wp::$notices as $n) { if ($n['message'] === $message && $n['type'] === $notice_type) { return true; } } return false; }
function wc_notice_count($notice_type = '') { return count(array_filter(Wp::$notices, static fn ($n) => $notice_type === '' || $n['type'] === $notice_type)); }
function wc_clear_notices() { Wp::$notices = []; }
function wc_get_order($order) { return $order instanceof WC_Order ? $order : (WC_Order::$known[(string) $order] ?? false); }
function wc_get_product($product) { return $product instanceof WC_Product ? $product : (WC_Product::$known[(string) $product] ?? null); }

// -- paths -------------------------------------------------------------------------------------------

function plugin_dir_path($file) { return rtrim(dirname((string) $file), '/') . '/'; }
function plugin_basename($file) { $file = wp_normalize_path((string) $file); $dir = wp_normalize_path(WP_PLUGIN_DIR); return str_starts_with($file, $dir . '/') ? substr($file, strlen($dir) + 1) : basename(dirname($file)) . '/' . basename($file); }
// the extension's own files are served by the app (Resources/public), not from a WordPress path
function plugin_dir_url($file) { return trailingslashit(plugins_url('', $file)); }
function plugins_url($path = '', $plugin = '') { $dir = $plugin !== '' ? dirname(plugin_basename($plugin)) : ''; return home_url('wp-content/plugins/' . ($dir !== '' && $dir !== '.' ? $dir . '/' : '') . ltrim((string) $path, '/')); }
function load_plugin_textdomain($domain, $deprecated = false, $path = false) { return false; }

// -- text: translation is the msgid (the extension's .mo files are not read) ----------------------------

if (!function_exists('__')) {
    function __(...$args)
    {
        // WordPress and Magento both name their translation __(): one process may carry both (a bundle of the port).
        // A WordPress extension's code (its callbacks, its loading) gets WordPress's, a Magento module's gets Magento's.
        $text = array_shift($args);
        $wordpress = \class_exists('Zx\\Wp\\Wp', false) && (!\class_exists('Zx\\Mg\\Mg', false) || \Zx\Wp\Wp::owner() !== null);
        if ($wordpress) {
            $domain = (string) ($args[0] ?? 'default');

            return apply_filters('gettext', (string) $text, (string) $text, $domain);
        }

        return new \Magento\Framework\Phrase((string) $text, isset($args[0]) && \is_array($args[0]) ? $args[0] : $args);
    }
}
function _x($text, $context, $domain = 'default') { return __($text, $domain); }
function _n($single, $plural, $number, $domain = 'default') { return (int) $number === 1 ? __($single, $domain) : __($plural, $domain); }
function _nx($single, $plural, $number, $context, $domain = 'default') { return _n($single, $plural, $number, $domain); }
function _e($text, $domain = 'default') { echo __($text, $domain); }
function esc_html__($text, $domain = 'default') { return esc_html(__($text, $domain)); }
function esc_attr__($text, $domain = 'default') { return esc_attr(__($text, $domain)); }
function esc_html_e($text, $domain = 'default') { echo esc_html__($text, $domain); }
function esc_attr_e($text, $domain = 'default') { echo esc_attr__($text, $domain); }
function esc_html($text) { return htmlspecialchars((string) $text, ENT_QUOTES, 'UTF-8', false); }
function esc_attr($text) { return htmlspecialchars((string) $text, ENT_QUOTES, 'UTF-8', false); }
function esc_url($url) { $url = (string) $url; return preg_match('~^(https?:|/|#|\?)~i', $url) ? htmlspecialchars($url, ENT_QUOTES, 'UTF-8', false) : ''; }
function esc_js($text) { return addslashes((string) $text); }
function wp_kses_post($text) { return strip_tags((string) $text, '<a><b><strong><em><i><br><p><span><ul><ol><li><small>'); }
function wp_strip_all_tags($text, $remove_breaks = false) { $t = trim(strip_tags(preg_replace('@<(script|style)[^>]*?>.*?</\\1>@si', '', (string) $text))); return $remove_breaks ? preg_replace('/[\r\n\t ]+/', ' ', $t) : $t; }
function sanitize_text_field($text) { return trim(preg_replace('/[\r\n\t ]+/', ' ', wp_strip_all_tags((string) $text))); }
function sanitize_key($key) { return preg_replace('/[^a-z0-9_\-]/', '', strtolower((string) $key)); }
function sanitize_title($title) { return trim(preg_replace('/[^a-z0-9]+/', '-', strtolower(remove_accents((string) $title))), '-'); }
function remove_accents($text) { return function_exists('iconv') ? (string) (@iconv('UTF-8', 'ASCII//TRANSLIT', (string) $text) ?: $text) : (string) $text; }
function absint($n) { return abs((int) $n); }
function wp_parse_args($args, $defaults = []) { if (is_object($args)) { $args = get_object_vars($args); } elseif (!is_array($args)) { parse_str((string) $args, $args); } return array_merge((array) $defaults, $args); }
function wp_json_encode($data, $options = 0, $depth = 512) { return json_encode($data, $options, $depth); }
function wp_unslash($value) { return is_array($value) ? array_map('wp_unslash', $value) : stripslashes((string) $value); }
function wc_clean($value) { return is_array($value) ? array_map('wc_clean', $value) : (is_scalar($value) ? sanitize_text_field($value) : $value); }
function wc_string_to_bool($value) { return is_bool($value) ? $value : ('yes' === strtolower((string) $value) || 1 === $value || 'true' === strtolower((string) $value) || '1' === $value); }
function wc_bool_to_string($value) { return wc_string_to_bool($value) ? 'yes' : 'no'; }

// -- numbers and prices: the shop's currency of the request ------------------------------------------

function get_woocommerce_currency_symbol($currency = '') { return Wp::$currency['symbol']; }
function wc_get_price_decimals() { return (int) Wp::$currency['decimals']; }
function wc_get_price_decimal_separator() { return Wp::$currency['decimal']; }
function wc_get_price_thousand_separator() { return Wp::$currency['thousand']; }
function wc_format_decimal($number, $dp = false, $trim_zeros = false) {
    $n = (float) str_replace(',', '.', (string) $number);
    $out = $dp === false ? (string) $n : number_format($n, (int) ($dp === '' ? wc_get_price_decimals() : $dp), '.', '');
    return $trim_zeros && str_contains($out, '.') ? rtrim(rtrim($out, '0'), '.') : $out;
}
function wc_price($price, $args = []) {
    $c = Wp::$currency;
    $amount = number_format(abs((float) $price), (int) $c['decimals'], $c['decimal'], $c['thousand']);
    $nbsp = "\u{00A0}";
    $formatted = match ($c['position']) { 'left' => $c['symbol'] . $amount, 'right' => $amount . $c['symbol'], 'left_space' => $c['symbol'] . $nbsp . $amount, default => $amount . $nbsp . $c['symbol'] };
    return '<span class="woocommerce-Price-amount amount"><bdi>' . ((float) $price < 0 ? '-' : '') . $formatted . '</bdi></span>';
}
function wc_round_tax_total($value, $precision = null) { return round((float) $value, $precision ?? wc_get_price_decimals()); }

// -- logging: the host's log -------------------------------------------------------------------------

function wc_get_logger() { return new WC_Logger(); }
