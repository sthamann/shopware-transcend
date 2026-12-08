<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\SalesChannel\CartService;
use Shopware\Core\Checkout\Customer\CustomerEntity;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\Validation\DataBag\QueryDataBag;
use Shopware\Core\Framework\Validation\DataBag\RequestDataBag;
use Shopware\Core\PlatformRequest;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\Session\Session;
use Symfony\Component\HttpFoundation\Session\Storage\MockArraySessionStorage;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Routing\Route;
use Zx\Host\Host;
use Zx\Host\Remote\Forwarder;
use Zx\Host\Remote\Locator;
use Zx\Host\Remote\Router;
use Zx\Host\Revive;
use Zx\Host\ShopClient;
use Zx\Host\Unlinked;

/**
 * A storefront route of the plugin, called through the shop's context gateway.
 *
 * The shop sends the customer's context and cart, signed; the browser adds which route it wants and
 * with what. The controller runs as it is. What it answers (render this view, go to that route, this
 * JSON) is written into a ticket in the shop, where a script turns it into the real response.
 */
final class Call
{
    /**
     * @param array<string, mixed> $payload
     *
     * @return list<mixed> gateway commands: none; the answer goes through the ticket
     */
    public static function gateway(ShopClient $shop, array $payload): array
    {
        $zx = $payload['data']['zx'] ?? null;
        if (!\is_array($zx)) {
            return [];
        }
        $ticket = (string) ($zx['ticket'] ?? '');
        if (!preg_match('/^[0-9a-f]{32}$/', $ticket)) {
            throw new \Zx\Host\Refused(400, 'The call carries no ticket.');
        }
        $started = microtime(true);
        try {
            $answer = self::run($shop, $payload, $zx);
        } catch (\Throwable $e) {
            Host::log(sprintf('%s failed: %s: %s at %s:%d', $zx['hook'] ?? '?', $e::class, $e->getMessage(), $e->getFile(), $e->getLine()));
            $status = $e instanceof HttpExceptionInterface ? $e->getStatusCode() : ($e instanceof Unlinked ? 501 : 500);
            $answer = ['type' => 'error', 'status' => $status,
                'message' => Host::dev() || $e instanceof Unlinked ? $e::class . ': ' . $e->getMessage() : 'The request could not be completed.'];
        }
        $answer['took'] = (int) round((microtime(true) - $started) * 1000);
        $shop->admin('POST', '/' . str_replace('_', '-', (string) Host::$config['ticket']), [
            'id' => $ticket, 'route' => substr((string) ($zx['hook'] ?? ''), 0, 250), 'answer' => $answer,
        ]);
        if (Host::dev()) {
            Host::log(sprintf('%s -> %s in %d ms, %d call(s) to the shop', $zx['hook'] ?? '?', $answer['type'], $answer['took'], \count($shop->calls)));
        }

        return [];
    }

