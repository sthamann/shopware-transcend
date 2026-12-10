<?php declare(strict_types=1);

/**
 * The Shopware side of every port: four services that a bridge plugin registers (its own classes in
 * src/Bridge extend these, so that the plugin's services.xml names them). Each builds the request
 * (Zx\Port\Shop), asks every platform's runtime of the bundle (Zx\Port\Platform) and applies the
 * answer. Nothing here knows WordPress or Magento.
 *
 *   Totals       a cart processor: each line a port adds is a line item of type zx-port
 *   Check        a cart validator: messages are cart errors (an error blocks the order); a payment or
 *                shipping method a port no longer offers is blocked, and the shop switches to another
 *   Quantity     sales_channel.product.loaded: a product's minimum, maximum and steps of purchase
 *   OrderPlaced  checkout.order.placed: what each port set and noted on the order, in its own custom field
 */

namespace Zx\Port\Bridge;

if (\class_exists(Totals::class, false)) {
    return;
}

require_once __DIR__ . '/Port.php';
require_once __DIR__ . '/Shop.php';
require_once __DIR__ . '/Fields.php';

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\CartBehavior;
use Shopware\Core\Checkout\Cart\CartProcessorInterface;
use Shopware\Core\Checkout\Cart\CartValidatorInterface;
use Shopware\Core\Checkout\Cart\Error\Error;
use Shopware\Core\Checkout\Cart\Error\ErrorCollection;
use Shopware\Core\Checkout\Cart\Error\GenericCartError;
use Shopware\Core\Checkout\Cart\Event\CheckoutOrderPlacedEvent;
use Shopware\Core\Checkout\Cart\LineItem\CartDataCollection;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\QuantityPriceCalculator;
use Shopware\Core\Checkout\Cart\Price\Struct\CartPrice;
use Shopware\Core\Checkout\Cart\Price\Struct\QuantityPriceDefinition;
use Shopware\Core\Checkout\Cart\Tax\PercentageTaxRuleBuilder;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRule;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRuleCollection;
use Shopware\Core\Checkout\Payment\Cart\Error\PaymentMethodBlockedError;
use Shopware\Core\Checkout\Shipping\Cart\Error\ShippingMethodBlockedError;
use Shopware\Core\Content\Product\SalesChannel\SalesChannelProductEntity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\System\SalesChannel\Entity\SalesChannelEntityLoadedEvent;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Zx\Port\Port;
use Zx\Port\Shop;

/** What every bridge service shares: the plugin's ports and the shop's configuration of them. */
abstract class Base
{
    /** @var array<string, EntityRepository> */
    protected array $repos = [];

    /** the plugin's port/ folder: next to its src/, whose Bridge classes extend these */
    protected string $dir;

    protected string $plugin;

    /** @param array<string, EntityRepository|null> $repos payment, shipping, country, product */
    public function __construct(protected readonly SystemConfigService $config, array $repos = [])
    {
        $this->repos = array_filter($repos);
        $this->dir = \dirname((string) (new \ReflectionClass(static::class))->getFileName(), 3) . '/port';
        $this->plugin = (string) (json_decode((string) file_get_contents($this->dir . '/ports.json'), true)['plugin'] ?? '');
    }

    /** @return list<\Zx\Port\Platform> */
    protected function platforms(?string $salesChannelId): array
    {
        $config = $this->config;
        $plugin = $this->plugin;

        return Port::platforms($this->dir, static fn (string $key) => $config->get($plugin . '.config.' . $key, $salesChannelId));
    }

    /** Messages of the ports as cart errors: an error blocks the order. */
    protected static function errors(ErrorCollection $errors, array $messages): void
    {
        foreach ($messages as $m) {
            $text = trim(strip_tags((string) ($m['text'] ?? ''), '<b><strong><em><i><br>'));
            $type = (string) ($m['type'] ?? 'error');
            if ($text === '' || $type === 'success') {
                continue;
            }
            $error = $type === 'error';
            $errors->add(new GenericCartError('zx-port-' . substr(sha1($text), 0, 12), 'zx-port', ['message' => $text],
                $error ? Error::LEVEL_ERROR : ($type === 'warning' ? Error::LEVEL_WARNING : Error::LEVEL_NOTICE), $error, false, false));
        }
    }
}

