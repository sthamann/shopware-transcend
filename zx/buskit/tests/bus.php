<?php declare(strict_types=1);

/*
 * The bus without a shop around it: the wire (trees, rebuild, diff, apply), the guard and the cart
 * invariants, each against cases it must take and cases it must refuse. Needs Shopware's classes:
 *
 *   php zx/buskit/tests/bus.php /path/to/shopware/vendor/autoload.php
 *
 * Exit code 0 when every case behaves as stated.
 */

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\AbsolutePriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\CalculatedPrice;
use Shopware\Core\Checkout\Cart\Price\Struct\PercentagePriceDefinition;
use Shopware\Core\Checkout\Cart\Price\Struct\QuantityPriceDefinition;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTax;
use Shopware\Core\Checkout\Cart\Tax\Struct\CalculatedTaxCollection;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRule;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRuleCollection;
use Shopware\Core\Framework\Struct\ArrayStruct;
use Zx\Bus\Cart\CartInvariants;
use Zx\Bus\Guard;
use Zx\Bus\Wire\Changes;
use Zx\Bus\Wire\Foreign;
use Zx\Bus\Wire\Lazy;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\ShopPolicy;
use Zx\Bus\Wire\Tree;
use Zx\Bus\Wire\Trusted;
use Zx\Bus\Wire\WireError;

require $argv[1] ?? 'vendor/autoload.php';
spl_autoload_register(static function (string $class): void {
    if (str_starts_with($class, 'Zx\\Bus\\')) {
        $file = __DIR__ . '/../ZxBus/src/' . str_replace('\\', '/', substr($class, 7)) . '.php';
        is_file($file) && require $file;
    }
});

$failed = 0;
function check(string $name, bool $ok, string $note = ''): void
{
    global $failed;
    $failed += $ok ? 0 : 1;
    printf("%s %-58s %s\n", $ok ? 'ok  ' : 'FAIL', $name, $note);
}

function price(float $total, float $rate = 19.0): CalculatedPrice
{
    $tax = round($total - $total / (1 + $rate / 100), 2);

    return new CalculatedPrice($total, $total, new CalculatedTaxCollection([new CalculatedTax($tax, $rate, $total)]), new TaxRuleCollection([new TaxRule($rate)]));
}

function cart(): Cart
{
    $cart = new Cart('t');
    foreach ([['a', 60.0], ['b', 40.0]] as [$id, $total]) {
        $item = new LineItem($id, LineItem::PRODUCT_LINE_ITEM_TYPE, $id, 1);
        $item->setGood(true)->setStackable(true)->setRemovable(true);
        $item->setPriceDefinition(new QuantityPriceDefinition($total, new TaxRuleCollection([new TaxRule(19)])));
        $item->setPrice(price($total));
        $cart->add($item);
    }

    return $cart;
}

function discount(string $id, string $type, float $total, mixed $definition, float $rate = 19.0): LineItem
{
    $item = new LineItem($id, $type, null, 1);
    $item->setGood($type === LineItem::PRODUCT_LINE_ITEM_TYPE);
    $item->setPriceDefinition($definition);
    $item->setPrice(price($total, $rate));

    return $item;
}

$none = static fn (string $e, ?string $c = null) => null;
$trusted = new Trusted($none);

/** Changes the shop's cart in the host: trees there, the plugin's change, the diff back, applied here. */
function roundTrip(Cart $cart, Closure $change, Trusted $trusted): array
{
    $tree = new Tree();
    $trees = ['cart' => json_decode((string) json_encode($tree->node($cart, ['cart']), JSON_PRESERVE_ZERO_FRACTION), true)];
    $rebuild = new Rebuild($trusted);
    $there = $rebuild->roots($trees);
    $change($there['cart']);
    $ops = json_decode((string) json_encode(Changes::diff($trees, $there, $rebuild->paths), JSON_PRESERVE_ZERO_FRACTION), true);
    $live = ['cart' => $cart];
    Changes::apply($live, $ops, $trusted);

    return $ops;
}

// 1. the wire
$cart = cart();
$tree = (new Tree())->node($cart, ['cart']);
$back = (new Rebuild($trusted))->value(json_decode((string) json_encode($tree, JSON_PRESERVE_ZERO_FRACTION), true), ['cart']);
check('a cart crosses and comes back equal', $back == $cart);
check('a float stays a float', is_float($back->getPrice()->getTotalPrice()));

