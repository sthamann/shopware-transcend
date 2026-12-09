<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\HttpKernelInterface;
use Zx\Host\Host;
use Zx\Host\Http\Admin;
use Zx\Host\Refused;

/**
 * The HTTP kernel, for a plugin that hands a request on (`$kernel->handle(Request::create('/api/...'))`):
 * a route of the plugin runs here, as when the administration calls it; everything else goes to the
 * shop's Admin API, as the app.
 */
final class Kernel implements HttpKernelInterface
{
    public function handle(Request $request, int $type = self::MAIN_REQUEST, bool $catch = true): Response
    {
        $path = $request->getPathInfo();
        $query = (string) $request->getQueryString();
        $body = (string) $request->getContent();
        if (!str_starts_with($path, '/api/')) {
            return new Response('The host hands on Admin API requests only: ' . $path, 501);
        }
        try {
            [$status, $content, , $headers] = Admin::call($request->getMethod(), $path . ($query !== '' ? '?' . $query : ''), $body);

            return new Response(\is_string($content) ? $content : (string) json_encode($content), $status, $headers);
        } catch (Refused $e) {
            if ($e->status !== 404) {
                throw $e;
            }
        }
        $passed = [];
        foreach ($request->headers->all() as $name => $values) {
            if (str_starts_with($name, 'sw-')) {
                $passed[$name] = (string) ($values[0] ?? '');
            }
        }
        [$status, $type, $raw] = Host::shop()->pass($request->getMethod(), substr($path, 4) . ($query !== '' ? '?' . $query : ''), $body, $passed);

        return new Response($raw, $status, ['Content-Type' => $type !== '' ? $type : 'application/json']);
    }
}