class Totals extends Base implements CartProcessorInterface
{
    public function __construct(SystemConfigService $config, private readonly QuantityPriceCalculator $calculator,
        private readonly PercentageTaxRuleBuilder $taxRules, array $repos = [])
    {
        parent::__construct($config, $repos);
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        // the ports' lines of the last calculation are decided anew
        foreach ($original->getLineItems()->filterType(Shop::LINE) as $old) {
            $original->getLineItems()->remove($old->getId());
        }
        if ($toCalculate->getLineItems()->filterGoods()->count() === 0) {
            return;
        }
        $request = Shop::cart($toCalculate, $context, $this->repos);
        $decimals = $context->getItemRounding()->getDecimals();
        $goods = $toCalculate->getLineItems()->filterGoods()->getPrices()->sum();
        foreach ($this->platforms($context->getSalesChannelId()) as $platform) {
            $result = Port::guarded($platform::class . '::cart', static fn () => $platform->cart($request), ['lines' => [], 'messages' => []]);
            foreach ((array) ($result['lines'] ?? []) as $line) {
                if (\is_array($line['gift'] ?? null)) {
                    $this->gift($toCalculate, $context, $line);
                    continue;
                }
                $amount = round((float) ($line['amount'] ?? 0), $decimals);
                if (abs($amount) < 0.00001) {
                    continue;
                }
                $tax = $line['tax'] ?? 'none';
                $rules = new TaxRuleCollection();
                if ($tax === 'goods' && $goods->getTotalPrice() > 0) {
                    $rules = $this->taxRules->buildRules($goods);
                } elseif (\is_array($tax) && isset($tax['rate']) && (float) $tax['rate'] > 0) {
                    $rules->add(new TaxRule((float) $tax['rate']));
                }
                if ($rules->count() > 0 && $context->getTaxState() === CartPrice::TAX_STATE_GROSS) {
                    // a port's amount is net, as its platform keeps it: the shop's prices are gross here
                    $rate = 0.0;
                    foreach ($rules as $rule) {
                        $rate += $rule->getTaxRate() * $rule->getPercentage() / 100;
                    }
                    $amount = round($amount * (1 + $rate / 100), $decimals);
                }
                $port = (string) ($line['port'] ?? 'port');
                $code = (string) ($line['code'] ?? 'total');
                $item = new LineItem(Shop::LINE . '-' . substr(sha1($port . '|' . $code), 0, 16), Shop::LINE, null, 1);
                $item->setLabel((string) ($line['label'] ?? $code));
                $item->setGood(false);
                $item->setStackable(false);
                $item->setRemovable(false);
                $item->setPayloadValue('port', $port);
                $item->setPayloadValue('code', $code);
                $definition = new QuantityPriceDefinition($amount, $rules, 1);
                $item->setPriceDefinition($definition);
                $item->setPrice($this->calculator->calculate($definition, $context));
                $toCalculate->add($item);
            }
            self::errors($toCalculate->getErrors(), (array) ($result['messages'] ?? []));
        }
    }

    /**
     * A product a port adds to the cart for nothing (a gift of a sales rule): the shop's product of that
     * number, a line of the port with its quantity at the price 0 (type zx-port, productId and productNumber in
     * its payload). It is not a good: the bus refuses goods of an app's own type, which would carry money past
     * the shop's product prices. So the shop's stock and its deliveries do not count it; the order lists it.
     */
    private function gift(Cart $cart, SalesChannelContext $context, array $line): void
    {
        $sku = trim((string) ($line['gift']['sku'] ?? ''));
        $qty = max(1, (int) round((float) ($line['gift']['qty'] ?? 1)));
        $repo = $this->repos['product'] ?? null;
        if ($sku === '' || !$repo instanceof EntityRepository) {
            return;
        }
        $criteria = (new \Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria())->setLimit(1)
            ->addFilter(new \Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter('productNumber', $sku));
        $product = $repo->search($criteria, $context->getContext())->first();
        if ($product === null) {
            Port::note('gift', sprintf('%s adds the product %s, which the shop does not have: left out', (string) ($line['port'] ?? ''), $sku));

            return;
        }
        $port = (string) ($line['port'] ?? 'port');
        $item = new LineItem(Shop::LINE . '-' . substr(sha1($port . '|gift|' . $sku), 0, 16), Shop::LINE, null, $qty);
        $item->setLabel((string) ($product->getTranslation('name') ?? $product->getName() ?? $sku));
        $item->setGood(false);
        $item->setStackable(false);
        $item->setRemovable(false);
        $item->setPayloadValue('port', $port);
        $item->setPayloadValue('code', (string) ($line['code'] ?? 'gift'));
        $item->setPayloadValue('gift', true);
        $item->setPayloadValue('productId', $product->getId());
        $item->setPayloadValue('productNumber', $sku);
        $definition = new QuantityPriceDefinition(0.0, new TaxRuleCollection(), $qty);
        $item->setPriceDefinition($definition);
        $item->setPrice($this->calculator->calculate($definition, $context));
        $cart->add($item);
    }
}