$cart = cart();
$ops = roundTrip($cart, static function (Cart $c): void {
    $c->getLineItems()->get('a')->setPayloadValue('zx', ['level' => 2]);
}, $trusted);
check('a payload change is one operation', count($ops) === 1 && $cart->getLineItems()->get('a')->getPayloadValue('zx') === ['level' => 2], json_encode(array_column($ops, 'p')));

$cart = cart();
roundTrip($cart, static function (Cart $c): void {
    $c->add(discount('d', LineItem::DISCOUNT_LINE_ITEM, -5.0, new PercentagePriceDefinition(-5)));
}, $trusted);
check('an added line item arrives as an object of its class', $cart->getLineItems()->get('d') instanceof LineItem && $cart->getLineItems()->get('d')->getPrice()->getTotalPrice() === -5.0);

$cart = cart();
roundTrip($cart, static function (Cart $c): void {
    $c->remove('b');
}, $trusted);
check('a removed line item is removed', !$cart->has('b') && $cart->has('a'));

$cart = cart();
$shared = new ArrayStruct(['x' => 1]);
$cart->getLineItems()->get('a')->addExtension('one', $shared);
roundTrip($cart, static function (Cart $c): void {
    $c->getLineItems()->get('b')->addExtension('two', $c->getLineItems()->get('a')->getExtension('one'));
}, $trusted);
check('an object put at a second place is the same object', $cart->getLineItems()->get('b')->getExtension('two') === $shared);

$cart = cart();
$a = $cart->getLineItems()->get('a');
roundTrip($cart, static function (Cart $c): void {
    $c->getLineItems()->sort(static fn (LineItem $x, LineItem $y) => strcmp($y->getId(), $x->getId()));
}, $trusted);
check('a new order keeps the objects', array_keys($cart->getLineItems()->getElements()) === ['b', 'a'] && $cart->getLineItems()->get('a') === $a);

$cart = cart();
$ops = roundTrip($cart, static function (Cart $c): void {
}, $trusted);
check('no change, no operation', $ops === [], json_encode($ops));

// a class only the plugin has: the shop gets a stand-in that keeps what the plugin serialized
$node = ['o' => 'Vendor\\Plugin\\Teaser', 'id' => 1, 'p' => ['names' => ['l' => ['A', 'B']]], 'j' => ['names' => ['A', 'B'], 'apiAlias' => 'teaser'],
    's' => ['Shopware\\Core\\Framework\\Struct\\Struct']];
$built = (new Rebuild(new ShopPolicy($none)))->value($node, ['x']);
check('a class of the plugin arrives as a Foreign stand-in', $built instanceof Foreign && $built->getNames() === ['A', 'B'] && $built->jsonSerialize()['apiAlias'] === 'teaser', $built::class);
// a line item of the plugin's own class: a real LineItem in the shop, the plugin's class kept, stored and read back
$node = ['o' => 'Vendor\\Plugin\\SurchargeLineItem', 'id' => 1, 'p' => ['id' => 'fee', 'type' => 'fee', 'quantity' => 1, 'icon' => 'box'],
    's' => [LineItem::class, 'Shopware\\Core\\Framework\\Struct\\Struct']];
$built = (new Rebuild(new ShopPolicy($none)))->value($node, ['x']);
$again = unserialize(serialize($built));
check('a plugin\'s LineItem arrives as a LineItem', $built instanceof LineItem && $built instanceof Foreign && $built->getId() === 'fee' && $built->icon === 'box'
    && $built->zxClass() === 'Vendor\\Plugin\\SurchargeLineItem', $built::class);
check('a plugin\'s LineItem is stored and read back', $again instanceof LineItem && $again->getId() === 'fee' && $again->icon === 'box');
$items = new \Shopware\Core\Checkout\Cart\LineItem\LineItemCollection([$built]);
check('the dry run builds it too', (new Rebuild($trusted))->value($node, ['x']) instanceof LineItem && $items->has('fee'));
try {
    (new Rebuild(new ShopPolicy($none)))->value(['o' => 'Symfony\\Component\\Process\\Process', 'id' => 1, 'p' => []], ['x']);
    check('the shop builds no class that is not a struct', false);
} catch (WireError $e) {
    check('the shop builds no class that is not a struct', true, $e->getMessage());
}

