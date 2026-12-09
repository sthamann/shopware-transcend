<?php
/**
 * WooCommerce's namespaced utilities an extension calls while it loads: it declares which of
 * WooCommerce's features it is compatible with. The shop has neither feature (its orders are its own,
 * its checkout is its own), so a declaration is taken and changes nothing.
 */

namespace Automattic\WooCommerce\Utilities {
    if (!class_exists(FeaturesUtil::class, false)) {
        class FeaturesUtil
        {
            public static function declare_compatibility(string $feature_id, string $plugin_file, bool $positive_compatibility = true): bool { return true; }
            public static function feature_is_enabled(string $feature_id): bool { return false; }
            public static function get_features(bool $include_experimental = false, bool $include_enabled_info = false): array { return []; }
        }
    }
    if (!class_exists(OrderUtil::class, false)) {
        class OrderUtil
        {
            public static function custom_orders_table_usage_is_enabled(): bool { return false; }
            public static function is_order($order_id, $types = []): bool { return false; }
            public static function get_order_type($order_id) { return 'shop_order'; }
        }
    }
}

namespace Automattic\WooCommerce\Blocks\Utils {
    if (!class_exists(CartCheckoutUtils::class, false)) {
        class CartCheckoutUtils
        {
            public static function is_cart_block_default(): bool { return false; }
            public static function is_checkout_block_default(): bool { return false; }
        }
    }
}
