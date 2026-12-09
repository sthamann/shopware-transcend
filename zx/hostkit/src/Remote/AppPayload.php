<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\App\Payload\AppPayloadServiceHelper;
use Shopware\Core\Framework\App\Payload\Source;
use Zx\Host\Host;
use Zx\Host\Unlinked;

/**
 * Where a payload to an app's server says it comes from: the shop's address and id, which the host has from
 * the shop's registration. The shop does not run this service for apps (it signs with the secrets of every
 * app), so what needs a secret, encoding and signing a request, stays the shop's.
 */
class AppPayload extends AppPayloadServiceHelper
{
    public function __construct()
    {
    }

    public function buildSource(string $appVersion, string $appName): Source
    {
        $shop = Host::shop();

        return new Source($shop->publicUrl(), $shop->id, $appVersion);
    }

    public function createWebhookRequest(...$arguments): never
    {
        throw new Unlinked('A request to an app server is signed with that app\'s secret: the shop makes it, not the host.');
    }

    public function encode(...$arguments): never
    {
        throw new Unlinked('Encoding a payload for an app server is the shop\'s: the host does not have the app\'s entities as the shop encodes them.');
    }

    public function createRequestOptions(...$arguments): never
    {
        throw new Unlinked('A request to an app server is signed with that app\'s secret: the shop makes it, not the host.');
    }
}
