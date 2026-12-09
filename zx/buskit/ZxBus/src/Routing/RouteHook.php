<?php declare(strict_types=1);

namespace Zx\Bus\Routing;

use Shopware\Core\PlatformRequest;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Zx\Bus\Bus;
use Zx\Bus\Guard;

/**
 * route.call: one request to a route of an app's plugin. The request and its context (the Admin API's
 * context with the user's source and privileges, or the customer's sales channel context) go to the
 * host; the plugin's controller runs there, with the plugin's own kernel listeners around it. The
 * answer is the controller's response, or, for a page of the storefront, the view and the variables,
 * which the shop renders with its theme.
 */
final class RouteHook
{
    /** @param array<string, array<string, mixed>> $routes name -> registration */
    public function __construct(private readonly array $routes, private readonly Bus $bus)
    {
    }

    /** @return Response|array{zxRender: string, parameters: array<string, mixed>, status?: int} */
    public function call(Request $request): Response|array
    {
        $name = (string) $request->attributes->get('_zxRoute');
        $registration = $this->routes[$name] ?? null;
        if ($registration === null) {
            return new JsonResponse(['errors' => [['status' => '404', 'detail' => 'no such route of an app']]], 404);
        }
        $given = ['request' => $request];
        $context = $request->attributes->get(PlatformRequest::ATTRIBUTE_SALES_CHANNEL_CONTEXT_OBJECT)
            ?? $request->attributes->get(PlatformRequest::ATTRIBUTE_CONTEXT_OBJECT);
        if ($context !== null) {
            $given['context'] = $context;
        }
        $outcome = $this->bus->run($registration, [], $given, Guard::of($registration, []));
        if ($outcome->ok && ($outcome->returned instanceof Response || (\is_array($outcome->returned) && isset($outcome->returned['zxRender'])))) {
            return $outcome->returned;
        }
        $problem = $outcome->problem ?? 'the app is not active';
        $status = $outcome->absent ? 404 : 502;

        return new JsonResponse(['errors' => [['status' => (string) $status, 'code' => 'ZX_BUS_ROUTE', 'title' => 'The app did not answer', 'detail' => $problem]]], $status);
    }
}
