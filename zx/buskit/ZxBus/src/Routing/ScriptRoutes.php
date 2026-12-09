<?php declare(strict_types=1);

namespace Zx\Bus\Routing;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpKernel\CacheWarmer\WarmableInterface;
use Symfony\Component\Routing\Matcher\RequestMatcherInterface;
use Symfony\Component\Routing\RequestContext;
use Symfony\Component\Routing\RouteCollection;
use Symfony\Component\Routing\RouterInterface;

/**
 * An app made from a plugin links to the plugin's storefront routes through the app script endpoint
 * (`path('frontend.script_endpoint', {hook: 'compare-page'})`): that is the way a shop without the bus
 * reaches them. With the bus the shop serves those routes at the plugin's own paths, so a link to the
 * endpoint of such a route is written as the route itself (/compare, as the plugin has it). The
 * endpoint still answers; only the links change.
 */
final class ScriptRoutes implements RouterInterface, RequestMatcherInterface, WarmableInterface
{
    /** @var array<string, string> hook of the script endpoint -> route name */
    private array $hooks = [];

    /** @param array<string, array<string, mixed>> $routes name -> registration */
    public function __construct(private readonly RouterInterface $inner, array $routes)
    {
        foreach ($routes as $name => $registration) {
            if (\in_array('storefront', (array) ($registration['hook']['scope'] ?? []), true)) {
                $this->hooks[self::hook((string) $name)] = (string) $name;
            }
        }
    }

    /** The endpoint's name for a route, as the app's host makes it (hostkit Remote\Router::hook). */
    public static function hook(string $route): string
    {
        $name = str_starts_with($route, 'frontend.') ? substr($route, 9) : $route;

        return trim((string) preg_replace('/[^a-z0-9]+/', '-', strtolower($name)), '-');
    }

    public function generate(string $name, array $parameters = [], int $referenceType = self::ABSOLUTE_PATH): string
    {
        if ($name === 'frontend.script_endpoint' && \is_string($parameters['hook'] ?? null) && isset($this->hooks[$parameters['hook']])) {
            $route = $this->hooks[$parameters['hook']];
            unset($parameters['hook']);

            return $this->inner->generate($route, $parameters, $referenceType);
        }

        return $this->inner->generate($name, $parameters, $referenceType);
    }

    public function setContext(RequestContext $context): void
    {
        $this->inner->setContext($context);
    }

    public function getContext(): RequestContext
    {
        return $this->inner->getContext();
    }

    public function getRouteCollection(): RouteCollection
    {
        return $this->inner->getRouteCollection();
    }

    public function match(string $pathinfo): array
    {
        return $this->inner->match($pathinfo);
    }

    public function matchRequest(Request $request): array
    {
        return $this->inner instanceof RequestMatcherInterface ? $this->inner->matchRequest($request) : $this->inner->match($request->getPathInfo());
    }

    public function warmUp(string $cacheDir, ?string $buildDir = null): array
    {
        return $this->inner instanceof WarmableInterface ? $this->inner->warmUp($cacheDir, $buildDir) : [];
    }
}
