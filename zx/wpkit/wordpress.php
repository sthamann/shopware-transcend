<?php
/**
 * WordPress's own API, as a storefront request of the shop has it (headless): there is no wp-admin, no
 * theme, no other site, no users besides the shop's customer, and the host makes no HTTP requests or
 * cron jobs for the extension. What a function does where that differs from WordPress is said next to it;
 * where WordPress would render, enqueue or redirect, nothing happens, as nothing would be shown.
 *
 * Loaded after functions.php (hooks, options, WooCommerce's functions); defines nothing the extension or
 * WordPress's other files define (each function is guarded, as an extension that bundles a polyfill
 * may define one first).
 */

use Zx\Wp\Wp;

// -- errors --------------------------------------------------------------------------------------------

if (!function_exists('is_wp_error')) { function is_wp_error($thing) { return $thing instanceof WP_Error; } }
if (!function_exists('_deprecated_function')) { function _deprecated_function($function, $version, $replacement = '') { Wp::note('deprecated', (string) $function); } }
if (!function_exists('_deprecated_argument')) { function _deprecated_argument($function, $version, $message = '') { Wp::note('deprecated', (string) $function); } }
if (!function_exists('_deprecated_hook')) { function _deprecated_hook($hook, $version, $replacement = '', $message = '') { Wp::note('deprecated', (string) $hook); } }
if (!function_exists('_deprecated_file')) { function _deprecated_file($file, $version, $replacement = '', $message = '') {} }
if (!function_exists('_doing_it_wrong')) { function _doing_it_wrong($function, $message, $version) { Wp::note('doing_it_wrong', (string) $function); } }
if (!function_exists('wc_doing_it_wrong')) { function wc_doing_it_wrong($function, $message, $version) { Wp::note('doing_it_wrong', (string) $function); } }
// wp_die() ends a WordPress request with a page; in the host it ends the hook with an error the bus reports
if (!function_exists('wp_die')) { function wp_die($message = '', $title = '', $args = []) { throw new \Zx\Wp\Halt(is_wp_error($message) ? $message->get_error_message() : wp_strip_all_tags((string) $message)); } }
if (!function_exists('wp_send_json')) { function wp_send_json($response, $status_code = null, $flags = 0) { throw new \Zx\Wp\Halt('wp_send_json: an AJAX answer; the host serves no AJAX of the extension'); } }
if (!function_exists('wp_send_json_success')) { function wp_send_json_success($value = null, $status_code = null, $flags = 0) { wp_send_json($value); } }
if (!function_exists('wp_send_json_error')) { function wp_send_json_error($value = null, $status_code = null, $flags = 0) { wp_send_json($value); } }
if (!function_exists('status_header')) { function status_header($code, $description = '') {} }
if (!function_exists('nocache_headers')) { function nocache_headers() {} }
if (!function_exists('wp_redirect')) { function wp_redirect($location, $status = 302, $x_redirect_by = 'WordPress') { return false; } }
if (!function_exists('wp_safe_redirect')) { function wp_safe_redirect($location, $status = 302, $x_redirect_by = 'WordPress') { return false; } }

// -- text and formatting --------------------------------------------------------------------------------

