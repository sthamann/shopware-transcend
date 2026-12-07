const { Module, Component } = Shopware;

Component.register('swag-bundle-list', () => import('./page/swag-bundle-list'));

Module.register('swag-bundle', {
    type: 'plugin',
    name: 'Bundle',
    title: 'swag-bundle.general.mainMenuItemGeneral',
    color: '#ff3d58',
    routes: {
        list: {
            component: 'swag-bundle-list',
            path: 'list',
        },
    },
    navigation: [{
        label: 'swag-bundle.general.mainMenuItemGeneral',
        path: 'swag.bundle.list',
        parent: 'sw-catalogue',
    }],
});
