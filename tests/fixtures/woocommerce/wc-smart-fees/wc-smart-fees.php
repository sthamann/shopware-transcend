<?php
/**
 * Plugin Name:       Smart Small Order Fees for WooCommerce
 * Description:       A small-order fee below a cart subtotal, a per-product quantity limit at checkout, and a note on every order that paid the fee.
 * Version:           1.2.0
 * Author:            ZX fixtures
 * License:           GPL-2.0-or-later
 * Text Domain:       wc-smart-fees
 * Requires Plugins:  woocommerce
 * WC requires at least: 8.0
 *
 * @package WC_Smart_Fees
 */

defined( 'ABSPATH' ) || exit;

define( 'WCSF_VERSION', '1.2.0' );
define( 'WCSF_PATH', plugin_dir_path( __FILE__ ) );

require_once WCSF_PATH . 'includes/class-wcsf-settings.php';

/**
 * The fee, the limit and the order note.
 */
final class WC_Smart_Fees {

	/** @var WC_Smart_Fees|null */
	private static $instance = null;

	public static function instance() {
		if ( null === self::$instance ) {
			self::$instance = new self();
		}
		return self::$instance;
	}

	private function __construct() {
		add_action( 'woocommerce_cart_calculate_fees', array( $this, 'add_small_order_fee' ), 20 );
		add_action( 'woocommerce_check_cart_items', array( $this, 'check_quantity_limit' ) );
		add_action( 'woocommerce_checkout_order_processed', array( $this, 'note_fee_on_order' ), 10, 3 );
		add_action( 'woocommerce_email_after_order_table', array( $this, 'fee_line_in_email' ), 10, 4 );
		WCSF_Settings::register();
	}

	/**
	 * Below the threshold, a fee. Taxable like the goods, as WooCommerce does for a taxable fee.
	 *
	 * @param WC_Cart $cart The cart being calculated.
	 */
	public function add_small_order_fee( $cart ) {
		if ( is_admin() && ! defined( 'DOING_AJAX' ) ) {
			return;
		}
		if ( 'yes' !== get_option( 'wcsf_enabled', 'yes' ) || $cart->is_empty() ) {
			return;
		}
		$threshold = (float) get_option( 'wcsf_threshold', 50 );
		$fee       = (float) get_option( 'wcsf_fee', 4.95 );
		$subtotal  = (float) $cart->get_subtotal() + (float) $cart->get_subtotal_tax();
		if ( $subtotal >= $threshold || $fee <= 0 ) {
			return;
		}
		$label = get_option( 'wcsf_label', '' );
		if ( '' === $label ) {
			/* translators: %s: the cart subtotal from which no fee is charged */
			$label = sprintf( __( 'Small order fee (free from %s)', 'wc-smart-fees' ), wp_strip_all_tags( wc_price( $threshold ) ) );
		}
		$cart->add_fee( $label, $fee, true );
	}

	/**
	 * No product more often than the limit.
	 */
	public function check_quantity_limit() {
		$limit = absint( get_option( 'wcsf_max_qty', 10 ) );
		if ( $limit < 1 ) {
			return;
		}
		foreach ( WC()->cart->get_cart() as $item ) {
			if ( $item['quantity'] > $limit ) {
				wc_add_notice(
					/* translators: 1: the limit, 2: the product's name */
					sprintf( __( 'You can order at most %1$d of %2$s.', 'wc-smart-fees' ), $limit, $item['data']->get_name() ),
					'error'
				);
			}
		}
	}

	/**
	 * Every order that paid the fee says so: a meta field and a note.
	 *
	 * @param int      $order_id    The new order.
	 * @param array    $posted_data What the checkout posted.
	 * @param WC_Order $order       The order.
	 */
	public function note_fee_on_order( $order_id, $posted_data, $order ) {
		$paid = 0.0;
		foreach ( $order->get_fees() as $fee ) {
			$paid += (float) $fee->get_total();
		}
		$order->update_meta_data( '_wcsf_fee_paid', wc_format_decimal( $paid, 2 ) );
		if ( $paid > 0 ) {
			/* translators: %s: the fee */
			$order->add_order_note( sprintf( __( 'Small order fee of %s charged.', 'wc-smart-fees' ), wp_strip_all_tags( wc_price( $paid ) ) ) );
		}
		$order->save();
		do_action( 'wcsf_order_noted', $order_id, $paid );
	}

	/**
	 * A line in the order mail. (Shopware's mail templates are not WooCommerce's: not carried.)
	 */
	public function fee_line_in_email( $order, $sent_to_admin, $plain_text, $email ) {
		echo esc_html__( 'Orders below the threshold carry a small order fee.', 'wc-smart-fees' );
	}
}

add_action( 'plugins_loaded', array( 'WC_Smart_Fees', 'instance' ) );

/**
 * On activation: the default rules, an option of its own shape (an array its settings page would write).
 */
function wcsf_activate() {
	add_option( 'wcsf_rules', array( 'exempt_roles' => array( 'wholesale' ), 'round_to' => 0.05 ) );
}
register_activation_hook( __FILE__, 'wcsf_activate' );
