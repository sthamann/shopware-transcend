<?php declare(strict_types=1);

namespace Zx\Bus\Routing;

use Symfony\Component\Config\Loader\Loader;
use Symfony\Component\Routing\Route;
use Symfony\Component\Routing\RouteCollection;

/**
 * The routes of the apps' plugins, as the shop's own: the Admin API, Store API and storefront routes a
 * plugin's controllers declare, at the plugin's paths, names and HTTP methods. The shop authenticates
 * the request as for any route of that scope (an administration user, a sales channel's access key, a
 * customer's session) and RouteHook sends it to the app's host, where the plugin's controller runs.
 */
final class RouteLoader extends Loader
{
    /** @param array<string, array<string, mixed>> $routes name -> registration */
    public function __construct(private readonly array $routes)
    {
        parent::__construct();
    }

    public function load(mixed $resource, ?string $type = null): RouteCollection
    {
        $collection = new RouteCollection();
        foreach ($this->routes as $name => $registration) {
            $hook = (array) $registration['hook'];
            $scope = array_values((array) ($hook['scope'] ?? []));
            $storefront = \in_array('storefront', $scope, true);
            $defaults = [
                '_controller' => ($storefront ? StorefrontRouteController::class : RouteController::class) . '::handle',
                '_routeScope' => $scope,
                '_zxRoute' => $name,
            ];
            if (\is_string($hook['class'] ?? null) && \is_string($hook['action'] ?? null)) {
                $defaults['_zxController'] = $hook['class'] . '::' . $hook['action'];   // the plugin's controller, as the page names it
            }
            foreach ((array) ($hook['defaults'] ?? []) as $key => $value) {
                $plain = \is_scalar($value) || (\is_array($value) && array_is_list($value) && array_filter($value, 'is_scalar') === $value);
                if (\is_string($key) && !str_starts_with($key, '_controller') && $key !== '_routeScope' && $plain) {
                    $defaults[$key] = $value; // _acl, _httpCache, XmlHttpRequest, _loginRequired, csrf_protected, ...
                }
            }
            $requirements = array_filter((array) ($hook['requirements'] ?? []), 'is_string');
            $route = new Route((string) $hook['path'], $defaults, $requirements, [], '', [], array_values((array) ($hook['methods'] ?? [])));
            $collection->add((string) $name, $route);
        }

        return $collection;
    }

    public function supports(mixed $resource, ?string $type = null): bool
    {
        return $type === 'zx_bus';
    }
}
