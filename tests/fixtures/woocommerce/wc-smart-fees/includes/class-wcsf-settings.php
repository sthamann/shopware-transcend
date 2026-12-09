<?php
/**
 * The plugin's section under WooCommerce > Settings > Products.
 *
 * @package WC_Smart_Fees
 */

defined( 'ABSPATH' ) || exit;

class WCSF_Settings {

	public static function register() {
		add_filter( 'woocommerce_get_sections_products', array( __CLASS__, 'section' ) );
		add_filter( 'woocommerce_get_settings_products', array( __CLASS__, 'settings' ), 10, 2 );
	}

	public static function section( $sections ) {
		$sections['wcsf'] = __( 'Small order fees', 'wc-smart-fees' );
		return $sections;
	}

	public static function settings( $settings, $current_section ) {
		if ( 'wcsf' !== $current_section ) {
			return $settings;
		}
		return array(
			array(
				'title' => __( 'Small order fees', 'wc-smart-fees' ),
				'type'  => 'title',
				'id'    => 'wcsf_options',
			),
			array(
				'title'   => __( 'Charge a small order fee', 'wc-smart-fees' ),
				'id'      => 'wcsf_enabled',
				'type'    => 'checkbox',
				'default' => 'yes',
			),
			array(
				'title'             => __( 'Free from (subtotal incl. tax)', 'wc-smart-fees' ),
				'id'                => 'wcsf_threshold',
				'type'              => 'number',
				'default'           => '50',
				'custom_attributes' => array( 'step' => '0.01', 'min' => '0' ),
			),
			array(
				'title'   => __( 'Fee', 'wc-smart-fees' ),
				'id'      => 'wcsf_fee',
				'type'    => 'number',
				'default' => '4.95',
			),
			array(
				'title'    => __( 'Label', 'wc-smart-fees' ),
				'desc_tip' => __( 'Empty: "Small order fee (free from …)"', 'wc-smart-fees' ),
				'id'       => 'wcsf_label',
				'type'     => 'text',
				'default'  => '',
			),
			array(
				'title'   => __( 'Most of one product per order', 'wc-smart-fees' ),
				'id'      => 'wcsf_max_qty',
				'type'    => 'number',
				'default' => '10',
			),
			array(
				'type' => 'sectionend',
				'id'   => 'wcsf_options',
			),
		);
	}
}