// a cart error of Shopware crosses (a validator of the plugin adds one), without the host's stack; any other exception does not
$error = new \Shopware\Core\Checkout\Cart\Error\GenericCartError('wc-notice-1', 'wc-notice', ['message' => 'At most 10.'], 20, true, false, false);
$node = json_decode((string) json_encode((new Tree())->node($error, ['x']), JSON_PRESERVE_ZERO_FRACTION), true);
$built = (new Rebuild(new ShopPolicy($none)))->value($node, ['x']);
check('a cart error of Shopware arrives as itself', $built instanceof \Shopware\Core\Checkout\Cart\Error\GenericCartError && $built->getMessageKey() === 'wc-notice'
    && $built->getParameters() === ['message' => 'At most 10.'] && $built->blockOrder());
try {
    (new Rebuild(new ShopPolicy($none)))->value(json_decode((string) json_encode((new Tree())->node(new \RuntimeException('x'), ['x'])), true), ['x']);
    check('an exception that is no cart error is not built', false);
} catch (WireError $e) {
    check('an exception that is no cart error is not built', true);
}

// a route's request crosses with its body; its answer comes back as the response the controller gave
$wire = static fn (mixed $v) => (new Rebuild(new ShopPolicy($none)))->value(json_decode((string) json_encode((new Tree())->node($v, ['x']), JSON_PRESERVE_ZERO_FRACTION), true), ['x']);
$request = \Symfony\Component\HttpFoundation\Request::create('/pickghost/3pl/data?x=1', 'POST', [], [], [], ['CONTENT_TYPE' => 'application/json'], '{"code":"abc"}');
$back = $wire($request);
check('a request crosses with its body', $back instanceof \Symfony\Component\HttpFoundation\Request && $back->getContent() === '{"code":"abc"}' && $back->query->get('x') === '1' && $back->getMethod() === 'POST');
$json = new \Symfony\Component\HttpFoundation\JsonResponse(['error' => 'Unknown access code'], 403, ['Cache-Control' => 'no-store']);
$json->headers->setCookie(\Symfony\Component\HttpFoundation\Cookie::create('zx', 'v1'));
$back = $wire($json);
check('a JSON response comes back with status, headers and cookies', $back instanceof \Symfony\Component\HttpFoundation\JsonResponse && $back->getStatusCode() === 403
    && json_decode((string) $back->getContent(), true) === ['error' => 'Unknown access code'] && str_contains((string) $back->headers->get('Cache-Control'), 'no-store')
    && ($back->headers->getCookies()[0] ?? null)?->getValue() === 'v1', $back::class);
$back = $wire(new \Symfony\Component\HttpFoundation\RedirectResponse('/account', 302));
check('a redirect comes back as a redirect', $back instanceof \Symfony\Component\HttpFoundation\RedirectResponse && $back->getTargetUrl() === '/account' && $back->getStatusCode() === 302);
$back = $wire(new \Symfony\Component\HttpFoundation\Response('<p>x</p>', 200, ['Content-Type' => 'text/html; charset=utf-8']));
check('a page comes back as a page', $back instanceof \Symfony\Component\HttpFoundation\Response && $back->getContent() === '<p>x</p>' && str_starts_with((string) $back->headers->get('Content-Type'), 'text/html'));

// a value class of Shopware that is no struct (a stock decorator returns one) is built; a service of Shopware is not
$stock = (new Rebuild(new ShopPolicy($none)))->value(['o' => 'Shopware\\Core\\Content\\Product\\Stock\\StockDataCollection', 'id' => 1, 'p' => []], ['x']);
check('a value class of Shopware that is no struct is built', $stock instanceof \Shopware\Core\Content\Product\Stock\StockDataCollection, $stock::class);
\Zx\Bus\Wire\Opaque::services(['Shopware\\Core\\Checkout\\Cart\\Processor']); // as the shop fills it from its container
foreach (['Shopware\\Core\\Checkout\\Cart\\Processor', 'Shopware\\Core\\Framework\\Api\\Exception\\MissingPrivilegeException'] as $refused) {
    try {
        (new Rebuild(new ShopPolicy($none)))->value(['o' => $refused, 'id' => 1, 'p' => []], ['x']);
        check('the shop builds no service or exception of Shopware: ' . substr($refused, strrpos($refused, '\\') + 1), false);
    } catch (WireError $e) {
        check('the shop builds no service or exception of Shopware: ' . substr($refused, strrpos($refused, '\\') + 1), true, $e->getMessage());
    }
}

