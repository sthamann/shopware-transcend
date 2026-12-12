<?php declare(strict_types=1);
// php tests/ucir/shopware_core.php VENDOR_AUTOLOAD GENERATED_PLUGIN_DIR
// Uses real Shopware 6.7 pricing, carts, tax and order conversion events. No DB or container.
use Shopware\Core\Checkout\Cart\{Cart, CartBehavior};
use Shopware\Core\Checkout\Cart\LineItem\{CartDataCollection, LineItem};
use Shopware\Core\Checkout\Cart\Order\{CartConvertedEvent,OrderConversionContext};
use Shopware\Core\Checkout\Cart\Price\{QuantityPriceCalculator,PercentagePriceCalculator,CashRounding,GrossPriceCalculator,NetPriceCalculator};
use Shopware\Core\Checkout\Cart\Price\Struct\{CartPrice,QuantityPriceDefinition};
use Shopware\Core\Checkout\Cart\Tax\{TaxCalculator,PercentageTaxRuleBuilder};
use Shopware\Core\Checkout\Cart\Tax\Struct\{TaxRule,TaxRuleCollection};
use Shopware\Core\Framework\DataAbstractionLayer\Pricing\CashRoundingConfig;
use Shopware\Core\System\Currency\CurrencyEntity;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\HttpFoundation\{Request,RequestStack};
use Zx\Portable\{Client,Processor};

require $argv[1];
require $argv[2].'/src/Client.php';
require $argv[2].'/src/Processor.php';
function expect(bool $ok, string $msg): void {
    if (!$ok) throw new RuntimeException($msg);
}
$ctx = new class extends SalesChannelContext {
    public function __construct() {
        $this->currency = new CurrencyEntity();
        $this->currency->setIsoCode('EUR');
        $this->itemRounding = new CashRoundingConfig(2, 0.01, true);
    }
    public function getTaxState(): string {return CartPrice::TAX_STATE_GROSS;}
};
$t = new TaxCalculator();
$r = new CashRounding();
$prices = new QuantityPriceCalculator(new GrossPriceCalculator($t,$r),new NetPriceCalculator($t,$r));
$builder = new PercentageTaxRuleBuilder();
$stack = new RequestStack();
$client = new Client();
$p = new Processor($client,$prices,new PercentagePriceCalculator($r,$prices,$builder),$builder,$stack);
$cases = [[30,false,[],true],[55,false,[4.95],false],[59.50,false,[],false],
          [100,false,[-5.0],false],[100,true,[],false]];
foreach ($cases as [$amount,$top,$expected,$blocked]) {
    $cart = new Cart('test');
    $product = new LineItem('p1', LineItem::PRODUCT_LINE_ITEM_TYPE,'ref');
    $def = new QuantityPriceDefinition($amount,new TaxRuleCollection([new TaxRule(19)]),1);
    $product->setPrice($prices->calculate($def,$ctx));
    $product->setPayloadValue('markAsTopseller',$top);
    $cart->add($product);
    for ($pass=0;$pass<2;$pass++) {
        $p->process(new CartDataCollection(),clone $cart,$cart,$ctx,new CartBehavior());
        expect(($cart->getErrors()->count()>0)===$blocked,"wrong error status for $amount");
        $values=[];
        foreach ($cart->getLineItems()->filterType('zx-portable') as $line) $values[]=$line->getPrice()->getTotalPrice();
        expect($values===$expected,"amount $amount: ".json_encode($values));
    }
}
$date = new DateTimeImmutable('today');
foreach (['+5 days'=>true,'-1 day'=>false] as $delta=>$valid) {
    $value=$date->modify($delta)->format('Y-m-d');
    $stack->push(Request::create('/checkout/order','POST',['ucir'=>['acme_delivery_date'=>$value]]));
    $event = new CartConvertedEvent($cart,['customFields'=>['other'=>123]],$ctx,new OrderConversionContext());
    $error=null;
    try {$p->convert($event);} catch (RuntimeException $e) {$error=$e;}
    expect(($error===null)===$valid,'checkout decision');
    $fields=$event->getConvertedCart()['customFields'];
    expect($fields['other']===123 && ($valid ? $fields['zx_checkout_portable__acme_delivery_date']===$value.'T00:00:00.000+00:00' : count($fields)===1),'order fields');
    $stack->pop();
}
putenv('ZX_UCIR_PLAN=invalid');
$p->process(new CartDataCollection(),clone $cart,$cart,$ctx,new CartBehavior());
expect($cart->getErrors()->count()>0,'wrong plan must block checkout');
echo "5 cart profiles x 2 passes, 2 order conversions, plan pin OK\n";
