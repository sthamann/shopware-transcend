<?php declare(strict_types=1);

namespace Zx\Bus\Api;

use Doctrine\DBAL\Connection;
use Shopware\Core\Framework\Api\Context\AdminApiSource;
use Shopware\Core\Framework\Context;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\Routing\Attribute\Route;
use Zx\Bus\Registry;
use Zx\Bus\Schema;
use Zx\Bus\ShopServices;

/**
 * POST /api/_action/zx-bus/service {service, method, args}: a service of the shop, run for the app
 * whose integration makes the call (ShopServices). POST /api/_action/zx-bus/schema {sql}: a column,
 * index or foreign key the app's plugin adds to a table of the shop in a migration (Schema). Only an
 * app's integration may call them.
 */
#[Route(defaults: ['_routeScope' => ['api']])]
class ServiceController
{
    public function __construct(
        private readonly ShopServices $services,
        private readonly Connection $connection,
        private readonly ?Schema $schema = null,
        private readonly string $projectDir = '',
    ) {
    }

    /**
     * Who the calling app is in this shop: its integration and the privileges of its role. The host
     * acts as the app, and code of the plugin that checks a privilege asks the host's context.
     */
    #[Route(path: '/api/_action/zx-bus/whoami', name: 'api.action.zx_bus.whoami', methods: ['GET'])]
    public function whoami(Context $context): JsonResponse
    {
        $source = $context->getSource();
        if (!$source instanceof AdminApiSource || $source->getIntegrationId() === null) {
            return new JsonResponse(['errors' => [['detail' => 'only an app asks who it is']]], 403);
        }

        return new JsonResponse(['integrationId' => $source->getIntegrationId(), 'admin' => $source->isAdmin(), 'permissions' => array_values($source->getPermissions())]);
    }

    #[Route(path: '/api/_action/zx-bus/service', name: 'api.action.zx_bus.service', methods: ['POST'])]
    public function call(Request $request, Context $context): JsonResponse
    {
        $source = $context->getSource();
        $integration = $source instanceof AdminApiSource ? $source->getIntegrationId() : null;
        $app = $integration === null ? false : $this->connection->fetchOne(
            'SELECT name FROM app WHERE integration_id = :id AND active = 1', ['id' => hex2bin($integration)]);
        if (!\is_string($app)) {
            return new JsonResponse(['errors' => [['detail' => 'only an active app runs shop services']]], 403);
        }
        $body = json_decode((string) $request->getContent(), true);
        try {
            $answer = $this->services->run($app, (string) ($body['service'] ?? ''), (string) ($body['method'] ?? ''), (array) ($body['args'] ?? ['l' => []]), $context);
        } catch (\DomainException $e) {
            return new JsonResponse(['errors' => [['code' => 'ZX_BUS_SERVICE_REFUSED', 'detail' => $e->getMessage()]]], 403);
        }

        return new JsonResponse($answer);
    }

    #[Route(path: '/api/_action/zx-bus/schema', name: 'api.action.zx_bus.schema', methods: ['POST'])]
    public function schema(Request $request, Context $context): JsonResponse
    {
        $source = $context->getSource();
        $integration = $source instanceof AdminApiSource ? $source->getIntegrationId() : null;
        $app = $integration === null ? false : $this->connection->fetchAssociative(
            'SELECT LOWER(HEX(id)) AS id, name FROM app WHERE integration_id = :id AND active = 1', ['id' => hex2bin($integration)]);
        // only an app that carries a plugin for this bus: its migrations are the plugin's
        $zx = array_map(static fn (string $file): string => basename(\dirname($file, 2)), Registry::appFiles($this->projectDir));
        if (!\is_array($app) || $this->schema === null || !\in_array($app['name'], $zx, true)) {
            return new JsonResponse(['errors' => [['detail' => 'only an active app of the ZX bus changes tables of the shop']]], 403);
        }
        $body = json_decode((string) $request->getContent(), true);
        try {
            $changes = $this->schema->alter((string) $app['id'], (string) ($body['sql'] ?? ''));
        } catch (\DomainException $e) {
            return new JsonResponse(['errors' => [['code' => 'ZX_BUS_SCHEMA_REFUSED', 'detail' => $e->getMessage()]]], 422);
        }

        return new JsonResponse(['changes' => $changes]);
    }
}
