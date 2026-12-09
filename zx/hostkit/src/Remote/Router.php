<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Component\Routing\Exception\ResourceNotFoundException;
use Symfony\Component\Routing\Exception\RouteNotFoundException;
use Symfony\Component\Routing\Generator\UrlGenerator;
use Symfony\Component\Routing\Matcher\UrlMatcher;
use Symfony\Component\Routing\RequestContext;
use Symfony\Component\Routing\Route;
use Symfony\Component\Routing\RouteCollection;
use Symfony\Component\Routing\RouterInterface;
use Zx\Host\Host;

/**
 * Addresses. A route of Shopware keeps its path. A storefront route of the plugin has none in an app:
 * it is reached at the script endpoint that stands for it, with what was in the path as query.
 */
class Router implements RouterInterface
{
    public const PATH_INFO = 10;

    /** Where the storefront of the current request is, e.g. https://shop.example/de */
    public string $base = '';

    /** @var array<string, array{0: string, 1: array<string, mixed>}> path -> route it was generated for */
    public array $made = [];

    private RequestContext $context;

    private ?RouteCollection $shop = null;

    private ?RouteCollection $plugin = null;

    public function __construct()
    {
        $this->context = new RequestContext();
    }

    public static function hook(string $route): string
    {
        $name = str_starts_with($route, 'frontend.') ? substr($route, 9) : $route;

        return trim((string) preg_replace('/[^a-z0-9]+/', '-', strtolower($name)), '-');
    }

    public function plugin(): RouteCollection
    {
        return $this->plugin ??= Host::linker()->routes();
    }

    private function shop(): RouteCollection
    {
        if ($this->shop === null) {
            $this->shop = new RouteCollection();
            $table = json_decode((string) @file_get_contents(Host::$root . '/shop-routes.json'), true) ?: [];
            foreach ($table as $name => $path) {
                $this->shop->add($name, new Route($path));
            }
        }

        return $this->shop;
    }

    public function setContext(RequestContext $context): void
    {
        $this->context = $context;
    }

    public function getContext(): RequestContext
    {
        return $this->context;
    }

    public function getRouteCollection(): RouteCollection
    {
        $all = clone $this->shop();
        $all->addCollection($this->plugin());

        return $all;
    }

    public function storefront(string $name): bool
    {
        $route = $this->plugin()->get($name);

        return $route !== null && \in_array('storefront', (array) $route->getDefault('_routeScope'), true);
    }

    public function generate(string $name, array $parameters = [], int $referenceType = self::ABSOLUTE_PATH): string
    {
        if ($this->storefront($name) && Host::$byBus && ($own = $this->plugin()->get($name)) !== null) {
            // asked by the shop's bus: the shop serves the plugin's routes at their own paths
            $path = (new UrlGenerator($this->plugin(), new RequestContext()))->generate($name, $parameters, UrlGenerator::ABSOLUTE_PATH);
        } elseif ($this->storefront($name)) {
            $path = '/storefront/script/' . self::hook($name) . ($parameters ? '?' . http_build_query($parameters) : '');
        } elseif ($this->shop()->get($name) !== null) {
            $path = (new UrlGenerator($this->shop(), new RequestContext()))->generate($name, $parameters, UrlGenerator::ABSOLUTE_PATH);
        } elseif ($this->plugin()->get($name) !== null) {
            // a route of the plugin's Admin API controllers: served by the host itself
            return Host::url() . (new UrlGenerator($this->plugin(), new RequestContext()))->generate($name, $parameters, UrlGenerator::ABSOLUTE_PATH);
        } else {
            throw new RouteNotFoundException(sprintf('Unable to generate a URL for the named route "%s" as such route does not exist.', $name));
        }
        $this->made[$path] = [$name, $parameters];
        $base = $this->base !== '' ? $this->base : Host::shop()->publicUrl();
        if ($referenceType === self::PATH_INFO) {
            return $path;
        }
        $absolute = rtrim($base, '/') . $path;
        $this->made[$absolute] = [$name, $parameters];
        if ($referenceType === self::ABSOLUTE_URL) {
            return $absolute;
        }
        $local = (string) parse_url($base, \PHP_URL_PATH) . $path;
        $this->made[$local] = [$name, $parameters];

        return $local;
    }

    /** Which route a URL of this request stands for, if the router made it. */
    public function recall(string $url): ?array
    {
        return $this->made[$url] ?? null;
    }

    public function match(string $pathinfo): array
    {
        if (isset($this->made[$pathinfo])) {
            [$name, $parameters] = $this->made[$pathinfo];

            return ['_route' => $name, '_controller' => 'zx.forward', '_route_params' => $parameters] + $parameters;
        }
        try {
            return ['_controller' => 'zx.forward'] + (new UrlMatcher($this->shop(), new RequestContext()))->match((string) parse_url($pathinfo, \PHP_URL_PATH));
        } catch (ResourceNotFoundException $e) {
            throw new ResourceNotFoundException(sprintf('No route of the shop matches "%s".', $pathinfo), 0, $e);
        }
    }
}