class Check extends Base implements CartValidatorInterface
{
    public function validate(Cart $cart, ErrorCollection $errors, SalesChannelContext $context): void
    {
        if ($cart->getLineItems()->filterGoods()->count() === 0) {
            return;
        }
        $request = Shop::cart($cart, $context, $this->repos);
        $payment = (string) ($request['payment']['id'] ?? '');
        $shipping = (string) ($request['shippingMethod']['id'] ?? '');
        foreach ($this->platforms($context->getSalesChannelId()) as $platform) {
            $result = Port::guarded($platform::class . '::check', static fn () => $platform->check($request), ['messages' => [], 'payments' => null, 'shipping' => null]);
            self::errors($errors, (array) ($result['messages'] ?? []));
            if (\is_array($result['payments'] ?? null) && $payment !== '' && !\in_array($payment, $result['payments'], true)) {
                $errors->add(new PaymentMethodBlockedError((string) ($request['payment']['title'] ?? $payment), 'not offered by ' . $this->plugin, $payment));
            }
            if (\is_array($result['shipping'] ?? null) && $shipping !== '' && !\in_array($shipping, $result['shipping'], true)) {
                $errors->add(new ShippingMethodBlockedError((string) ($request['shippingMethod']['title'] ?? $shipping), $shipping, 'not offered by ' . $this->plugin));
            }
        }
    }
}

class Quantity extends Base implements EventSubscriberInterface
{
    public static function getSubscribedEvents(): array
    {
        return ['sales_channel.product.loaded' => 'onProductsLoaded'];
    }

    public function onProductsLoaded(SalesChannelEntityLoadedEvent $event): void
    {
        $context = $event->getSalesChannelContext();
        $platforms = $this->platforms($context->getSalesChannelId());
        $request = null;
        foreach ($event->getEntities() as $entity) {
            if (!$entity instanceof SalesChannelProductEntity) {
                continue;
            }
            $request ??= Shop::context($context, []);
            $product = Shop::product($entity);
            foreach ($platforms as $platform) {
                $limits = Port::guarded($platform::class . '::product', static fn () => $platform->product($request, $product), null);
                if (!\is_array($limits)) {
                    continue;
                }
                if (isset($limits['minPurchase'])) {
                    $entity->setMinPurchase(max(1, (int) $limits['minPurchase']));
                }
                if (isset($limits['purchaseSteps'])) {
                    $entity->setPurchaseSteps(max(1, (int) $limits['purchaseSteps']));
                }
                if (isset($limits['maxPurchase']) && (int) $limits['maxPurchase'] > 0) {
                    $max = (int) $limits['maxPurchase'];
                    $entity->setMaxPurchase($max);
                    try {
                        // the shop's own subscriber may have computed it from the stock already: the lower of both
                        $entity->setCalculatedMaxPurchase(min($max, $entity->getCalculatedMaxPurchase()));
                    } catch (\Error) {
                        // not yet: the shop computes it from the maximum set here
                    }
                }
                $product = ['minPurchase' => $entity->getMinPurchase(), 'maxPurchase' => $entity->getMaxPurchase(), 'purchaseSteps' => $entity->getPurchaseSteps()] + $product;
            }
        }
    }
}

class OrderPlaced extends Base implements EventSubscriberInterface
{
    public function __construct(SystemConfigService $config, private readonly EntityRepository $orderRepository, array $repos = [])
    {
        parent::__construct($config, $repos);
    }

    public static function getSubscribedEvents(): array
    {
        return [CheckoutOrderPlacedEvent::class => 'onOrderPlaced'];
    }

    public function onOrderPlaced(CheckoutOrderPlacedEvent $event): void
    {
        $placed = $event->getOrder();
        $request = Shop::order($placed, $this->repos, $event->getContext());
        $fields = [];
        foreach ($this->platforms($placed->getSalesChannelId()) as $platform) {
            $result = Port::guarded($platform::class . '::order', static fn () => $platform->order($request), ['ports' => [], 'messages' => []]);
            foreach ((array) ($result['ports'] ?? []) as $port => $done) {
                $data = (array) ($done['data'] ?? []);
                $comments = array_values((array) ($done['comments'] ?? []));
                if ($data !== [] || $comments !== []) {
                    $fields[Port::field((string) $port)] = ['data' => $data, 'comments' => $comments];
                }
            }
        }
        if ($fields !== []) {
            // the shop merges top-level custom fields: each port's field is its own
            $this->orderRepository->update([['id' => $placed->getId(), 'customFields' => $fields]], $event->getContext());
        }
    }
}
