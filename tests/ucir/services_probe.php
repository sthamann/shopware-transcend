<?php
// Optional integration probe for trusted UCP and ACP distributions.
// Exercise only in-memory service methods. Never query the DAL.
require getenv('SHOPWARE_AUTOLOAD');
require $argv[1].'/SwagUcp/src/Service/CapabilityNegotiationService.php';
require $argv[1].'/AcpShopwarePlugin/src/Service/AcpComplianceService.php';
use Symfony\Component\HttpFoundation\Request;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
$svc=new SwagUcp\Service\CapabilityNegotiationService();
$repo=(new ReflectionClass(EntityRepository::class))->newInstanceWithoutConstructor();
$acp=new Acp\ShopwarePlugin\Service\AcpComplianceService($repo,'unused-local-test');
$result=[];
foreach(['','wrong','2025-09-29','2026-01-11'] as $header) {
  $request=Request::create('/version','POST',[],[],[],['HTTP_API_VERSION'=>$header]);
  $r=$acp->validateApiVersion($request);
  $result[]=[$r?->getStatusCode(),$r?->getContent()];
}
foreach([[],['payment_provider'=>['provider'=>'existing']]] as $v) $result[]=$acp->addPaymentProviderInfo($v);
foreach(['https://local.test','https://local.test/'] as $url) $result[]=$acp->formatOrderObject('A','2',$url);
$dates=['2024-06-01','2026-01-11','2026-06-01','broken'];
foreach($dates as $a)foreach($dates as $b)foreach(['checkout','order','other'] as $name)foreach([true,false] as $available){
  $profile=['ucp'=>['capabilities'=>[['name'=>$name,'version'=>$a]]]];
  $caps=$available?[['name'=>'checkout','version'=>$b],['name'=>'order','version'=>$b]]:[];
  $result[]=$svc->negotiate($profile,$caps);
}
if (getenv('ZX_PROBE_BENCH')) {
    $items = [['name'=>'checkout','version'=>'2026-01-11'],['name'=>'order','version'=>'2026-01-11']];
    $profile = ['ucp'=>['capabilities'=>$items]];
    for ($i=0; $i<500; ++$i) $svc->negotiate($profile,$items);
    $ns = [];
    for ($i=0; $i<2000; ++$i) {
        $start = hrtime(true);
        $r = $svc->negotiate($profile,$items);
        $ns[] = hrtime(true)-$start;
        if ($r!==$items) throw new RuntimeException('Unexpected negotiation result');
    }
    sort($ns);
    fwrite(STDERR,"Negotiation median ".$ns[1000]." ns, p95 ".$ns[1900]." ns\n");
}
echo json_encode($result,JSON_THROW_ON_ERROR);