// lazy views: a large object crosses as a ghost and is sent when it is read
$shared = new ArrayStruct(['name' => 'shared']);
$big = new ArrayStruct(['text' => str_repeat('x', 5000), 'shared' => $shared]);
$small = new ArrayStruct(['n' => 1, 'shared' => $shared]);
$root = new ArrayStruct(['big' => $big, 'small' => $small]);
$full = ['root' => (new Tree())->node($root, ['root'])];
$lazy = new Lazy($full, [], static fn (string $c) => true);
$view = $lazy->view();
$bigNode = $view['root']['p']['data']['a']['big'];
check('a large object is sent as a ghost', isset($bigNode['g']) && strlen((string) json_encode($view)) < 2000, (string) strlen((string) json_encode($view)));
check('what it held first moves to where the view meets it', isset($view['root']['p']['data']['a']['small']['p']['data']['a']['shared']['o']));
[$nodes] = $lazy->expand([(int) $bigNode['id']]);
$filled = Lazy::fill($view, $nodes);
check('its node, sent later, refers to what was sent', isset($filled['root']['p']['data']['a']['big']['p']['data']['a']['shared']['r']));
$back = (new Rebuild($trusted))->roots($filled)['root'];
check('built again with references in any order, it is the same graph', $back == $root && $back['big']['shared'] === $back['small']['shared']);
$ghostClass = 'ZxTestGhost';
eval('class ' . $ghostClass . \Symfony\Component\VarExporter\ProxyHelper::generateLazyGhost(new ReflectionClass(ArrayStruct::class)));
$touched = [];
$ghosts = static function (string $class, int $id, array $path) use ($ghostClass, &$touched): object {
    return $ghostClass::createLazyGhost(static function () use ($id, &$touched): void {
        $touched[] = $id;
        throw new RuntimeException('needs ' . $id);
    });
};
$rebuild = new Rebuild($trusted, null, $ghosts);
$there = $rebuild->roots($view);
$there['root']['small']['n'] = 2;
$ops = Changes::diff($view, $there, $rebuild->paths);
check('a ghost nobody read stays out of the changes', $touched === [] && count($ops) === 1, json_encode(array_column($ops, 'p')));
try {
    $there['root']['big']['text'];
    check('reading a ghost asks for it', false);
} catch (RuntimeException $e) {
    check('reading a ghost asks for it', $touched === [(int) $bigNode['id']], $e->getMessage());
}

// a response a listener changes (kernel.response: a minifier, a header): the change comes back and is made
// in the response the shop has, which stays the same object
$page = new \Symfony\Component\HttpFoundation\Response('<p>  x  </p>', 200, ['Content-Type' => 'text/html']);
$event = new ArrayStruct(['response' => $page]);
$trees = ['event' => json_decode((string) json_encode((new Tree())->node($event, ['event']), JSON_PRESERVE_ZERO_FRACTION), true)];
$rebuild = new Rebuild($trusted);
$there = $rebuild->roots($trees);
$ops = Changes::diff($trees, $there, $rebuild->paths);
check('a response nobody changed is no operation', $ops === [], json_encode($ops));
$rebuild = new Rebuild($trusted);
$there = $rebuild->roots($trees);
$there['event']['response']->setContent('<p>x</p>');
$there['event']['response']->headers->set('X-Zx', 'min');
$ops = json_decode((string) json_encode(Changes::diff($trees, $there, $rebuild->paths), JSON_PRESERVE_ZERO_FRACTION), true);
$live = ['event' => $event];
Changes::apply($live, $ops, $trusted);
check('a changed response is one operation', count($ops) === 1, json_encode(array_column($ops, 'p')));
check('the change is made in the shop\'s response', $live['event']['response'] === $page && $page->getContent() === '<p>x</p>' && $page->headers->get('X-Zx') === 'min', (string) $page->getContent());

// links to the app script endpoint of a plugin's storefront route are written as the route
$routes = new \Symfony\Component\Routing\RouteCollection();
$routes->add('frontend.compare.page', new \Symfony\Component\Routing\Route('/compare'));
$routes->add('frontend.script_endpoint', new \Symfony\Component\Routing\Route('/storefront/script/{hook}', [], ['hook' => '.+']));
$router = new \Zx\Bus\Routing\ScriptRoutes(
    new class($routes) implements \Symfony\Component\Routing\RouterInterface {
        public function __construct(private \Symfony\Component\Routing\RouteCollection $routes) {}
        public function generate(string $name, array $parameters = [], int $referenceType = self::ABSOLUTE_PATH): string
        {
            return (new \Symfony\Component\Routing\Generator\UrlGenerator($this->routes, new \Symfony\Component\Routing\RequestContext()))->generate($name, $parameters, $referenceType);
        }
        public function setContext(\Symfony\Component\Routing\RequestContext $context): void {}
        public function getContext(): \Symfony\Component\Routing\RequestContext { return new \Symfony\Component\Routing\RequestContext(); }
        public function getRouteCollection(): \Symfony\Component\Routing\RouteCollection { return $this->routes; }
        public function match(string $pathinfo): array { return []; }
    },
    ['frontend.compare.page' => ['hook' => ['scope' => ['storefront']]], 'api.zx.thing' => ['hook' => ['scope' => ['api']]]]
);
check('a script endpoint link of a storefront route is the route', $router->generate('frontend.script_endpoint', ['hook' => 'compare-page', 'x' => 1]) === '/compare?x=1');
check('another script endpoint link stays as it is', $router->generate('frontend.script_endpoint', ['hook' => 'other']) === '/storefront/script/other');