if (!function_exists('trailingslashit')) { function trailingslashit($value) { return untrailingslashit($value) . '/'; } }
if (!function_exists('untrailingslashit')) { function untrailingslashit($value) { return rtrim((string) $value, '/\\'); } }
if (!function_exists('wp_normalize_path')) { function wp_normalize_path($path) { $p = preg_replace('|(?<=.)/+|', '/', str_replace('\\', '/', (string) $path)); return ':' === substr($p, 1, 1) ? ucfirst($p) : $p; } }
if (!function_exists('wp_kses')) {
    function wp_kses($content, $allowed_html, $allowed_protocols = []) {
        $tags = is_array($allowed_html) ? array_keys($allowed_html) : ['a', 'b', 'strong', 'em', 'i', 'br', 'p', 'span'];
        return strip_tags((string) $content, $tags === [] ? '' : '<' . implode('><', $tags) . '>');
    }
}
if (!function_exists('wp_kses_data')) { function wp_kses_data($data) { return wp_kses($data, ['a' => [], 'b' => [], 'strong' => [], 'em' => [], 'i' => []]); } }
if (!function_exists('wp_kses_allowed_html')) { function wp_kses_allowed_html($context = '') { return ['a' => ['href' => true], 'b' => [], 'strong' => [], 'em' => [], 'i' => [], 'br' => [], 'p' => [], 'span' => ['class' => true]]; } }
if (!function_exists('esc_url_raw')) { function esc_url_raw($url, $protocols = null) { return preg_match('~^(https?:|/|#|\?)~i', (string) $url) ? (string) $url : ''; } }
if (!function_exists('sanitize_url')) { function sanitize_url($url, $protocols = null) { return esc_url_raw($url); } }
if (!function_exists('esc_textarea')) { function esc_textarea($text) { return htmlspecialchars((string) $text, ENT_QUOTES, 'UTF-8'); } }
if (!function_exists('esc_sql')) { function esc_sql($data) { return is_array($data) ? array_map('esc_sql', $data) : addslashes((string) $data); } }
if (!function_exists('esc_xml')) { function esc_xml($text) { return htmlspecialchars((string) $text, ENT_XML1 | ENT_QUOTES, 'UTF-8'); } }
if (!function_exists('esc_html_x')) { function esc_html_x($text, $context, $domain = 'default') { return esc_html(_x($text, $context, $domain)); } }
if (!function_exists('esc_attr_x')) { function esc_attr_x($text, $context, $domain = 'default') { return esc_attr(_x($text, $context, $domain)); } }
if (!function_exists('_ex')) { function _ex($text, $context, $domain = 'default') { echo _x($text, $context, $domain); } }
if (!function_exists('_n_noop')) { function _n_noop($singular, $plural, $domain = null) { return ['singular' => $singular, 'plural' => $plural, 'domain' => $domain]; } }
if (!function_exists('translate_nooped_plural')) { function translate_nooped_plural($nooped, $count, $domain = 'default') { return (int) $count === 1 ? $nooped['singular'] : $nooped['plural']; } }
if (!function_exists('translate')) { function translate($text, $domain = 'default') { return (string) $text; } }
if (!function_exists('is_email')) { function is_email($email, $deprecated = false) { return filter_var((string) $email, FILTER_VALIDATE_EMAIL) !== false ? (string) $email : false; } }
if (!function_exists('sanitize_email')) { function sanitize_email($email) { return (string) (filter_var(trim((string) $email), FILTER_SANITIZE_EMAIL) ?: ''); } }
if (!function_exists('sanitize_file_name')) { function sanitize_file_name($name) { return trim(preg_replace('/[^A-Za-z0-9._-]+/', '-', (string) $name), '-'); } }
if (!function_exists('sanitize_html_class')) { function sanitize_html_class($class, $fallback = '') { $c = preg_replace('|[^A-Za-z0-9_-]|', '', (string) $class); return $c === '' ? $fallback : $c; } }
if (!function_exists('sanitize_textarea_field')) { function sanitize_textarea_field($text) { return trim(wp_strip_all_tags((string) $text)); } }
if (!function_exists('sanitize_title_with_dashes')) { function sanitize_title_with_dashes($title, $raw = '', $context = 'display') { return sanitize_title($title); } }
if (!function_exists('wp_specialchars_decode')) { function wp_specialchars_decode($text, $quote_style = ENT_NOQUOTES) { return htmlspecialchars_decode((string) $text, ENT_QUOTES); } }
if (!function_exists('_wp_specialchars')) { function _wp_specialchars($text, $quote_style = ENT_NOQUOTES, $charset = false, $double_encode = false) { return htmlspecialchars((string) $text, ENT_QUOTES, 'UTF-8', (bool) $double_encode); } }
if (!function_exists('wptexturize')) { function wptexturize($text, $reset = false) { return (string) $text; } }
if (!function_exists('wpautop')) { function wpautop($text, $br = true) { $t = trim((string) $text); return $t === '' ? '' : '<p>' . preg_replace('/\n\s*\n/', "</p>\n<p>", $br ? nl2br($t, false) : $t) . "</p>\n"; } }
if (!function_exists('wp_trim_words')) { function wp_trim_words($text, $num_words = 55, $more = null) { $w = preg_split('/\s+/', trim(wp_strip_all_tags((string) $text))); return count($w) > $num_words ? implode(' ', array_slice($w, 0, $num_words)) . ($more ?? '&hellip;') : implode(' ', $w); } }
if (!function_exists('size_format')) { function size_format($bytes, $decimals = 0) { foreach (['TB' => 1 << 40, 'GB' => 1 << 30, 'MB' => 1 << 20, 'KB' => 1 << 10, 'B' => 1] as $u => $m) { if ((float) $bytes >= $m) { return number_format_i18n((float) $bytes / $m, $decimals) . ' ' . $u; } } return false; } }
if (!function_exists('number_format_i18n')) { function number_format_i18n($number, $decimals = 0) { return number_format((float) $number, (int) $decimals, wc_get_price_decimal_separator(), wc_get_price_thousand_separator()); } }
if (!function_exists('wp_rand')) { function wp_rand($min = null, $max = null) { return random_int((int) ($min ?? 0), (int) ($max ?? 4294967295)); } }
if (!function_exists('wp_generate_password')) { function wp_generate_password($length = 12, $special_chars = true, $extra_special_chars = false) { return substr(bin2hex(random_bytes((int) $length)), 0, (int) $length); } }
if (!function_exists('wp_generate_uuid4')) { function wp_generate_uuid4() { $d = random_bytes(16); $d[6] = chr(ord($d[6]) & 0x0f | 0x40); $d[8] = chr(ord($d[8]) & 0x3f | 0x80); return vsprintf('%s%s-%s-%s-%s-%s%s%s', str_split(bin2hex($d), 4)); } }
if (!function_exists('wp_unique_id')) { function wp_unique_id($prefix = '') { static $n = 0; return $prefix . (string) ++$n; } }
if (!function_exists('wp_hash')) { function wp_hash($data, $scheme = 'auth', $algo = 'md5') { return hash_hmac($algo, (string) $data, Wp::salt()); } }
if (!function_exists('wp_salt')) { function wp_salt($scheme = 'auth') { return Wp::salt(); } }
if (!function_exists('wp_list_pluck')) { function wp_list_pluck($list, $field, $index_key = null) { $out = []; foreach ((array) $list as $k => $v) { $val = is_object($v) ? ($v->$field ?? null) : ($v[$field] ?? null); if ($index_key === null) { $out[$k] = $val; } else { $out[is_object($v) ? $v->$index_key : $v[$index_key]] = $val; } } return $out; } }
if (!function_exists('wp_list_filter')) { function wp_list_filter($list, $args = [], $operator = 'AND') { return array_filter((array) $list, static function ($v) use ($args, $operator) { $hits = 0; foreach ($args as $k => $want) { $hits += (is_object($v) ? ($v->$k ?? null) : ($v[$k] ?? null)) == $want ? 1 : 0; } return strtoupper($operator) === 'OR' ? $hits > 0 : (strtoupper($operator) === 'NOT' ? $hits === 0 : $hits === count($args)); }); } }
if (!function_exists('wp_array_slice_assoc')) { function wp_array_slice_assoc($array, $keys) { return array_intersect_key((array) $array, array_flip((array) $keys)); } }
if (!function_exists('wp_is_numeric_array')) { function wp_is_numeric_array($data) { return is_array($data) && array_keys($data) === range(0, count($data) - 1); } }
if (!function_exists('map_deep')) { function map_deep($value, $callback) { return is_array($value) ? array_map(static fn ($v) => map_deep($v, $callback), $value) : (is_object($value) ? $value : $callback($value)); } }
if (!function_exists('wp_parse_url')) { function wp_parse_url($url, $component = -1) { return parse_url((string) $url, $component); } }
if (!function_exists('wp_parse_str')) { function wp_parse_str($input_string, &$result) { parse_str((string) $input_string, $result); } }
if (!function_exists('wp_parse_list')) { function wp_parse_list($input_list) { return is_array($input_list) ? $input_list : array_values(array_filter(preg_split('/[\s,]+/', (string) $input_list))); } }
if (!function_exists('wp_parse_id_list')) { function wp_parse_id_list($input_list) { return array_values(array_unique(array_map('absint', wp_parse_list($input_list)))); } }
if (!function_exists('wp_validate_boolean')) { function wp_validate_boolean($var) { return is_bool($var) ? $var : (is_string($var) && 'false' === strtolower($var) ? false : (bool) $var); } }
if (!function_exists('wp_check_invalid_utf8')) { function wp_check_invalid_utf8($text, $strip = false) { return mb_check_encoding((string) $text, 'UTF-8') ? (string) $text : ''; } }
if (!function_exists('maybe_serialize')) { function maybe_serialize($data) { return is_array($data) || is_object($data) ? serialize($data) : $data; } }
if (!function_exists('maybe_unserialize')) { function maybe_unserialize($data) { return is_string($data) && is_serialized($data) ? @unserialize(trim($data), ['allowed_classes' => false]) : $data; } }
if (!function_exists('is_serialized')) { function is_serialized($data, $strict = true) { return is_string($data) && preg_match('/^(?:[aOs]:\d+:|[bid]:[^;]*;|N;)/', trim($data)) === 1; } }
if (!function_exists('add_query_arg')) {
    function add_query_arg(...$args) {
        $url = is_array($args[0]) ? ($args[1] ?? '') : ($args[2] ?? '');
        $add = is_array($args[0]) ? $args[0] : [$args[0] => $args[1] ?? null];
        [$base, $query] = array_pad(explode('?', (string) $url, 2), 2, '');
        parse_str($query, $q);
        foreach ($add as $k => $v) { if ($v === false || $v === null) { unset($q[$k]); } else { $q[$k] = $v; } }
        return $base . ($q !== [] ? '?' . http_build_query($q) : '');
    }
}
if (!function_exists('remove_query_arg')) { function remove_query_arg($key, $query = false) { $add = []; foreach ((array) $key as $k) { $add[$k] = false; } return add_query_arg($add, (string) $query); } }

