<?php declare(strict_types=1);

namespace Zx\Extensions\Controller;

use Shopware\Core\Framework\Context;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\Routing\Attribute\Route;

#[Route(defaults: ['_routeScope' => ['api']])]
final class NoteController
{
    #[Route(path: '/api/_action/zx-note/{orderId}', name: 'api.action.zx_note', requirements: ['orderId' => '[0-9a-f]{32}'], defaults: ['_acl' => ['order:read']], methods: ['GET'])]
    public function note(string $orderId, Request $request, Context $context): JsonResponse
    {
        return new JsonResponse(['orderId' => $orderId]);
    }

    #[Route(path: '/zx-scope/hello', name: 'zx_note.hello', defaults: ['_routeScope' => ['zx_note']], methods: ['GET'])]
    public function hello(Request $request): JsonResponse
    {
        return new JsonResponse(['hello' => $request->query->get('name', 'world'), 'scope' => 'zx_note']);
    }

    #[Route(path: '/zx-note/widget', name: 'frontend.zx_note.widget', defaults: ['_routeScope' => ['storefront'], 'XmlHttpRequest' => true, '_httpCache' => false], methods: ['GET'])]
    public function widget(): JsonResponse
    {
        return new JsonResponse(['ok' => true]);
    }
}
