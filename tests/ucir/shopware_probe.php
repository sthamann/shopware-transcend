<?php declare(strict_types=1);
// Only the interfaces touched by the test processor. No Shopware kernel or tax calculation.
namespace Shopware\Core\System\SystemConfig {
    class SystemConfigService { function getFloat(...$args){return 0.0;} }
}
namespace Shopware\Core\System\SalesChannel {
    class SalesChannelContext { function getSalesChannelId(){return 'demo';} }
}
namespace Shopware\Core\Framework\DataAbstractionLayer { class EntityRepository {} }
namespace Shopware\Core\Checkout\Cart\Price\Struct {
    class PercentagePriceDefinition { function __construct(public float $percent){} }
}
namespace Shopware\Core\Checkout\Cart\Price {
    class PercentagePriceCalculator {
        function calculate($percent,$prices,$context){return $percent;}
    }
}
namespace Shopware\Core\Checkout\Cart\LineItem {
    class CartDataCollection {
        function __construct(private array $topsellers){}
        function get($key){return $this->topsellers;}
    }
    class LineItem {
        const DISCOUNT_LINE_ITEM='discount';
        public array $payload=[];
        public float $pct;
        function __construct(public string $id,...$args){}
        function getReferencedId(){return $this->id;}
        function setLabel($v){}
        function setGood($v){}
        function setStackable($v){}
        function setRemovable($v){}
        function setPayloadValue($k,$v){$this->payload[$k]=$v;}
        function setPriceDefinition($v){}
        function setPrice($v){$this->pct=$v;}
    }
}
namespace Shopware\Core\Checkout\Cart {
    interface CartDataCollectorInterface {}
    interface CartProcessorInterface {}
    class CartBehavior {}
    class Cart {
        public $discount=null;
        function __construct(public float $sum,public array $items){}
        function getLineItems(){return $this;}
        function filterGoods(){return $this;}
        function getPrices(){return $this;}
        function sum(){return $this;}
        function getTotalPrice(){return $this->sum;}
        function filter($fn){return new self($this->sum,array_filter($this->items,$fn));}
        function getReferenceIds(){return array_map(fn($i)=>$i->id,$this->items);}
        function count(){return count($this->items);}
        function remove($id){}
        function add($i){$this->discount=$i;}
    }
}
namespace {
    use Shopware\Core\Checkout\Cart\{Cart,CartBehavior,LineItem\CartDataCollection,LineItem\LineItem,Price\PercentagePriceCalculator};
    use Shopware\Core\System\SystemConfig\SystemConfigService;
    use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
    use Shopware\Core\System\SalesChannel\SalesChannelContext;
    require $argv[1].'/tests/fixtures/ZxCartRule/src/Cart/ThresholdDiscountProcessor.php';
    $processor=new Zx\CartRule\Cart\ThresholdDiscountProcessor(new SystemConfigService,new EntityRepository,new PercentagePriceCalculator);
    while (($line=fgets(STDIN))!==false) {
        $c=json_decode($line,true,flags:JSON_THROW_ON_ERROR);
        // One product, preloaded topseller list. Exercise process(), not collect().
        $cart=new Cart($c['goods_gross']/100,[new LineItem('p1')]);
        $processor->process(new CartDataCollection($c['eligible_count'] ? [] : ['p1']),clone $cart,$cart,new SalesChannelContext,new CartBehavior);
        $d=$cart->discount;
        echo json_encode($d ? ['bps'=>(int)round(-100*$d->pct),'items'=>$d->payload['eligible']] : null),"\n";
    }
}