// -- dates: the host's clock, in UTC as the shop stores them ---------------------------------------------

if (!function_exists('current_time')) { function current_time($type, $gmt = 0) { return match ($type) { 'mysql' => gmdate('Y-m-d H:i:s'), 'timestamp', 'U' => time(), default => gmdate((string) $type) }; } }
if (!function_exists('current_datetime')) { function current_datetime() { return new DateTimeImmutable('now', new DateTimeZone('UTC')); } }
if (!function_exists('wp_timezone')) { function wp_timezone() { return new DateTimeZone('UTC'); } }
if (!function_exists('wp_timezone_string')) { function wp_timezone_string() { return 'UTC'; } }
if (!function_exists('date_i18n')) { function date_i18n($format, $timestamp_with_offset = false, $gmt = false) { return gmdate((string) $format, $timestamp_with_offset === false ? time() : (int) $timestamp_with_offset); } }
if (!function_exists('wp_date')) { function wp_date($format, $timestamp = null, $timezone = null) { return gmdate((string) $format, $timestamp ?? time()); } }
if (!function_exists('mysql2date')) { function mysql2date($format, $date, $translate = true) { $t = strtotime((string) $date . ' UTC'); return $t === false ? false : ('G' === $format || 'U' === $format ? $t : gmdate((string) $format, $t)); } }
if (!function_exists('human_time_diff')) { function human_time_diff($from, $to = 0) { $d = abs(($to ?: time()) - (int) $from); foreach (['year' => 31536000, 'month' => 2592000, 'week' => 604800, 'day' => 86400, 'hour' => 3600, 'min' => 60] as $u => $s) { if ($d >= $s) { $n = (int) round($d / $s); return $n . ' ' . $u . ($n > 1 ? 's' : ''); } } return $d . ' secs'; } }

// -- the site: the shop's sales channel ---------------------------------------------------------------------

if (!function_exists('home_url')) { function home_url($path = '', $scheme = null) { return rtrim(Wp::$site, '/') . '/' . ltrim((string) $path, '/'); } }
if (!function_exists('get_home_url')) { function get_home_url($blog_id = null, $path = '', $scheme = null) { return home_url($path); } }
if (!function_exists('site_url')) { function site_url($path = '', $scheme = null) { return home_url($path); } }
if (!function_exists('get_site_url')) { function get_site_url($blog_id = null, $path = '', $scheme = null) { return home_url($path); } }
if (!function_exists('network_home_url')) { function network_home_url($path = '', $scheme = null) { return home_url($path); } }
if (!function_exists('network_site_url')) { function network_site_url($path = '', $scheme = null) { return home_url($path); } }
// the shop's administration, not WordPress's
if (!function_exists('admin_url')) { function admin_url($path = '', $scheme = 'admin') { return home_url('admin#/' . ltrim((string) $path, '/')); } }
if (!function_exists('network_admin_url')) { function network_admin_url($path = '', $scheme = 'admin') { return admin_url($path); } }
if (!function_exists('self_admin_url')) { function self_admin_url($path = '', $scheme = 'admin') { return admin_url($path); } }
if (!function_exists('content_url')) { function content_url($path = '') { return home_url('wp-content/' . ltrim((string) $path, '/')); } }
if (!function_exists('includes_url')) { function includes_url($path = '', $scheme = null) { return home_url('wp-includes/' . ltrim((string) $path, '/')); } }
if (!function_exists('wp_login_url')) { function wp_login_url($redirect = '', $force_reauth = false) { return home_url('account/login'); } }
if (!function_exists('wp_logout_url')) { function wp_logout_url($redirect = '') { return home_url('account/logout'); } }
if (!function_exists('set_url_scheme')) { function set_url_scheme($url, $scheme = null) { return (string) $url; } }
if (!function_exists('is_ssl')) { function is_ssl() { return str_starts_with(Wp::$site, 'https:'); } }
if (!function_exists('get_bloginfo')) {
    function get_bloginfo($show = '', $filter = 'raw') {
        return match ((string) $show) {
            'url', 'wpurl', 'siteurl', 'home' => untrailingslashit(home_url()), 'charset' => 'UTF-8', 'language' => str_replace('_', '-', get_locale()),
            'version' => '6.7', 'admin_email' => (string) get_option('admin_email', ''), 'description' => '', default => (string) get_option('blogname', ''),
        };
    }
}
if (!function_exists('get_locale')) { function get_locale() { return Wp::$locale; } }
if (!function_exists('get_user_locale')) { function get_user_locale($user = 0) { return Wp::$locale; } }
if (!function_exists('determine_locale')) { function determine_locale() { return Wp::$locale; } }
if (!function_exists('switch_to_locale')) { function switch_to_locale($locale) { return false; } }
if (!function_exists('restore_previous_locale')) { function restore_previous_locale() { return false; } }
if (!function_exists('get_available_languages')) { function get_available_languages($dir = null) { return []; } }
if (!function_exists('is_rtl')) { function is_rtl() { return false; } }
if (!function_exists('wp_get_environment_type')) { function wp_get_environment_type() { return 'production'; } }
if (!function_exists('is_customize_preview')) { function is_customize_preview() { return false; } }
if (!function_exists('wp_is_json_request')) { function wp_is_json_request() { return false; } }
if (!function_exists('wp_is_rest_endpoint')) { function wp_is_rest_endpoint() { return false; } }
if (!function_exists('wp_installing')) { function wp_installing($is_installing = null) { return false; } }
if (!function_exists('wp_get_referer')) { function wp_get_referer() { return false; } }
if (!function_exists('wp_get_raw_referer')) { function wp_get_raw_referer() { return false; } }

// -- one site: no network -------------------------------------------------------------------------------