// 2. the guard: where a hook may change
$cartGuard = new Guard(['*/lineItems/**', '*/errors/**', '*/extensions/**', '*/data/**'], true);
$eventGuard = new Guard(['event/**'], false);
$guardCases = [
    ['a payload',                           $cartGuard,  [['p' => ['toCalculate', 'lineItems', 'elements', 'a', 'payload', 'zx'], 's' => 1]], true],
    ['an id',                               $cartGuard,  [['p' => ['toCalculate', 'lineItems', 'elements', 'a', 'id'], 's' => 'x']], false],
    ['the context',                         $cartGuard,  [['p' => ['context', 'taxState'], 's' => 'net']], false],
    ['the cart name, outside the kind',     $cartGuard,  [['p' => ['toCalculate', 'name'], 's' => 'x']], false],
    ['an extension of the page',            $eventGuard, [['p' => ['event', 'page', 'extensions', 'zx'], 's' => null]], true],
    ['a price, not registered for money',   $eventGuard, [['p' => ['event', 'page', 'product', 'calculatedPrice', 'unitPrice'], 's' => 1.0]], false],
    ['a new value that carries a price',    $eventGuard, [['p' => ['event', 'page', 'extensions', 'zx'], 's' => ['o' => CalculatedPrice::class, 'p' => []]]], false],
    ['an extension that holds a price key', $eventGuard, [['p' => ['event', 'page', 'extensions', 'zx'], 's' => ['o' => ArrayStruct::class, 'p' => ['price' => 3]]]], false],
    ['a criteria association named prices', $eventGuard, [['p' => ['event', 'criteria', 'associations', 'prices'], 's' => ['o' => \Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria::class, 'p' => []]]], true],
];
foreach ($guardCases as [$name, $guard, $ops, $accepted]) {
    $problem = $guard->refuse($ops);
    check('guard: ' . $name . ($accepted ? ' is taken' : ' is refused'), ($problem === null) === $accepted, (string) $problem);
}

// 3. the cart invariants, on the dry run
$invariantCases = [
    'a 5 % discount'                    => [true,  static fn (Cart $c) => $c->add(discount('d', LineItem::DISCOUNT_LINE_ITEM, -5.0, new PercentagePriceDefinition(-5)))],
    'a credit of 10'                    => [true,  static fn (Cart $c) => $c->add(discount('c', LineItem::CREDIT_LINE_ITEM_TYPE, -10.0, new AbsolutePriceDefinition(-10)))],
    'a discount that adds money'        => [false, static fn (Cart $c) => $c->add(discount('d', LineItem::DISCOUNT_LINE_ITEM, 5.0, new AbsolutePriceDefinition(5)))],
    'a product line item'               => [false, static fn (Cart $c) => $c->add(discount('p', LineItem::PRODUCT_LINE_ITEM_TYPE, 1.0, null))],
    'removing a product'                => [false, static fn (Cart $c) => $c->remove('a')],
    'changing a product\'s price'       => [false, static fn (Cart $c) => $c->getLineItems()->get('a')->setPrice(price(1.0))],
    'more off than the goods are worth' => [false, static fn (Cart $c) => $c->add(discount('d', LineItem::DISCOUNT_LINE_ITEM, -150.0, new AbsolutePriceDefinition(-150)))],
    'more than the percentage allows'   => [false, static fn (Cart $c) => $c->add(discount('d', LineItem::DISCOUNT_LINE_ITEM, -20.0, new PercentagePriceDefinition(-5)))],
    'a tax rate the cart does not have' => [false, static fn (Cart $c) => $c->add(discount('d', LineItem::DISCOUNT_LINE_ITEM, -5.0, new PercentagePriceDefinition(-5), 7.0))],
    'the app\'s own surcharge'          => [true,  static fn (Cart $c) => $c->add(discount('fee', 'surcharge', 4.9, new AbsolutePriceDefinition(4.9)))],
    'a surcharge of another type'       => [false, static fn (Cart $c) => $c->add(discount('fee', 'other-fee', 4.9, new AbsolutePriceDefinition(4.9)))],
    'its own type marked as a good'     => [false, static function (Cart $c): void {
        $item = discount('fee', 'surcharge', 4.9, new AbsolutePriceDefinition(4.9));
        $item->setGood(true);
        $c->add($item);
    }],
    'its own type as product'           => [false, static fn (Cart $c) => $c->add(discount('p', LineItem::PRODUCT_LINE_ITEM_TYPE, 1.0, null)), ['product']],
    'a negative cart, item by item'     => [false, static function (Cart $c): void {
        $c->add(discount('d1', LineItem::DISCOUNT_LINE_ITEM, -60.0, new AbsolutePriceDefinition(-60)));
        $c->add(discount('d2', LineItem::CREDIT_LINE_ITEM_TYPE, -60.0, new AbsolutePriceDefinition(-60)));
    }],
];
foreach ($invariantCases as $name => $case) {
    [$accepted, $change] = $case;
    $before = cart();
    $after = unserialize(serialize($before)); // the dry run's two copies of one cart
    $change($after);
    $problem = (new CartInvariants())->check(['toCalculate' => $before], ['toCalculate' => $after], $case[2] ?? ['surcharge']);
    check('cart: ' . $name . ($accepted ? ' is taken' : ' is refused'), ($problem === null) === $accepted, (string) $problem);
}

