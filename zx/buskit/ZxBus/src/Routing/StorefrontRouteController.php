<?php declare(strict_types=1);

namespace Zx\Bus\Routing;

use Shopware\Storefront\Controller\StorefrontController;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\HttpException;

/**
 * The shop's controller for a storefront route of an app's plugin. A page the plugin renders
 * (renderStorefront) comes back as its view and variables and is rendered here, as a controller of
 * the storefront renders it: with the theme, the template inheritance, SEO and media URLs.
 */
final class StorefrontRouteController extends StorefrontController
{
    public function __construct(private readonly RouteHook $hook)
    {
    }

    public function handle(Request $request): Response
    {
        $answer = $this->hook->call($request);
        if (\is_array($answer)) {
            if (\is_string($controller = $request->attributes->get('_zxController'))) {
                // the page says which controller it comes from (<body class="is-ctl-... is-act-...">): the plugin's
                $request->attributes->set('_controller', $controller);
            }
            $response = $this->renderStorefront((string) $answer['zxRender'], (array) ($answer['parameters'] ?? []));
            $response->setStatusCode((int) ($answer['status'] ?? 200));
            foreach ((array) ($answer['flashes'] ?? []) as $flash) {
                $this->addFlash((string) ($flash['type'] ?? 'info'), (string) ($flash['message'] ?? ''));
            }

            return $response;
        }
        if ($answer->getStatusCode() === 502 && str_contains((string) $answer->getContent(), 'ZX_BUS_ROUTE')) {
            throw new HttpException(502, 'The app did not answer.'); // the shop's own error page
        }

        return $answer;
    }
}
