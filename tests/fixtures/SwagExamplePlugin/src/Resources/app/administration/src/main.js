import './module/swag-bundle';

const { Component } = Shopware;

Component.override('sw-product-detail-base', {
    computed: {
        bundleHint() {
            return this.$tc('swag-bundle.hint');
        },
    },
});