if (!function_exists('is_multisite')) { function is_multisite() { return false; } }
if (!function_exists('is_main_site')) { function is_main_site($site_id = null, $network_id = null) { return true; } }
if (!function_exists('is_network_admin')) { function is_network_admin() { return false; } }
if (!function_exists('is_user_admin')) { function is_user_admin() { return false; } }
if (!function_exists('is_blog_admin')) { function is_blog_admin() { return false; } }
if (!function_exists('get_current_blog_id')) { function get_current_blog_id() { return 1; } }
if (!function_exists('get_current_network_id')) { function get_current_network_id() { return 1; } }
if (!function_exists('get_blog_count')) { function get_blog_count($network_id = null) { return 1; } }
if (!function_exists('get_sites')) { function get_sites($args = []) { return []; } }
if (!function_exists('get_blog_details')) { function get_blog_details($fields = null, $get_all = true) { return false; } }
if (!function_exists('switch_to_blog')) { function switch_to_blog($new_blog_id, $deprecated = null) { return true; } }
if (!function_exists('restore_current_blog')) { function restore_current_blog() { return true; } }
if (!function_exists('ms_is_switched')) { function ms_is_switched() { return false; } }
// a network's options are the site's
if (!function_exists('get_site_option')) { function get_site_option($option, $default = false, $deprecated = true) { return get_option($option, $default); } }
if (!function_exists('add_site_option')) { function add_site_option($option, $value) { return add_option($option, $value); } }
if (!function_exists('update_site_option')) { function update_site_option($option, $value) { return update_option($option, $value); } }
if (!function_exists('delete_site_option')) { function delete_site_option($option) { return delete_option($option); } }
if (!function_exists('get_network_option')) { function get_network_option($network_id, $option, $default = false) { return get_option($option, $default); } }
if (!function_exists('update_network_option')) { function update_network_option($network_id, $option, $value) { return update_option($option, $value); } }
if (!function_exists('delete_network_option')) { function delete_network_option($network_id, $option) { return delete_option($option); } }
if (!function_exists('get_blog_option')) { function get_blog_option($id, $option, $default = false) { return get_option($option, $default); } }
if (!function_exists('add_blog_option')) { function add_blog_option($id, $option, $value) { return add_option($option, $value); } }
if (!function_exists('update_blog_option')) { function update_blog_option($id, $option, $value, $deprecated = null) { return update_option($option, $value); } }
if (!function_exists('delete_blog_option')) { function delete_blog_option($id, $option) { return delete_option($option); } }
if (!function_exists('get_site_transient')) { function get_site_transient($transient) { return get_transient($transient); } }
if (!function_exists('set_site_transient')) { function set_site_transient($transient, $value, $expiration = 0) { return set_transient($transient, $value, $expiration); } }
if (!function_exists('delete_site_transient')) { function delete_site_transient($transient) { return delete_transient($transient); } }

// -- the object cache: the request's (a worker's memory is no cache the shop's nodes share) ----------------

if (!function_exists('wp_cache_get')) { function wp_cache_get($key, $group = '', $force = false, &$found = null) { $k = $group . ':' . $key; $found = array_key_exists($k, Wp::$cache); return $found ? Wp::$cache[$k] : false; } }
if (!function_exists('wp_cache_set')) { function wp_cache_set($key, $data, $group = '', $expire = 0) { Wp::$cache[$group . ':' . $key] = $data; return true; } }
if (!function_exists('wp_cache_add')) { function wp_cache_add($key, $data, $group = '', $expire = 0) { if (array_key_exists($group . ':' . $key, Wp::$cache)) { return false; } return wp_cache_set($key, $data, $group); } }
if (!function_exists('wp_cache_replace')) { function wp_cache_replace($key, $data, $group = '', $expire = 0) { return array_key_exists($group . ':' . $key, Wp::$cache) && wp_cache_set($key, $data, $group); } }
if (!function_exists('wp_cache_delete')) { function wp_cache_delete($key, $group = '') { unset(Wp::$cache[$group . ':' . $key]); return true; } }
if (!function_exists('wp_cache_flush')) { function wp_cache_flush() { Wp::$cache = []; return true; } }
if (!function_exists('wp_cache_get_last_changed')) { function wp_cache_get_last_changed($group) { return (string) (Wp::$cache['last_changed:' . $group] ??= microtime()); } }
if (!function_exists('wp_using_ext_object_cache')) { function wp_using_ext_object_cache($using = null) { return false; } }

// -- users: the shop's customer of the request, no one else ---------------------------------------------

if (!function_exists('wp_get_current_user')) { function wp_get_current_user() { return new WP_User(get_current_user_id()); } }
if (!function_exists('get_userdata')) { function get_userdata($user_id) { return (int) $user_id !== 0 && (string) $user_id === (string) get_current_user_id() ? wp_get_current_user() : false; } }
if (!function_exists('get_user_by')) { function get_user_by($field, $value) { return $field === 'id' || $field === 'ID' ? get_userdata($value) : false; } }
if (!function_exists('get_users')) { function get_users($args = []) { return []; } }
if (!function_exists('count_users')) { function count_users($strategy = 'time', $site_id = null) { return ['total_users' => 0, 'avail_roles' => []]; } }
if (!function_exists('get_super_admins')) { function get_super_admins() { return []; } }
if (!function_exists('is_super_admin')) { function is_super_admin($user_id = false) { return false; } }
if (!function_exists('user_can')) { function user_can($user, $capability, ...$args) { return false; } }
if (!function_exists('get_user_meta')) { function get_user_meta($user_id, $key = '', $single = false) { $v = Wp::$local['_usermeta_' . $user_id . '_' . $key] ?? null; return $single ? ($v ?? '') : ($v === null ? [] : [$v]); } }
if (!function_exists('update_user_meta')) { function update_user_meta($user_id, $meta_key, $meta_value, $prev_value = '') { Wp::$local['_usermeta_' . $user_id . '_' . $meta_key] = $meta_value; return true; } }
if (!function_exists('add_user_meta')) { function add_user_meta($user_id, $meta_key, $meta_value, $unique = false) { return update_user_meta($user_id, $meta_key, $meta_value); } }
if (!function_exists('delete_user_meta')) { function delete_user_meta($user_id, $meta_key, $meta_value = '') { unset(Wp::$local['_usermeta_' . $user_id . '_' . $meta_key]); return true; } }
if (!function_exists('wp_create_nonce')) { function wp_create_nonce($action = -1) { return substr(wp_hash((string) $action . '|' . get_current_user_id()), -12, 10); } }
if (!function_exists('wp_verify_nonce')) { function wp_verify_nonce($nonce, $action = -1) { return hash_equals(wp_create_nonce($action), (string) $nonce) ? 1 : false; } }
if (!function_exists('check_ajax_referer')) { function check_ajax_referer($action = -1, $query_arg = false, $stop = true) { return false; } }
if (!function_exists('check_admin_referer')) { function check_admin_referer($action = -1, $query_arg = '_wpnonce') { return false; } }
if (!function_exists('wp_nonce_field')) { function wp_nonce_field($action = -1, $name = '_wpnonce', $referer = true, $display = true) { $f = '<input type="hidden" name="' . esc_attr($name) . '" value="' . wp_create_nonce($action) . '" />'; if ($display) { echo $f; } return $f; } }
if (!function_exists('wp_nonce_url')) { function wp_nonce_url($actionurl, $action = -1, $name = '_wpnonce') { return add_query_arg($name, wp_create_nonce($action), $actionurl); } }

// -- wp-admin: there is none; the shop's administration has its own pages ----------------------------------

