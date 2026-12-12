<?php declare(strict_types=1);
// Optional test on trusted distributions. All state lives in this process.
require getenv('SHOPWARE_AUTOLOAD');
require $argv[1].'/SwagUcp/src/Entity/UcpCheckoutSession.php';
require $argv[1].'/SwagUcp/src/Service/DiscoveryService.php';
require $argv[1].'/SwagUcp/src/Service/KeyManagementService.php';
require $argv[1].'/AcpShopwarePlugin/src/Core/Content/CheckoutSession/CheckoutSessionEntity.php';

use Shopware\Core\System\SystemConfig\SystemConfigService;
use Acp\ShopwarePlugin\Core\Content\CheckoutSession\CheckoutSessionEntity;

$ucp = new SwagUcp\Entity\UcpCheckoutSession();
$acp = new CheckoutSessionEntity();
$config = (new ReflectionClass(SystemConfigService::class))->newInstanceWithoutConstructor();
$keys = new class extends SwagUcp\Service\KeyManagementService {
    public array $observed = [];
    public function __construct() {}
    public function getPublicKeys(string $salesChannelId): array {
        $this->observed[] = $salesChannelId;
        if ($salesChannelId === 'error') throw new DomainException('offline');
        return ['channel'=>$salesChannelId];
    }
};
$discovery = new SwagUcp\Service\DiscoveryService($config, $keys);
$out = [];
foreach (['open', 'confirmed', 'paid', 'cancelled'] as $i=>$status) {
    $id = $i === 0 ? null : "order-$i";
    $content = ['line'=>[$i, $status, true, null], 'note'=>'Grüße'];
    $when = new DateTimeImmutable("2026-01-0".($i+1)."T12:00:00Z");
    $ucp->setId("cart-$i");
    $ucp->setStatus($status);
    $ucp->setOrderId($id);
    $ucp->setCheckoutData($content);
    $ucp->setExpiresAt($when);
    $acp->setCartToken($ucp->getId());
    $acp->setOrderId($id);
    $acp->setStatus($ucp->getStatus());
    $acp->setData(json_encode($content, JSON_THROW_ON_ERROR));
    $acp->setPaymentStatus($status);
    $out[] = [$ucp->getId(), $ucp->getStatus(), $ucp->getOrderId(), $ucp->getCheckoutData(),
        $ucp->getExpiresAt() === $when, $acp->getCartToken(), $acp->getOrderId(),
        $acp->getStatus(), $acp->getData(), $acp->getPaymentStatus()];
}
foreach (['web','error','mobile'] as $name) {
    try { $out[]=$discovery->getSigningKeys($name); }
    catch (DomainException $e) { $out[]=$e->getMessage(); }
}
if ($keys->observed!==['web','error','mobile']) throw new LogicException('Duplicate call');
$out[]=$keys->observed;
echo json_encode($out, JSON_THROW_ON_ERROR);
