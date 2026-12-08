<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\HttpKernelInterface;

/**
 * A controller that forwards to another route hands the request to the kernel. There is no kernel
 * here; the forward is noted, and the shop is asked to go to that route.
 */
class Forwarder implements HttpKernelInterface
{
    public const HEADER = 'x-zx-forward';

    public function handle(Request $request, int $type = self::MAIN_REQUEST, bool $catch = true): Response
    {
        $parameters = (array) $request->attributes->get('_route_params', []);
        foreach ($request->attributes->all() as $key => $value) {
            if (!str_starts_with((string) $key, '_') && !str_starts_with((string) $key, 'sw-') && (\is_scalar($value) || $value === null) && $key !== 'resolved-uri') {
                $parameters[$key] = $value;
            }
        }

        return new Response('', 200, [self::HEADER => json_encode(['route' => $request->attributes->get('_route'), 'parameters' => $parameters + $request->query->all()])]);
    }
}
