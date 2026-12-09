<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\ShopwareHttpException;
use Shopware\Core\PlatformRequest;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\Session\Session;
use Symfony\Component\HttpFoundation\Session\Storage\MockArraySessionStorage;
use Symfony\Component\HttpKernel\Event\ControllerEvent;
use Symfony\Component\HttpKernel\Event\RequestEvent;
use Symfony\Component\HttpKernel\Event\ResponseEvent;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\HttpKernel\HttpKernelInterface;
use Symfony\Component\HttpKernel\KernelEvents;
use Zx\Host\Host;
use Zx\Host\Refused;
use Zx\Host\Remote\Kernel;
use Zx\Host\Remote\Locator;
use Zx\Host\Remote\Router;
use Zx\Host\Unlinked;

/**
 * A route of the plugin, called through the shop (route.call): the shop has authenticated the request
 * and sends it with its context. The plugin's controller runs here, between the kernel events of the
 * host, so that the plugin's own listeners on its routes (placed in the host by the logic graph) act
 * as they did in the shop. Its exceptions become the answers Shopware would give.
 */
final class RouteRun
{
    /** @param array<string, mixed> $hook @return Response|array<string, mixed> */
    public static function run(array $hook, Request $request, Context|SalesChannelContext|null $context): Response|array
    {
        $linker = Host::linker();
        /** @var Router $router */
        $router = $linker->get('router');
        $name = (string) ($hook['route'] ?? '');
        $route = $router->plugin()->get($name) ?? throw new Refused(404, 'The plugin has no route ' . $name . '.');
        $scope = (array) ($hook['scope'] ?? []);
        $plain = $context instanceof SalesChannelContext ? $context->getContext() : $context;
        if ($plain !== null) {
            self::privileges($plain);
        }
        $attributes = $request->attributes->all();
        foreach ($route->compile()->getPathVariables() as $variable) {
            $attributes['_route_params'][$variable] = $attributes[$variable] ?? null;
        }
        $request->attributes->replace($route->getDefaults() + $attributes + ['_route' => $name]);
        if ($plain !== null) {
            $request->attributes->set(PlatformRequest::ATTRIBUTE_CONTEXT_OBJECT, $plain);
        }
        if ($context instanceof SalesChannelContext) {
            $request->attributes->set(PlatformRequest::ATTRIBUTE_SALES_CHANNEL_CONTEXT_OBJECT, $context);
            $shop = Host::shop();
            $shop->accessKey = $context->getSalesChannel()->getAccessKey();
            $shop->contextToken = $context->getToken();
        }
        if (!$request->hasSession()) {
            $request->setSession(new Session(new MockArraySessionStorage()));
        }
        $linker->get('request_stack')->push($request);
        $dispatcher = $linker->has('event_dispatcher') ? $linker->get('event_dispatcher') : null;
        $kernel = new Kernel();
        try {
            if ($dispatcher !== null) {
                $event = new RequestEvent($kernel, $request, HttpKernelInterface::MAIN_REQUEST);
                $dispatcher->dispatch($event, KernelEvents::REQUEST);
                if ($event->hasResponse()) {
                    return self::answer($event->getResponse(), $request, $kernel, $dispatcher);
                }
            }
            [, $action] = explode('::', (string) $route->getDefault('_controller'));
            $controller = $linker->get((string) $route->getDefault('_service'));
            if (method_exists($controller, 'setContainer')) {
                $controller->setContainer(new Locator());
            }
            $callable = [$controller, $action];
            if ($dispatcher !== null) {
                $event = new ControllerEvent($kernel, $callable, $request, HttpKernelInterface::MAIN_REQUEST);
                $dispatcher->dispatch($event, KernelEvents::CONTROLLER);
            }
            $sales = $context instanceof SalesChannelContext ? $context : null;
            $response = $controller->$action(...Call::arguments(new \ReflectionMethod($controller, $action), $request, $sales, $plain));
            if (!$response instanceof Response) {
                throw new Unlinked('The controller returned ' . get_debug_type($response) . ' instead of a response.');
            }

            return self::answer($response, $request, $kernel, $dispatcher);
        } catch (HttpExceptionInterface|ShopwareHttpException $e) {
            $status = $e instanceof HttpExceptionInterface ? $e->getStatusCode() : $e->getStatusCode();
            $code = $e instanceof ShopwareHttpException ? $e->getErrorCode() : 'ZX_HOST__' . strtoupper((new \ReflectionClass($e))->getShortName());

            return new JsonResponse(['errors' => [['status' => (string) $status, 'code' => $code,
                'title' => Response::$statusTexts[$status] ?? 'Error', 'detail' => $e->getMessage()]]], $status,
                $e instanceof HttpExceptionInterface ? $e->getHeaders() : []);
        } finally {
            $linker->get('request_stack')->pop();
        }
    }

    /**
     * The caller's privileges, as the plugin installed in the shop would see them. The app itself (its
     * own integration) holds the plugin's own privileges, as in the host (AppSource). A user keeps the
     * privileges of their role, plus what the plugin's enrichPrivileges() maps to those roles.
     */
    private static function privileges(Context $context): void
    {
        $source = $context->getSource();
        if (!$source instanceof \Shopware\Core\Framework\Api\Context\AdminApiSource || $source->isAdmin()) {
            return;
        }
        $app = \Zx\Host\AppSource::current();
        if ($source->getIntegrationId() !== null && $source->getIntegrationId() === $app->getIntegrationId()) {
            (fn () => $this->source = $app)->call($context);

            return;
        }
        $class = (string) (Host::$config['plugin']['class'] ?? '');
        if ($class === '' || !class_exists($class) || !method_exists($class, 'enrichPrivileges')) {
            return;
        }
        try {
            $mapping = (array) (new \ReflectionClass($class))->newInstanceWithoutConstructor()->enrichPrivileges();
        } catch (\Throwable) {
            return;
        }
        $permissions = $source->getPermissions();
        foreach ($mapping as $role => $added) {
            if (\in_array($role, $permissions, true)) {
                $permissions = array_merge($permissions, (array) $added);
            }
        }
        $source->setPermissions(array_values(array_unique($permissions)));
    }

    /** @return Response|array<string, mixed> */
    private static function answer(Response $response, Request $request, Kernel $kernel, ?object $dispatcher): Response|array
    {
        if ($dispatcher !== null) {
            $event = new ResponseEvent($kernel, $request, HttpKernelInterface::MAIN_REQUEST, $response);
            $dispatcher->dispatch($event, KernelEvents::RESPONSE);
            $response = $event->getResponse();
        }
        $renders = Host::linker()->get('twig')->renders;
        $content = (string) $response->getContent();
        if (isset($renders[$content])) {
            [$view, $parameters] = $renders[$content];
            unset($parameters['context'], $parameters['activeRoute'], $parameters['controllerName'], $parameters['controllerAction']);
            $flashes = [];
            if ($request->hasSession() && method_exists($request->getSession(), 'getFlashBag')) {
                foreach ($request->getSession()->getFlashBag()->all() as $type => $messages) {
                    foreach ($messages as $message) {
                        $flashes[] = ['type' => $type, 'message' => $message];
                    }
                }
            }

            return ['zxRender' => $view, 'parameters' => $parameters, 'status' => $response->getStatusCode(), 'flashes' => $flashes];
        }

        return $response;
    }
}
