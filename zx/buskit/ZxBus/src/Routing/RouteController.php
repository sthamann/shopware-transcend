<?php declare(strict_types=1);

namespace Zx\Bus\Routing;

use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;

/** The shop's controller for a route of the Admin API or the Store API of an app's plugin. */
final class RouteController
{
    public function __construct(private readonly RouteHook $hook)
    {
    }

    public function handle(Request $request): Response
    {
        $answer = $this->hook->call($request);
        if (\is_array($answer)) {
            return new JsonResponse(['errors' => [['status' => '500', 'detail' => 'a template answers a route that is no storefront route']]], 500);
        }

        return $answer;
    }
}
