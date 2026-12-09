<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Zx\Host\Events;
use Zx\Host\Host;
use Zx\Host\Refused;
use Zx\Host\Shops;

/**
 * The front door. Everything that arrives is one of the calls a shop makes to its app: registration,
 * the context gateway (a storefront route of the plugin), a webhook, or the administration in the
 * shop's iframe with its files and its API.
 */
final class Kernel
{
    public static function serve(): void
    {
        $method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
        $headers = [];
        foreach ($_SERVER as $name => $value) {
            if (str_starts_with($name, 'HTTP_')) {
                $headers[strtolower(str_replace('_', '-', substr($name, 5)))] = (string) $value;
            }
        }
        $body = $method === 'GET' ? '' : (string) file_get_contents('php://input');
        [$status, $out, $raw] = self::handle($method, (string) ($_SERVER['REQUEST_URI'] ?? '/'), $headers, $body);
        http_response_code($status);
        foreach ($out as $name => $value) {
            header($name . ': ' . $value);
        }
        if (Host::$later === []) {
            echo $raw;

            return;
        }
        // The caller gets its answer now; what was put off runs after it.
        ignore_user_abort(true);
        header('Content-Length: ' . \strlen($raw));
        header('Connection: close');
        echo $raw;
        if (\function_exists('fastcgi_finish_request')) {
            fastcgi_finish_request();
        } else {
            while (ob_get_level() > 0) {
                ob_end_flush();
            }
            flush();
        }
        self::after();
    }

    /** What a request put off until its answer went out (Host::later). Web server and worker call it then. */
    public static function after(): void
    {
        $later = Host::$later;
        Host::$later = [];
        foreach ($later as $work) {
            try {
                $work();
            } catch (\Throwable $e) {
                Host::log('after the answer: ' . $e::class . ': ' . $e->getMessage() . ' at ' . $e->getFile() . ':' . $e->getLine());
            }
        }
    }

    /**
     * One request, without PHP's request globals: the same for a web server and for the worker that
     * keeps the linked plugin in memory (Worker).
     *
     * @param array<string, string> $headers lower-case names
     *
     * @return array{0: int, 1: array<string, string>, 2: string} status, headers, body
     */
    public static function handle(string $method, string $uri, array $headers, string $body): array
    {
        $path = rtrim((string) parse_url($uri, \PHP_URL_PATH), '/') ?: '/';
        $query = (string) parse_url($uri, \PHP_URL_QUERY);
        $secret = null;
        try {
            [$status, $reply, $secret, $extra] = self::route($method, $path, $query, $headers, $body) + [3 => []];
        } catch (Refused $e) {
            Host::log(sprintf('refused %s %s: %d %s', $method, $path, $e->status, $e->getMessage()));
            [$status, $reply, $extra] = [$e->status, ['message' => $e->getMessage()], []];
        } catch (\Throwable $e) {
            Host::log($e::class . ': ' . $e->getMessage() . ' at ' . $e->getFile() . ':' . $e->getLine());
            [$status, $reply, $extra] = [500, ['message' => Host::dev() ? $e::class . ': ' . $e->getMessage() : 'The host failed.'], []];
        }
        $raw = \is_string($reply) ? $reply : ($reply === null ? '' : json_encode($reply, \JSON_UNESCAPED_SLASHES | \JSON_PARTIAL_OUTPUT_ON_ERROR | \JSON_PRESERVE_ZERO_FRACTION));
        $out = ['Content-Type' => $extra['Content-Type'] ?? (\is_string($reply) ? 'text/html; charset=utf-8' : 'application/json')];
        foreach ($extra as $name => $value) {
            $out[$name] = $value;
        }
        if ($secret !== null) {
            $out['shopware-app-signature'] = Shops::sign($raw, $secret);
        }

        return [$status, $out, $raw];
    }

    /**
     * @param array<string, string> $headers
     *
     * @return array{0: int, 1: mixed, 2: ?string, 3?: array<string, string>}
     */
    private static function route(string $method, string $path, string $query, array $headers, string $body): array
    {
        if ($method === 'GET' && $path === '/register') {
            return [200, Shops::register($query, $headers), null];
        }
        if ($method === 'POST' && $path === '/register/confirm') {
            Shops::confirm($body, $headers);

            return [204, null, null];
        }
        if ($method === 'GET' && $path === '/health') {
            return [200, ['app' => Host::$config['app'], 'ok' => true], null];
        }
        if ($method === 'POST' && $path === '/gateway/context') {
            [$shop, $payload] = Shops::sender($body, $headers);
            Host::enter($shop);

            return [200, Call::gateway($shop, $payload), $shop->secret()];
        }
        if ($method === 'POST' && $path === '/bus/call') {
            [$shop, $payload] = Shops::sender($body, $headers);
            Host::enter($shop);

            return [200, BusCall::handle($shop, $payload), $shop->secret()];
        }
        if ($method === 'POST' && str_starts_with($path, '/webhook/')) {
            [$shop, $payload] = Shops::sender($body, $headers);
            Host::enter($shop);
            Events::webhook($shop, $payload);

            return [204, null, $shop->secret()];
        }
        if (str_starts_with($path, '/admin/') || str_starts_with($path, '/api/') || str_starts_with($path, '/bundles/')) {
            return Admin::serve($method, $path, $query, $headers, $body);
        }

        throw new Refused(404, 'Nothing is served at ' . $path . '.');
    }
}
