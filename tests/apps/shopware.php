<?php declare(strict_types=1);
// Run only from a new disposable Shopware 6.7.17.0 project with the example plugin activated.
use Shopware\Core\Framework\Adapter\Kernel\KernelFactory;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\Uuid\Uuid;
use Shopware\Core\Defaults;
use Shopware\Core\Kernel;
use Symfony\Component\Dotenv\Dotenv;
use Symfony\Component\HttpFoundation\Request;

function check(bool $ok, string $reason): void {
    if (!$ok) throw new RuntimeException($reason);
}

$origin = 'http://127.0.0.1:19838';
$dsn = parse_url((string)getenv('DATABASE_URL'));
check(getenv('ZX_DISPOSABLE_SHOP') === '1' && ($dsn['host'] ?? null) === 'localhost'
    && ($dsn['path'] ?? null) === '/ucir' && getenv('APP_URL') === $origin
    && getenv('MAILER_DSN') === 'null://null' && getenv('ZX_UCIR_EXECUTION'),
    'Requires local disposable ucir database, null mailer, loopback and execution pin');
$root = getcwd();
$loader = require $root.'/vendor/autoload.php';
(new Dotenv())->bootEnv($root.'/.env');
$_SERVER['PROJECT_ROOT'] = $root;
$kernel = KernelFactory::create('prod', false, $loader);
$kernel->boot();
$db = Kernel::getConnection();
check($db->fetchOne('SELECT DATABASE()') === 'ucir', 'Wrong database');
$shop = $db->fetchAssociative("SELECT lower(hex(id)) AS id,access_key FROM sales_channel
    WHERE type_id=unhex('8a243080f92e4c719546314b577cf82b') LIMIT 1");
$tax = $db->fetchOne('SELECT lower(hex(id)) FROM tax WHERE tax_rate=19 LIMIT 1');
$country = $db->fetchOne("SELECT lower(hex(id)) FROM country WHERE iso='DE'");
$s = $db->fetchOne("SELECT lower(hex(id)) FROM salutation WHERE salutation_key='not_specified'");
$address = ['firstName'=>'Synthetic', 'lastName'=>'Customer', 'street'=>'Example 1',
    'zipcode'=>'10115', 'city'=>'Berlin', 'countryId'=>$country, 'salutationId'=>$s];

foreach ([[30, '2099-12-19', 3868], [30, null, 3868], [45, null, 5355], [30, '2000-01-01', null]] as [$net,$date,$expected]) {
    $id = Uuid::randomHex();
    $kernel->getContainer()->get('product.repository')->create([['id'=>$id, 'name'=>'Transcend test',
        'productNumber'=>'DEMO-'.$id, 'stock'=>100, 'active'=>true, 'taxId'=>$tax,
        'price'=>[['currencyId'=>Defaults::CURRENCY, 'gross'=>round(1.19*$net,2), 'net'=>$net,'linked'=>true]],
        'visibilities'=>[['salesChannelId'=>$shop['id'], 'visibility'=>30]]]], Context::createDefaultContext());
    $token = Uuid::randomHex();
    $api = function ($route, $body, $method='POST', $reject=false) use ($origin,$shop,$kernel,&$token) {
        $request = Request::create($origin.'/store-api/'.$route, $method, [], [], [], [
            'HTTP_SW_ACCESS_KEY'=>$shop['access_key'], 'HTTP_SW_CONTEXT_TOKEN'=>$token,
            'HTTP_ACCEPT'=>'application/json', 'CONTENT_TYPE'=>'application/json'], json_encode((object)$body));
        $response = $kernel->handle($request);
        $token = $response->headers->get('sw-context-token') ?: $token;
        if ($reject) {
            check($response->isClientError(), 'Expected 4xx rejection, got '.$response->getStatusCode());
            return null;
        }
        check($response->isSuccessful(), $route.' failed with '.$response->getStatusCode());
        return json_decode($response->getContent(), true, flags: JSON_THROW_ON_ERROR);
    };
    $api('checkout/cart/line-item', ['items'=>[['type'=>'product', 'referencedId'=>$id, 'id'=>$id,'quantity'=>1]]]);
    $api('account/register', ['guest'=>true, 'email'=>$id.'@example.invalid', 'firstName'=>'Synthetic',
        'lastName'=>'Customer', 'salutationId'=>$s, 'billingAddress'=>$address,
        'acceptedDataProtection'=>true, 'storefrontUrl'=>$origin]);
    $cart = $api('checkout/cart', [], 'GET');
    check(count($cart['lineItems']) === ($net < 45 ? 2 : 1), 'Wrong fee count');
    $count = $db->fetchOne('SELECT COUNT(*) FROM `order`');
    $body = ['tos'=>true];
    if ($date !== null) $body['ucir'] = ['acme_delivery_date'=>$date];
    $order = $api('checkout/order', $body, 'POST', $expected === null);
    check($db->fetchOne('SELECT COUNT(*) FROM `order`') == $count + (int)($expected !== null), 'Order count');
    if ($expected !== null) {
        $row = $db->fetchAssociative('SELECT amount_total, custom_fields FROM `order` WHERE id=unhex(?)', [$order['id']]);
        check((int)round(100*$row['amount_total']) === $expected, 'Order total');
        $field = json_decode($row['custom_fields'] ?? '{}', true)['zx_checkout_portable__acme_delivery_date'] ?? null;
        check(($field === null ? null : substr($field,0,10)) === $date, 'Persisted date');
    }
    echo json_encode(compact('net','date','expected')), PHP_EOL;
}