if (!function_exists('add_menu_page')) { function add_menu_page(...$a) { return ''; } }
if (!function_exists('add_submenu_page')) { function add_submenu_page(...$a) { return false; } }
if (!function_exists('add_options_page')) { function add_options_page(...$a) { return false; } }
if (!function_exists('add_management_page')) { function add_management_page(...$a) { return false; } }
if (!function_exists('add_dashboard_page')) { function add_dashboard_page(...$a) { return false; } }
if (!function_exists('add_theme_page')) { function add_theme_page(...$a) { return false; } }
if (!function_exists('add_plugins_page')) { function add_plugins_page(...$a) { return false; } }
if (!function_exists('add_users_page')) { function add_users_page(...$a) { return false; } }
if (!function_exists('remove_menu_page')) { function remove_menu_page(...$a) { return false; } }
if (!function_exists('remove_submenu_page')) { function remove_submenu_page(...$a) { return false; } }
if (!function_exists('get_plugin_page_hookname')) { function get_plugin_page_hookname($plugin_page, $parent_page) { return 'admin_page_' . $plugin_page; } }
if (!function_exists('get_current_screen')) { function get_current_screen() { return null; } }
if (!function_exists('add_meta_box')) { function add_meta_box(...$a) {} }
if (!function_exists('remove_meta_box')) { function remove_meta_box(...$a) {} }
if (!function_exists('add_settings_section')) { function add_settings_section(...$a) {} }
if (!function_exists('add_settings_field')) { function add_settings_field(...$a) {} }
if (!function_exists('add_settings_error')) { function add_settings_error(...$a) {} }
if (!function_exists('register_setting')) { function register_setting(...$a) {} }
if (!function_exists('unregister_setting')) { function unregister_setting(...$a) {} }
if (!function_exists('settings_fields')) { function settings_fields($option_group) {} }
if (!function_exists('settings_errors')) { function settings_errors(...$a) {} }
if (!function_exists('do_settings_sections')) { function do_settings_sections($page) {} }
if (!function_exists('do_settings_fields')) { function do_settings_fields($page, $section) {} }
if (!function_exists('submit_button')) { function submit_button(...$a) {} }
if (!function_exists('get_submit_button')) { function get_submit_button(...$a) { return ''; } }
if (!function_exists('add_thickbox')) { function add_thickbox() {} }
if (!function_exists('wp_add_dashboard_widget')) { function wp_add_dashboard_widget(...$a) {} }
if (!function_exists('woocommerce_admin_fields')) { function woocommerce_admin_fields($options) {} }
if (!function_exists('woocommerce_update_options')) { function woocommerce_update_options($options, $data = null) { return false; } }
if (!function_exists('woocommerce_wp_text_input')) { function woocommerce_wp_text_input($field, $data = null) {} }
if (!function_exists('woocommerce_wp_select')) { function woocommerce_wp_select($field, $data = null) {} }
if (!function_exists('woocommerce_wp_checkbox')) { function woocommerce_wp_checkbox($field, $data = null) {} }
if (!function_exists('woocommerce_wp_textarea_input')) { function woocommerce_wp_textarea_input($field, $data = null) {} }
if (!function_exists('woocommerce_wp_hidden_input')) { function woocommerce_wp_hidden_input($field, $data = null) {} }
if (!function_exists('woocommerce_wp_radio')) { function woocommerce_wp_radio($field, $data = null) {} }
if (!function_exists('_get_list_table')) { function _get_list_table($class_name, $args = []) { return false; } }
if (!function_exists('convert_to_screen')) { function convert_to_screen($hook_name) { return null; } }
if (!function_exists('add_screen_option')) { function add_screen_option(...$a) {} }
if (!function_exists('flush_rewrite_rules')) { function flush_rewrite_rules($hard = true) {} }
if (!function_exists('add_rewrite_rule')) { function add_rewrite_rule(...$a) {} }
if (!function_exists('add_rewrite_endpoint')) { function add_rewrite_endpoint(...$a) {} }
if (!function_exists('add_rewrite_tag')) { function add_rewrite_tag(...$a) {} }
if (!function_exists('register_post_type')) { function register_post_type($post_type, $args = []) { return new stdClass(); } }
if (!function_exists('register_taxonomy')) { function register_taxonomy(...$a) { return new stdClass(); } }
if (!function_exists('register_post_status')) { function register_post_status(...$a) { return new stdClass(); } }
if (!function_exists('register_block_type')) { function register_block_type(...$a) { return false; } }
if (!function_exists('register_rest_route')) { function register_rest_route(...$a) { return false; } }
if (!function_exists('register_widget')) { function register_widget($widget) {} }
if (!function_exists('unregister_widget')) { function unregister_widget($widget) {} }
if (!function_exists('add_shortcode')) { function add_shortcode($tag, $callback) {} }
if (!function_exists('remove_shortcode')) { function remove_shortcode($tag) {} }
if (!function_exists('shortcode_exists')) { function shortcode_exists($tag) { return false; } }
if (!function_exists('do_shortcode')) { function do_shortcode($content, $ignore_html = false) { return (string) $content; } }
if (!function_exists('add_image_size')) { function add_image_size(...$a) {} }
if (!function_exists('add_theme_support')) { function add_theme_support(...$a) {} }
if (!function_exists('current_theme_supports')) { function current_theme_supports($feature, ...$args) { return false; } }
// the extension's scripts and styles: the shop's storefront loads the app's own assets, not WordPress's queue
if (!function_exists('wp_enqueue_script')) { function wp_enqueue_script(...$a) {} }
if (!function_exists('wp_enqueue_style')) { function wp_enqueue_style(...$a) {} }
if (!function_exists('wp_register_script')) { function wp_register_script(...$a) { return true; } }
if (!function_exists('wp_register_style')) { function wp_register_style(...$a) { return true; } }
if (!function_exists('wp_dequeue_script')) { function wp_dequeue_script($handle) {} }
if (!function_exists('wp_dequeue_style')) { function wp_dequeue_style($handle) {} }
if (!function_exists('wp_deregister_script')) { function wp_deregister_script($handle) {} }
if (!function_exists('wp_deregister_style')) { function wp_deregister_style($handle) {} }
if (!function_exists('wp_localize_script')) { function wp_localize_script($handle, $object_name, $l10n) { return true; } }
if (!function_exists('wp_add_inline_script')) { function wp_add_inline_script($handle, $data, $position = 'after') { return true; } }
if (!function_exists('wp_add_inline_style')) { function wp_add_inline_style($handle, $data) { return true; } }
if (!function_exists('wp_set_script_translations')) { function wp_set_script_translations(...$a) { return true; } }
if (!function_exists('wp_script_is')) { function wp_script_is($handle, $status = 'enqueued') { return false; } }
if (!function_exists('wp_style_is')) { function wp_style_is($handle, $status = 'enqueued') { return false; } }
if (!function_exists('wp_enqueue_media')) { function wp_enqueue_media($args = []) {} }
if (!function_exists('wp_script_add_data')) { function wp_script_add_data(...$a) { return true; } }
if (!function_exists('wp_style_add_data')) { function wp_style_add_data(...$a) { return true; } }
if (!function_exists('load_textdomain')) { function load_textdomain($domain, $mofile, $locale = null) { return false; } }
if (!function_exists('unload_textdomain')) { function unload_textdomain($domain, $reloadable = false) { return false; } }
if (!function_exists('load_theme_textdomain')) { function load_theme_textdomain($domain, $path = false) { return false; } }
if (!function_exists('is_textdomain_loaded')) { function is_textdomain_loaded($domain) { return false; } }
if (!function_exists('wp_get_pomo_file_data')) { function wp_get_pomo_file_data($po_file) { return []; } }
if (!function_exists('wp_get_installed_translations')) { function wp_get_installed_translations($type) { return []; } }
if (!function_exists('checked')) { function checked($checked, $current = true, $display = true) { $r = (string) $checked === (string) $current ? " checked='checked'" : ''; if ($display) { echo $r; } return $r; } }
if (!function_exists('selected')) { function selected($selected, $current = true, $display = true) { $r = (string) $selected === (string) $current ? " selected='selected'" : ''; if ($display) { echo $r; } return $r; } }
if (!function_exists('disabled')) { function disabled($disabled, $current = true, $display = true) { $r = (string) $disabled === (string) $current ? " disabled='disabled'" : ''; if ($display) { echo $r; } return $r; } }
if (!function_exists('wp_readonly')) { function wp_readonly($readonly, $current = true, $display = true) { $r = (string) $readonly === (string) $current ? " readonly='readonly'" : ''; if ($display) { echo $r; } return $r; } }