    /**
     * @param array<string, mixed> $payload
     * @param array<string, mixed> $zx
     *
     * @return array<string, mixed>
     */
    private static function run(ShopClient $shop, array $payload, array $zx): array
    {
        $linker = Host::linker();
        /** @var Router $router */
        $router = $linker->get('router');
        $name = null;
        foreach ($router->plugin() as $candidate => $route) {
            if ($router->storefront($candidate) && Router::hook($candidate) === ($zx['hook'] ?? null)) {
                $name = $candidate;
                break;
            }
        }
        if ($name === null) {
            return ['type' => 'error', 'status' => 404, 'message' => 'The plugin has no storefront route for ' . ($zx['hook'] ?? '?') . '.'];
        }
        /** @var Route $route */
        $route = $router->plugin()->get($name);
        $method = strtoupper((string) ($zx['method'] ?? 'GET'));
        if ($route->getMethods() && !\in_array($method, $route->getMethods(), true)) {
            return ['type' => 'error', 'status' => 405, 'message' => "$name does not take $method."];
        }

        $context = Revive::object(SalesChannelContext::class, (array) $payload['salesChannelContext']);
        $shop->accessKey = $context->getSalesChannel()->getAccessKey();
        $shop->contextToken = $context->getToken();
        $linker->get(CartService::class)->seed((array) ($payload['cart'] ?? []));
        $router->base = self::base($shop, $zx);

        if ($route->getDefault(PlatformRequest::ATTRIBUTE_LOGIN_REQUIRED) && ($context->getCustomer() === null
            || ($context->getCustomer()->getGuest() && !$route->getDefault(PlatformRequest::ATTRIBUTE_LOGIN_REQUIRED_ALLOW_GUEST)))) {
            return ['type' => 'redirect', 'route' => 'frontend.account.login.page', 'parameters' => [
                'redirectTo' => 'frontend.script_endpoint', 'redirectParameters' => json_encode(['hook' => $zx['hook']] + (array) ($zx['query'] ?? [])),
            ]];
        }

        $query = (array) ($zx['query'] ?? []);
        $form = (array) ($zx['form'] ?? []);
        $attributes = $route->getDefaults();
        $inPath = [];
        foreach ($route->compile()->getPathVariables() as $variable) {
            if (\array_key_exists($variable, $query)) {
                $inPath[$variable] = $query[$variable];
                unset($query[$variable]);
            }
        }
        $request = Request::create($router->base . $route->getPath(), $method, $method === 'GET' ? $query : $form);
        $request->query->replace($query);
        $request->request->replace($form);
        $request->attributes->replace($inPath + $attributes + [
            '_route' => $name, '_route_params' => $inPath,
            PlatformRequest::ATTRIBUTE_SALES_CHANNEL_CONTEXT_OBJECT => $context,
            PlatformRequest::ATTRIBUTE_CONTEXT_OBJECT => $context->getContext(),
            PlatformRequest::ATTRIBUTE_SALES_CHANNEL_ID => $context->getSalesChannelId(),
            'sw-storefront-url' => $router->base, 'sw-sales-channel-absolute-base-url' => $router->base,
            'sw-sales-channel-base-url' => (string) parse_url($router->base, \PHP_URL_PATH),
        ]);
        if (!empty($zx['xhr'])) {
            $request->headers->set('X-Requested-With', 'XMLHttpRequest');
        }
        $sessionFile = Host::var('sessions/' . hash('sha256', $shop->id . '|' . $context->getToken()) . '.json');
        $session = new Session(new MockArraySessionStorage());
        $session->replace(json_decode((string) @file_get_contents($sessionFile), true) ?: []);
        $request->setSession($session);
        $linker->get('request_stack')->push($request);

        [$class, $action] = explode('::', (string) $route->getDefault('_controller'));
        $controller = $linker->get((string) $route->getDefault('_service'));
        if (method_exists($controller, 'setContainer')) {
            $controller->setContainer(new Locator());
        }
        $response = $controller->$action(...self::arguments(new \ReflectionMethod($controller, $action), $request, $context));

        $kept = $session->all();
        $kept === [] ? @unlink($sessionFile) : file_put_contents($sessionFile, json_encode($kept));
        $answer = self::answer($response, $router);
        $translator = $linker->get('translator');
        foreach ($session->getFlashBag()->all() as $type => $messages) {
            foreach ($messages as $message) {
                $answer['flashes'][] = ['type' => $type, 'message' => $message, 'parameters' => $translator->used[$message] ?? new \stdClass()];
            }
        }

        return $answer;
    }

    /** Where the customer's storefront is. The browser says so; it is believed only if the shop has that domain. */
    private static function base(ShopClient $shop, array $zx): string
    {
        $claimed = rtrim((string) ($zx['base'] ?? ''), '/');
        if ($claimed === '' || $claimed === $shop->publicUrl() || !preg_match('#^https?://#', $claimed)) {
            return $shop->publicUrl();
        }
        $file = Host::var('cache/domains-' . preg_replace('/[^A-Za-z0-9]/', '', $shop->id) . '.json');
        $domains = is_file($file) && filemtime($file) > time() - 300 ? json_decode((string) file_get_contents($file), true) : null;
        if (!\is_array($domains)) {
            try {
                $reply = $shop->admin('POST', '/search/sales-channel-domain', ['limit' => 500, 'includes' => ['sales_channel_domain' => ['url']]]);
                $domains = array_map(static fn (array $d): string => rtrim((string) $d['url'], '/'), $reply['data'] ?? []);
                file_put_contents($file, json_encode($domains));
            } catch (\Throwable) {
                $domains = [];
            }
        }

        return \in_array($claimed, $domains, true) ? $claimed : $shop->publicUrl();
    }