// 4. what of a migration's ALTER TABLE the shop takes for an app: only what adds, on its own tables
$schema = new \Zx\Bus\Schema(
    (new \ReflectionClass(\Doctrine\DBAL\Connection::class))->newInstanceWithoutConstructor(),
    new class extends \Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry {
        public function __construct()
        {
        }

        public function has(string $name): bool
        {
            return \in_array($name, ['product', 'order', 'customer'], true);
        }
    }
);
$schemaCases = [
    'a column and a dotted index'          => [true,  'ALTER TABLE `product` ADD COLUMN `zx_note` VARCHAR(255) NULL DEFAULT NULL, ADD INDEX `idx.zx_note` (`zx_note`)', ['column', 'index']],
    'a JSON column with a comment, after'  => [true,  "ALTER TABLE product ADD zx_data JSON NULL COMMENT 'a; b -- c' AFTER `id`", ['column']],
    'a timestamp ON UPDATE'                => [true,  'ALTER TABLE `order` ADD COLUMN `zx_at` DATETIME(3) NULL ON UPDATE CURRENT_TIMESTAMP(3)', ['column']],
    'a foreign key to a table of the shop' => [true,  'ALTER TABLE `order` ADD CONSTRAINT `fk.zx.customer` FOREIGN KEY (`zx_customer_id`) REFERENCES `customer` (`id`) ON DELETE SET NULL', ['foreign']],
    'a column that drops another'          => [false, 'ALTER TABLE product ADD COLUMN zx INT, DROP COLUMN stock', []],
    'a second statement'                   => [false, 'ALTER TABLE product ADD COLUMN zx INT; DROP TABLE customer', []],
    'a changed column'                     => [false, 'ALTER TABLE product MODIFY COLUMN stock BIGINT', []],
    'a table that is not the shop\'s'      => [false, 'ALTER TABLE mysql_user ADD COLUMN zx INT', []],
    'a foreign key to a foreign table'     => [false, 'ALTER TABLE product ADD CONSTRAINT fk FOREIGN KEY (zx) REFERENCES zx_note (id)', []],
    'a hidden comment'                     => [false, 'ALTER TABLE product ADD COLUMN zx INT /* , DROP COLUMN stock */', []],
];
foreach ($schemaCases as $name => [$taken, $sql, $kinds]) {
    try {
        [, $specs] = $schema->read($sql);
        $ok = $taken && array_column($specs, 0) === $kinds;
        $note = implode(', ', array_map(static fn ($s) => $s[0] . ' ' . $s[1], $specs));
    } catch (\DomainException $e) {
        $ok = !$taken;
        $note = $e->getMessage();
    }
    check('schema: ' . $name . ($taken ? ' is taken' : ' is refused'), $ok, substr($note, 0, 70));
}

