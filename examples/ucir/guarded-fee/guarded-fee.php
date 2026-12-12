<?php
/**
 * Plugin Name: Guarded Handling Fee
 * Requires Plugins: woocommerce
 * Version: 1.0.0
 */

add_action('woocommerce_cart_calculate_fees', 'transcend_handling');

function transcend_handling($cart) {
    $threshold = 45;
    if ($cart->get_subtotal() >= $threshold) {
        return;
    }
    $cart->add_fee('Handling', 2.50, true);
}
