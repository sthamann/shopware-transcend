import ExamplePlugin from './example.plugin';

window.PluginManager.register('SwagExample', ExamplePlugin, '[data-swag-example]');
window.PluginManager.override('CookieConfiguration', ExamplePlugin, '[data-cookie-permission]');