// 5. stand-ins: the plugin's own interfaces, Shopware's properties by the plugin's defaults, a lazy hook
$dir = sys_get_temp_dir() . '/zx-bus-test-' . getmypid();
$files = \Zx\Bus\Hooks\StandInWriter::interfaces([['name' => 'ZxTest\\Scope\\Described', 'extends' => [], 'methods' => ['describe' => ['params' => ['unit' => 'string'], 'returns' => 'string', 'static' => false]]]], $dir);
require $files['ZxTest\\Scope\\Described'];
require \Zx\Bus\Hooks\StandInWriter::service('ZxTest\\Scope\\NoteScope', \Shopware\Core\Framework\Routing\AbstractRouteScope::class, ['isAllowed', 'describe'], ['getId' => 'zx_note'], $dir,
    [['name' => 'ZxTest\\Scope\\Described', 'methods' => ['describe' => ['params' => ['unit' => 'string'], 'returns' => 'string']]]],
    ['allowedPaths' => ['zx-scope']], [\Shopware\Core\Framework\Routing\ApiContextRouteScopeDependant::class]);
$built = 0;
$scope = new \ZxTest\Scope\NoteScope(static function () use (&$built) {
    ++$built;
    throw new \LogicException('the hook is made only when the host is asked');
});
check('stand-in: is the plugin\'s own interface', $scope instanceof \ZxTest\Scope\Described);
check('stand-in: has the other interfaces of Shopware', $scope instanceof \Shopware\Core\Framework\Routing\ApiContextRouteScopeDependant);
check('stand-in: a literal is answered by the shop', $scope->getId() === 'zx_note' && $built === 0);
check('stand-in: a property by the plugin\'s default', $scope->getRoutePrefixes() === ['zx-scope'] && $scope->isAllowedPath('/zx-scope/x') && !$scope->isAllowedPath('/api/x'));
check('stand-in: the hook is made when the host is asked', $built === 0, 'not while the container compiles');
// 6. cart processors of one app that follow each other: one bus call (BusPass::bundle)
function bundled(array $processors, bool $decorated = false): array
{
    $c = new \Symfony\Component\DependencyInjection\ContainerBuilder();
    $c->register(\Shopware\Core\Checkout\Cart\Price\AmountCalculator::class, \Shopware\Core\Checkout\Cart\Price\AmountCalculator::class);
    if ($decorated) {
        $c->register('x.amount', \stdClass::class)->setDecoratedService(\Shopware\Core\Checkout\Cart\Price\AmountCalculator::class);
    }
    foreach ($processors as $i => [$id, $priority, $app]) {
        $d = $app === null ? $c->register($id, \stdClass::class)
            : $c->register($id, \Zx\Bus\Hooks\CartHook::class)->setArguments([['app' => $app, 'url' => 'http://' . $app, 'hook' => ['hook' => 'cart.process', 'service' => $id, 'failure' => 'closed', 'types' => [$id]]]]);
        $d->addTag('shopware.cart.processor', ['priority' => $priority]);
    }
    \Zx\Bus\DependencyInjection\BusPass::bundle($c);
    $out = [];
    foreach ((new class { use \Symfony\Component\DependencyInjection\Compiler\PriorityTaggedServiceTrait; public function sorted($c) { return $this->findAndSortTaggedServices('shopware.cart.processor', $c); } })->sorted($c) as $ref) {
        $d = $c->getDefinition((string) $ref);
        $out[] = $d->getClass() === \Zx\Bus\Hooks\CartBundleHook::class ? $d->getArgument(0)['hook']['service'] : (string) $ref;
    }

    return $out;
}
check('bundle: two processors of one app, side by side', bundled([['shop.a', 100, null], ['a1', 50, 'A'], ['a2', 40, 'A'], ['shop.b', 0, null]]) === ['shop.a', 'a1 + a2', 'shop.b']);
check('bundle: not across a processor of the shop', bundled([['a1', 50, 'A'], ['shop.a', 45, null], ['a2', 40, 'A']]) === ['a1', 'shop.a', 'a2']);
check('bundle: not across another app', bundled([['a1', 50, 'A'], ['b1', 45, 'B'], ['a2', 40, 'A']]) === ['a1', 'b1', 'a2']);
check('bundle: equal priorities keep their order', bundled([['a1', 0, 'A'], ['shop.a', 0, null], ['a2', 0, 'A'], ['a3', 0, 'A']]) === ['a1', 'shop.a', 'a2 + a3']);
check('bundle: none where the amount calculation is decorated', bundled([['a1', 50, 'A'], ['a2', 40, 'A']], true) === ['a1', 'a2']);