    /**
     * What a controller action takes, by type. A storefront route has a sales channel context; a
     * route of the Admin API has a context only.
     *
     * @return list<mixed>
     */
    public static function arguments(\ReflectionMethod $method, Request $request, ?SalesChannelContext $context, ?Context $plain = null): array
    {
        $plain ??= $context?->getContext();
        $out = [];
        foreach ($method->getParameters() as $parameter) {
            $type = $parameter->getType();
            $class = $type instanceof \ReflectionNamedType && !$type->isBuiltin() ? $type->getName() : null;
            $name = $parameter->getName();
            $out[] = match (true) {
                $class === Request::class => $request,
                $class === SalesChannelContext::class => $context,
                $class === Context::class => $plain,
                $class === RequestDataBag::class => new RequestDataBag($request->request->all()),
                $class === QueryDataBag::class => new QueryDataBag($request->query->all()),
                $class === CustomerEntity::class => $context?->getCustomer(),
                $class === Cart::class && $context !== null => Host::linker()->get(CartService::class)->getCart($context->getToken(), $context),
                $class !== null && Host::linker()->has($class) => Host::linker()->get($class),
                $request->attributes->has($name) => self::cast($request->attributes->get($name), $type),
                $parameter->isDefaultValueAvailable() => $parameter->getDefaultValue(),
                default => null,
            };
        }

        return $out;
    }

    private static function cast(mixed $value, ?\ReflectionType $type): mixed
    {
        return match ($type instanceof \ReflectionNamedType ? $type->getName() : '') {
            'int' => (int) $value, 'float' => (float) $value, 'bool' => filter_var($value, \FILTER_VALIDATE_BOOL), 'string' => (string) $value,
            default => $value,
        };
    }

    /** @return array<string, mixed> */
    private static function answer(mixed $response, Router $router): array
    {
        if (!$response instanceof Response) {
            throw new Unlinked('The controller returned ' . get_debug_type($response) . ' instead of a response.');
        }
        $status = $response->getStatusCode();
        if ($response->headers->has(Forwarder::HEADER)) {
            $forward = json_decode((string) $response->headers->get(Forwarder::HEADER), true);

            return self::go($router, (string) $forward['route'], (array) $forward['parameters']);
        }
        if ($response instanceof RedirectResponse) {
            $known = $router->recall($response->getTargetUrl());

            return $known ? self::go($router, $known[0], $known[1]) : ['type' => 'location', 'url' => $response->getTargetUrl()];
        }
        $content = (string) $response->getContent();
        $renders = Host::linker()->get('twig')->renders;
        if (isset($renders[$content])) {
            [$parameters, $loads] = self::plain($renders[$content][1]);

            return ['type' => 'render', 'status' => $status, 'view' => $renders[$content][0], 'parameters' => $parameters, 'loads' => $loads];
        }
        foreach ($renders as $marker => $_) {
            if (str_contains($content, (string) $marker)) {
                throw new Unlinked('The controller put a rendered template inside other output. Templates are rendered in the shop, so only a whole template can be answered.');
            }
        }
        if ($response instanceof JsonResponse || str_contains((string) $response->headers->get('Content-Type'), 'json')) {
            return ['type' => 'json', 'status' => $status, 'data' => json_decode($content, true)];
        }

        return ['type' => 'raw', 'status' => $status, 'body' => $content];
    }

    /** @return array<string, mixed> */
    private static function go(Router $router, string $route, array $parameters): array
    {
        $parameters = array_filter($parameters, static fn ($v) => $v !== null);
        if ($router->storefront($route)) {
            return ['type' => 'redirect', 'route' => 'frontend.script_endpoint', 'parameters' => ['hook' => Router::hook($route)] + $parameters];
        }

        return ['type' => 'redirect', 'route' => $route, 'parameters' => $parameters === [] ? new \stdClass() : $parameters];
    }

    /**
     * Variables for a template, for the way to the shop: see Plain.
     *
     * @param array<string, mixed> $parameters
     *
     * @return array{0: mixed, 1: list<array<string, mixed>>}
     */
    private static function plain(array $parameters): array
    {
        unset($parameters['context'], $parameters['activeRoute'], $parameters['controllerName'], $parameters['controllerAction']);
        $plain = new Plain();
        $data = json_decode((string) json_encode($plain->value($parameters), \JSON_PARTIAL_OUTPUT_ON_ERROR | \JSON_INVALID_UTF8_SUBSTITUTE), true);

        return [$data === [] || $data === null ? new \stdClass() : $data, $plain->loads()];
    }
}