// -- plugins: WooCommerce and the extension are active, nothing else -----------------------------------

if (!function_exists('get_plugin_data')) {
    function get_plugin_data($plugin_file, $markup = true, $translate = true) {
        $head = (string) @file_get_contents((string) $plugin_file, false, null, 0, 8192);
        $out = [];
        foreach (['Name' => 'Plugin Name', 'PluginURI' => 'Plugin URI', 'Version' => 'Version', 'Description' => 'Description', 'Author' => 'Author',
                  'AuthorURI' => 'Author URI', 'TextDomain' => 'Text Domain', 'DomainPath' => 'Domain Path', 'Network' => 'Network',
                  'RequiresWP' => 'Requires at least', 'RequiresPHP' => 'Requires PHP', 'UpdateURI' => 'Update URI', 'RequiresPlugins' => 'Requires Plugins'] as $k => $h) {
            $out[$k] = preg_match('/^[ \t\/*#@]*' . preg_quote($h, '/') . ':(.*)$/mi', $head, $m) ? trim($m[1]) : '';
        }
        $out['Title'] = $out['Name'];
        $out['AuthorName'] = $out['Author'];

        return $out;
    }
}
if (!function_exists('get_plugins')) { function get_plugins($plugin_folder = '') { return Wp::plugins(); } }
if (!function_exists('is_plugin_active')) { function is_plugin_active($plugin) { return in_array($plugin, (array) get_option('active_plugins', []), true); } }
if (!function_exists('is_plugin_inactive')) { function is_plugin_inactive($plugin) { return !is_plugin_active($plugin); } }
if (!function_exists('is_plugin_active_for_network')) { function is_plugin_active_for_network($plugin) { return false; } }
if (!function_exists('validate_plugin')) { function validate_plugin($plugin) { return isset(Wp::plugins()[$plugin]) ? 0 : new WP_Error('plugin_not_found', 'Plugin file does not exist.'); } }
if (!function_exists('activate_plugin')) { function activate_plugin(...$a) { return new WP_Error('plugin_activation', 'The shop installs apps, not WordPress plugins.'); } }
if (!function_exists('deactivate_plugins')) { function deactivate_plugins(...$a) {} }
if (!function_exists('wp_get_theme')) { function wp_get_theme($stylesheet = '', $theme_root = '') { return new WP_Theme(); } }
if (!function_exists('wp_get_themes')) { function wp_get_themes($args = []) { return ['storefront' => new WP_Theme()]; } }
if (!function_exists('get_stylesheet')) { function get_stylesheet() { return 'storefront'; } }
if (!function_exists('get_template')) { function get_template() { return 'storefront'; } }
if (!function_exists('get_stylesheet_directory')) { function get_stylesheet_directory() { return Wp::$dir . '/../themes/storefront'; } }
if (!function_exists('get_template_directory')) { function get_template_directory() { return get_stylesheet_directory(); } }
if (!function_exists('get_theme_root')) { function get_theme_root($stylesheet_or_template = '') { return dirname(get_stylesheet_directory()); } }
if (!function_exists('get_theme_root_uri')) { function get_theme_root_uri($stylesheet_or_template = '', $theme_root = '') { return content_url('themes'); } }
if (!function_exists('is_child_theme')) { function is_child_theme() { return false; } }

// -- cron and HTTP: the host runs no cron jobs and makes no requests for the extension --------------------

if (!function_exists('wp_next_scheduled')) { function wp_next_scheduled($hook, $args = []) { return false; } }
if (!function_exists('wp_schedule_event')) { function wp_schedule_event($timestamp, $recurrence, $hook, $args = [], $wp_error = false) { Wp::note('cron', (string) $hook); return false; } }
if (!function_exists('wp_schedule_single_event')) { function wp_schedule_single_event($timestamp, $hook, $args = [], $wp_error = false) { Wp::note('cron', (string) $hook); return false; } }
if (!function_exists('wp_clear_scheduled_hook')) { function wp_clear_scheduled_hook($hook, $args = [], $wp_error = false) { return 0; } }
if (!function_exists('wp_unschedule_event')) { function wp_unschedule_event(...$a) { return true; } }
if (!function_exists('wp_unschedule_hook')) { function wp_unschedule_hook(...$a) { return 0; } }
if (!function_exists('wp_get_schedules')) { function wp_get_schedules() { return ['hourly' => ['interval' => 3600, 'display' => 'Once Hourly'], 'twicedaily' => ['interval' => 43200, 'display' => 'Twice Daily'], 'daily' => ['interval' => 86400, 'display' => 'Once Daily'], 'weekly' => ['interval' => 604800, 'display' => 'Once Weekly']]; } }
// a request the extension would make (licence checks, telemetry, remote prices): answered as WordPress does offline
if (!function_exists('wp_remote_request')) { function wp_remote_request($url, $args = []) { Wp::note('http', (string) $url); return new WP_Error('http_request_failed', 'The host makes no HTTP requests for the extension.'); } }
if (!function_exists('wp_remote_get')) { function wp_remote_get($url, $args = []) { return wp_remote_request($url, $args); } }
if (!function_exists('wp_remote_post')) { function wp_remote_post($url, $args = []) { return wp_remote_request($url, $args); } }
if (!function_exists('wp_remote_head')) { function wp_remote_head($url, $args = []) { return wp_remote_request($url, $args); } }
if (!function_exists('wp_safe_remote_get')) { function wp_safe_remote_get($url, $args = []) { return wp_remote_request($url, $args); } }
if (!function_exists('wp_safe_remote_post')) { function wp_safe_remote_post($url, $args = []) { return wp_remote_request($url, $args); } }
if (!function_exists('wp_safe_remote_request')) { function wp_safe_remote_request($url, $args = []) { return wp_remote_request($url, $args); } }
if (!function_exists('download_url')) { function download_url($url, $timeout = 300, $signature_verification = false) { return wp_remote_request($url); } }
if (!function_exists('wp_remote_retrieve_body')) { function wp_remote_retrieve_body($response) { return is_array($response) ? (string) ($response['body'] ?? '') : ''; } }
if (!function_exists('wp_remote_retrieve_response_code')) { function wp_remote_retrieve_response_code($response) { return is_array($response) ? (int) ($response['response']['code'] ?? 0) : ''; } }
if (!function_exists('wp_remote_retrieve_response_message')) { function wp_remote_retrieve_response_message($response) { return is_array($response) ? (string) ($response['response']['message'] ?? '') : ''; } }
if (!function_exists('wp_remote_retrieve_headers')) { function wp_remote_retrieve_headers($response) { return is_array($response) ? ($response['headers'] ?? []) : []; } }
if (!function_exists('wp_remote_retrieve_header')) { function wp_remote_retrieve_header($response, $header) { return is_array($response) ? ($response['headers'][$header] ?? '') : ''; } }
if (!function_exists('wp_http_supports')) { function wp_http_supports($capabilities = [], $url = null) { return false; } }
if (!function_exists('WP_Filesystem')) { function WP_Filesystem($args = false, $context = false, $allow_relaxed_file_ownership = false) { return false; } }
if (!function_exists('get_filesystem_method')) { function get_filesystem_method($args = [], $context = '', $allow_relaxed_file_ownership = false) { return 'direct'; } }
if (!function_exists('wp_upload_dir')) { function wp_upload_dir($time = null, $create_dir = true, $refresh_cache = false) { $d = sys_get_temp_dir() . '/zx-wp-uploads'; return ['path' => $d, 'url' => content_url('uploads'), 'subdir' => '', 'basedir' => $d, 'baseurl' => content_url('uploads'), 'error' => false]; } }
if (!function_exists('wp_mkdir_p')) { function wp_mkdir_p($target) { return is_dir($target) || @mkdir($target, 0775, true); } }
if (!function_exists('wp_max_upload_size')) { function wp_max_upload_size() { return 2 * 1024 * 1024; } }
if (!function_exists('wp_mail')) { function wp_mail($to, $subject, $message, $headers = '', $attachments = []) { Wp::note('mail', (string) $subject); return false; } }