// 7. what the third round of plugins asked for
// a decorator that extends the class it decorates: its inherited methods reach its overrides, so they go to the host too
$methods = (new \ReflectionMethod(\Zx\Bus\DependencyInjection\BusPass::class, 'decoratedMethods'));
$methods->setAccessible(true);
$type = \Shopware\Core\Checkout\Cart\Delivery\DeliveryBuilder::class;
$own = $methods->invoke(null, ['methods' => ['buildByUsingShippingMethod']], $type);
$inherited = $methods->invoke(null, ['methods' => ['buildByUsingShippingMethod'], 'inherits' => true], $type);
check('decorator: only what it declares, where it does not extend', $own === ['buildByUsingShippingMethod']);
check('decorator: every public method, where it extends what it decorates', \in_array('build', $inherited, true) && \in_array('buildByUsingShippingMethod', $inherited, true));
// a request the bus makes to answer a host is plumbing: no app hears its kernel events
$plumbing = new \ReflectionMethod(\Zx\Bus\Hooks\EventHook::class, 'plumbing');
$plumbing->setAccessible(true);
$own = \Symfony\Component\HttpFoundation\Request::create('/api/_action/system-config');
$own->attributes->set(\Zx\Bus\Channel::OWN, true);
$kernel = new class implements \Symfony\Component\HttpKernel\HttpKernelInterface { public function handle(\Symfony\Component\HttpFoundation\Request $r, int $t = self::MAIN_REQUEST, bool $c = true): \Symfony\Component\HttpFoundation\Response { return new \Symfony\Component\HttpFoundation\Response(); } };
$event = static fn (\Symfony\Component\HttpFoundation\Request $r) => new \Symfony\Component\HttpKernel\Event\ResponseEvent($kernel, $r, \Symfony\Component\HttpKernel\HttpKernelInterface::SUB_REQUEST, new \Symfony\Component\HttpFoundation\Response());
check('event: a response of the bus\'s own request reaches no app', $plumbing->invoke(null, $event($own)) === true);
check('event: a response of the shop\'s request does', $plumbing->invoke(null, $event(\Symfony\Component\HttpFoundation\Request::create('/'))) === false);
check('event: an event without a request does', $plumbing->invoke(null, new \stdClass()) === false);

// 8. what twelve apps still missed: a plugin that invalidates its pages' cache tags, through the shop
$invalidator = \Shopware\Core\Framework\Adapter\Cache\CacheInvalidator::class;
check('policy: the cache invalidator runs for an app', \Zx\Bus\ServicePolicy::refused($invalidator, $invalidator) === null);
check('policy: only its invalidate()', \Zx\Bus\ServicePolicy::methods($invalidator) === ['invalidate']);
check('policy: with the privilege the Admin API asks to clear the cache', \Zx\Bus\ServicePolicy::privilege($invalidator) === 'system:clear:cache');
check('policy: the rest of the cache stays refused', \Zx\Bus\ServicePolicy::refused('cache.object', \Symfony\Component\Cache\Adapter\TagAwareAdapter::class) !== null);
check('policy: any method of an ordinary service', \Zx\Bus\ServicePolicy::methods(\Shopware\Core\Checkout\Cart\CartCalculator::class) === null);

// 9. the memo: a line item's random uniqueIdentifier does not make a call new
$stable = new \ReflectionMethod(\Zx\Bus\Bus::class, 'stable');
$one = '{"a":{"p":{"uniqueIdentifier":"01a25b9ab2927285b54ffad4b37546aa","label":"Fee"}}}';
$two = '{"a":{"p":{"uniqueIdentifier":"01a25b9ab34e70a9bfbd7781b1d526bb","label":"Fee"}}}';
check('memo: two passes that differ in uniqueIdentifier only are the same call', $stable->invoke(null, $one) === $stable->invoke(null, $two));
check('memo: a changed label is not', $stable->invoke(null, $one) !== $stable->invoke(null, str_replace('Fee', 'Fees', $one)));
check('memo: an id field of another name stays', $stable->invoke(null, '{"id":"01a25b9ab2927285b54ffad4b37546aa"}') !== $stable->invoke(null, '{"id":"01a25b9ab34e70a9bfbd7781b1d526bb"}'));

array_map('unlink', glob($dir . '/standin/*.php') ?: []);
@rmdir($dir . '/standin');
@rmdir($dir);

exit($failed === 0 ? 0 : 1);
