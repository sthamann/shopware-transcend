<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\Service;

use Shopware\Core\System\SystemConfig\SystemConfigService;
use Symfony\Contracts\HttpClient\HttpClientInterface;

class ErpClient
{
    private const FALLBACK = 'https://erp.example.com/api/v2';

    public function __construct(
        private readonly HttpClientInterface $client,
        private readonly SystemConfigService $config,
        private readonly int $timeout
    ) {
    }

    public function push(object $order, iterable $bundles): void
    {
        $url = $this->config->getString('SwagExamplePlugin.config.erpUrl') ?: self::FALLBACK;
        $this->client->request('POST', $url . '/orders', [
            'timeout' => $this->timeout,
            'json' => ['order' => $order, 'bundles' => $bundles],
        ]);
        $this->config->set('SwagExamplePlugin.config.lastSync', date('c'));
    }
}