// -- posts: a product is the shop's product; its meta data its custom fields -----------------------------

if (!function_exists('get_post_meta')) { function get_post_meta($post_id, $key = '', $single = false) { $meta = Wp::meta((string) $post_id); if ($key === '') { return array_map(static fn ($v) => [$v], $meta); } $v = $meta[(string) $key] ?? null; return $single ? ($v ?? '') : ($v === null ? [] : [$v]); } }
if (!function_exists('get_metadata')) { function get_metadata($meta_type, $object_id, $meta_key = '', $single = false) { return $meta_type === 'post' ? get_post_meta($object_id, $meta_key, $single) : ($single ? '' : []); } }
if (!function_exists('metadata_exists')) { function metadata_exists($meta_type, $object_id, $meta_key) { return $meta_type === 'post' && array_key_exists((string) $meta_key, Wp::meta((string) $object_id)); } }
if (!function_exists('update_post_meta')) { function update_post_meta($post_id, $meta_key, $meta_value, $prev_value = '') { Wp::$metaWrites[(string) $post_id][(string) $meta_key] = $meta_value; return true; } }
if (!function_exists('add_post_meta')) { function add_post_meta($post_id, $meta_key, $meta_value, $unique = false) { return update_post_meta($post_id, $meta_key, $meta_value); } }
if (!function_exists('delete_post_meta')) { function delete_post_meta($post_id, $meta_key, $meta_value = '') { Wp::$metaWrites[(string) $post_id][(string) $meta_key] = null; return true; } }
if (!function_exists('get_term_meta')) { function get_term_meta($term_id, $key = '', $single = false) { return $single ? '' : []; } }
if (!function_exists('get_the_ID')) { function get_the_ID() { return Wp::$post ?? false; } }
if (!function_exists('get_post_type')) { function get_post_type($post = null) { $id = is_object($post) ? ($post->ID ?? null) : ($post ?? Wp::$post); return $id !== null && Wp::isProduct((string) $id) ? 'product' : false; } }
if (!function_exists('get_post')) { function get_post($post = null, $output = OBJECT, $filter = 'raw') { $id = is_object($post) ? ($post->ID ?? null) : ($post ?? Wp::$post); return $id !== null && Wp::isProduct((string) $id) ? new WP_Post((string) $id) : null; } }
if (!function_exists('get_the_title')) { function get_the_title($post = 0) { $p = wc_get_product(is_object($post) ? $post->ID : ($post ?: Wp::$post)); return $p ? $p->get_name() : ''; } }
if (!function_exists('get_permalink')) { function get_permalink($post = 0, $leavename = false) { $id = is_object($post) ? $post->ID : ($post ?: Wp::$post); return $id ? home_url('detail/' . $id) : false; } }
if (!function_exists('get_post_status')) { function get_post_status($post = null) { return get_post($post) ? 'publish' : false; } }
if (!function_exists('wp_get_post_terms')) { function wp_get_post_terms($post_id = 0, $taxonomy = 'post_tag', $args = []) { return Wp::terms((string) $post_id, (string) $taxonomy, (string) (($args['fields'] ?? 'all'))); } }
if (!function_exists('get_the_terms')) { function get_the_terms($post, $taxonomy) { $t = wp_get_post_terms(is_object($post) ? $post->ID : $post, $taxonomy); return $t === [] ? false : $t; } }
if (!function_exists('wp_get_object_terms')) { function wp_get_object_terms($object_ids, $taxonomies, $args = []) { $out = []; foreach ((array) $object_ids as $id) { foreach ((array) $taxonomies as $tax) { $out = array_merge($out, wp_get_post_terms($id, $tax, $args)); } } return $out; } }
if (!function_exists('has_term')) { function has_term($term = '', $taxonomy = '', $post = null) { foreach (wp_get_post_terms(is_object($post) ? $post->ID : ($post ?? Wp::$post), $taxonomy) as $t) { if ($term === '' || in_array($term, (array) $term, false) || in_array($t->term_id, (array) $term, false) || in_array($t->slug, (array) $term, true)) { return true; } } return false; } }
if (!function_exists('get_term')) { function get_term($term, $taxonomy = '', $output = OBJECT, $filter = 'raw') { return is_object($term) ? $term : new WP_Term((string) $term, (string) $taxonomy); } }
if (!function_exists('get_terms')) { function get_terms($args = [], $deprecated = '') { return []; } }
if (!function_exists('get_term_by')) { function get_term_by($field, $value, $taxonomy = '', $output = OBJECT, $filter = 'raw') { return $field === 'id' || $field === 'term_id' ? new WP_Term((string) $value, (string) $taxonomy) : false; } }
if (!function_exists('get_ancestors')) { function get_ancestors($object_id = 0, $object_type = '', $resource_type = '') { return []; } }
if (!function_exists('get_object_taxonomies')) { function get_object_taxonomies($object, $output = 'names') { return $object === 'product' ? ['product_cat', 'product_tag'] : []; } }
if (!function_exists('taxonomy_exists')) { function taxonomy_exists($taxonomy) { return in_array($taxonomy, ['product_cat', 'product_tag'], true); } }
if (!function_exists('post_type_exists')) { function post_type_exists($post_type) { return in_array($post_type, ['product', 'product_variation', 'shop_order'], true); } }
if (!function_exists('wc_get_product_cat_ids')) { function wc_get_product_cat_ids($product_id) { return array_map(static fn ($t) => $t->term_id, wp_get_post_terms($product_id, 'product_cat')); } }
if (!function_exists('wc_get_product_term_ids')) { function wc_get_product_term_ids($product_id, $taxonomy) { return array_map(static fn ($t) => $t->term_id, wp_get_post_terms($product_id, $taxonomy)); } }
if (!function_exists('wc_get_product_id_by_sku')) { function wc_get_product_id_by_sku($sku) { return 0; } }

// -- template conditionals: the host answers a hook, it renders no page -----------------------------------

if (!function_exists('is_shop')) { function is_shop(...$a) { return false; } }
if (!function_exists('is_product')) { function is_product(...$a) { return false; } }
if (!function_exists('is_product_category')) { function is_product_category(...$a) { return false; } }
if (!function_exists('is_product_tag')) { function is_product_tag(...$a) { return false; } }
if (!function_exists('is_product_taxonomy')) { function is_product_taxonomy(...$a) { return false; } }
if (!function_exists('is_account_page')) { function is_account_page(...$a) { return false; } }
if (!function_exists('is_wc_endpoint_url')) { function is_wc_endpoint_url(...$a) { return false; } }
if (!function_exists('is_order_received_page')) { function is_order_received_page(...$a) { return false; } }
if (!function_exists('is_view_order_page')) { function is_view_order_page(...$a) { return false; } }
if (!function_exists('is_add_payment_method_page')) { function is_add_payment_method_page(...$a) { return false; } }
if (!function_exists('is_lost_password_page')) { function is_lost_password_page(...$a) { return false; } }
if (!function_exists('is_store_notice_showing')) { function is_store_notice_showing(...$a) { return false; } }
if (!function_exists('is_filtered')) { function is_filtered(...$a) { return false; } }
if (!function_exists('is_single')) { function is_single(...$a) { return false; } }
if (!function_exists('is_singular')) { function is_singular(...$a) { return false; } }
if (!function_exists('is_page')) { function is_page(...$a) { return false; } }
if (!function_exists('is_home')) { function is_home(...$a) { return false; } }
if (!function_exists('is_front_page')) { function is_front_page(...$a) { return false; } }
if (!function_exists('is_archive')) { function is_archive(...$a) { return false; } }
if (!function_exists('is_search')) { function is_search(...$a) { return false; } }
if (!function_exists('is_404')) { function is_404(...$a) { return false; } }
if (!function_exists('is_feed')) { function is_feed(...$a) { return false; } }
if (!function_exists('is_tax')) { function is_tax(...$a) { return false; } }
if (!function_exists('is_category')) { function is_category(...$a) { return false; } }
if (!function_exists('is_tag')) { function is_tag(...$a) { return false; } }
if (!function_exists('is_attachment')) { function is_attachment(...$a) { return false; } }
if (!function_exists('in_the_loop')) { function in_the_loop(...$a) { return false; } }
if (!function_exists('is_main_query')) { function is_main_query(...$a) { return false; } }
if (!function_exists('is_preview')) { function is_preview(...$a) { return false; } }
if (!function_exists('is_embed')) { function is_embed(...$a) { return false; } }
if (!function_exists('is_robots')) { function is_robots(...$a) { return false; } }
if (!function_exists('is_favicon')) { function is_favicon(...$a) { return false; } }
if (!function_exists('is_privacy_policy')) { function is_privacy_policy(...$a) { return false; } }
if (!function_exists('is_paged')) { function is_paged(...$a) { return false; } }
if (!function_exists('is_woocommerce')) { function is_woocommerce(...$a) { return false; } }
if (!function_exists('wp_is_mobile')) { function wp_is_mobile() { return false; } }

// -- WooCommerce's settings the extension reads: the shop's currency and pages --------------------------------

if (!function_exists('get_woocommerce_currency')) { function get_woocommerce_currency() { return Wp::$currency['iso'] ?? 'EUR'; } }
if (!function_exists('get_woocommerce_currencies')) { function get_woocommerce_currencies() { return [get_woocommerce_currency() => get_woocommerce_currency()]; } }
if (!function_exists('get_woocommerce_price_format')) {
    function get_woocommerce_price_format() {
        return apply_filters('woocommerce_price_format', match (Wp::$currency['position']) { 'left' => '%1$s%2$s', 'right' => '%2$s%1$s', 'left_space' => '%1$s&nbsp;%2$s', default => '%2$s&nbsp;%1$s' }, Wp::$currency['position']);
    }
}
if (!function_exists('wc_get_rounding_precision')) { function wc_get_rounding_precision() { return max(wc_get_price_decimals(), 6); } }
if (!function_exists('wc_tax_enabled')) { function wc_tax_enabled() { return true; } }
if (!function_exists('wc_prices_include_tax')) { function wc_prices_include_tax() { return Wp::$cart !== null ? Wp::$cart->display_prices_including_tax() : true; } }
if (!function_exists('wc_shipping_enabled')) { function wc_shipping_enabled() { return true; } }
if (!function_exists('wc_coupons_enabled')) { function wc_coupons_enabled() { return true; } }
if (!function_exists('wc_get_cart_url')) { function wc_get_cart_url() { return home_url('checkout/cart'); } }
if (!function_exists('wc_get_checkout_url')) { function wc_get_checkout_url() { return home_url('checkout/confirm'); } }
if (!function_exists('wc_get_page_permalink')) { function wc_get_page_permalink($page, $fallback = null) { return match ((string) $page) { 'cart' => wc_get_cart_url(), 'checkout' => wc_get_checkout_url(), 'myaccount' => home_url('account'), default => home_url() }; } }
if (!function_exists('wc_get_page_id')) { function wc_get_page_id($page) { return -1; } }
if (!function_exists('wc_get_base_location')) { function wc_get_base_location() { return ['country' => Wp::$customer?->get_shipping_country() ?: '', 'state' => '']; } }
if (!function_exists('wc_get_weight')) { function wc_get_weight($weight, $to_unit, $from_unit = '') { return (float) $weight; } }
if (!function_exists('wc_add_number_precision')) { function wc_add_number_precision($value, $round = true) { $v = (float) $value * 10 ** wc_get_price_decimals(); return $round ? round($v, wc_get_rounding_precision() - wc_get_price_decimals()) : $v; } }
if (!function_exists('wc_remove_number_precision')) { function wc_remove_number_precision($value) { return (float) $value / 10 ** wc_get_price_decimals(); } }
if (!function_exists('wc_get_container')) { function wc_get_container() { return Wp::container(); } }
if (!function_exists('wc_load_cart')) { function wc_load_cart() {} }
if (!function_exists('wc_print_notices')) { function wc_print_notices($return = false) { return $return ? '' : null; } }
if (!function_exists('wc_get_notices')) { function wc_get_notices($notice_type = '') { $out = []; foreach (Wp::$notices as $n) { $out[$n['type']][] = ['notice' => $n['message'], 'data' => []]; } return $notice_type === '' ? $out : ($out[$notice_type] ?? []); } }
if (!function_exists('wc_print_notice')) { function wc_print_notice($message, $notice_type = 'success', $data = [], $return = false) { wc_add_notice($message, $notice_type, $data); return $return ? '' : null; } }
