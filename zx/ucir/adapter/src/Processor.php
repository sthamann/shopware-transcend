<?php declare(strict_types=1);

namespace Zx\Portable;

use Shopware\Core\Checkout\Cart\{Cart, CartBehavior, CartProcessorInterface};
use Shopware\Core\Checkout\Cart\Error\{Error, GenericCartError};
use Shopware\Core\Checkout\Cart\LineItem\{CartDataCollection, LineItem};
use Shopware\Core\Checkout\Cart\Order\CartConvertedEvent;
use Shopware\Core\Checkout\Cart\Price\{QuantityPriceCalculator, PercentagePriceCalculator};
use Shopware\Core\Checkout\Cart\Price\Struct\{CartPrice, QuantityPriceDefinition, PercentagePriceDefinition};
use Shopware\Core\Checkout\Cart\Tax\PercentageTaxRuleBuilder;
use Shopware\Core\Checkout\Cart\Tax\Struct\TaxRuleCollection;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpFoundation\RequestStack;

final class Processor implements CartProcessorInterface, EventSubscriberInterface
{
    private const TYPE = 'zx-portable';

    public function __construct(private readonly Client $client, private readonly QuantityPriceCalculator $prices,
        private readonly PercentagePriceCalculator $percent, private readonly PercentageTaxRuleBuilder $tax,
        private readonly RequestStack $requests)
    {
    }

    public static function getSubscribedEvents(): array
    {
        return [CartConvertedEvent::class => 'convert'];
    }

    private function snapshot(Cart $cart, SalesChannelContext $context): array
    {
        if ($context->getCurrency()->getIsoCode() !== 'EUR' || $context->getItemRounding()->getDecimals() !== 2
            || $context->getTaxState() !== CartPrice::TAX_STATE_GROSS) {
            throw new \RuntimeException('Unsupported pricing profile');
        }
        $items = [];
        foreach ($cart->getLineItems()->filterGoods() as $row) {
            $price = $row->getPrice() ?? throw new \RuntimeException('Missing calculated price');
            $gross = $price->getTotalPrice();
            $net = $gross - $price->getCalculatedTaxes()->getAmount();
            $items[] = ['id' => $row->getId(), 'gross' => (int) round($gross * 100), 'net' => (int) round($net * 100),
                'qty' => $row->getQuantity(), 'topseller' => (bool) $row->getPayloadValue('markAsTopseller')];
        }
        return $items;
    }

    public function process(CartDataCollection $data, Cart $original, Cart $toCalculate, SalesChannelContext $context, CartBehavior $behavior): void
    {
        foreach ($toCalculate->getLineItems()->filterType(self::TYPE) as $old) {
            $toCalculate->getLineItems()->remove($old->getId());
        }
        try {
            $result = $this->client->decide($this->snapshot($toCalculate, $context));
            $pending = $this->pricedLines($toCalculate, $context, $result);
            foreach ($pending as $item) {
                $toCalculate->add($item);
            }
        } catch (\Throwable $e) {
            $toCalculate->getErrors()->add(new GenericCartError('zx-ucir', 'zx-ucir',
                [], Error::LEVEL_ERROR, true, false, false));
        }
    }

    private function pricedLines(Cart $toCalculate, SalesChannelContext $context, array $result): array
    {
        $goods = $toCalculate->getLineItems()->filterGoods();
        $pending = [];
        foreach ($result['proposals'] as $line) {
            $id = 'zx-ucir-' . substr(hash('sha256', $line['id']), 0, 24);
            if ($toCalculate->getLineItems()->has($id) && $toCalculate->getLineItems()->get($id)->getType() !== self::TYPE) {
                throw new \RuntimeException('Line identity collision');
            }
            $item = new LineItem($id, self::TYPE, null, 1);
            $item->setStackable(false);
            $item->setRemovable(false);
            $item->setGood(false);
            $item->setLabel($line['label']);
            $item->setPayloadValue('ucir', $line['id']);
            if ($line['op'] === 'discount') {
                $eligible = $goods->filter(static fn (LineItem $i): bool => in_array($i->getId(), $line['items'], true));
                $rate = -$line['bps'] / 100;
                $item->setPriceDefinition(new PercentagePriceDefinition($rate));
                $item->setPrice($this->percent->calculate($rate, $eligible->getPrices(), $context));
            } else {
                $rules = new TaxRuleCollection();
                if ($line['tax'] === 'goods') {
                    $rules = $this->tax->buildRules($goods->getPrices()->sum());
                }
                $rate = 0.0;
                foreach ($rules as $rule) {
                    $rate += $rule->getTaxRate() * $rule->getPercentage() / 100;
                }
                $def = new QuantityPriceDefinition(round($line['net'] * (100 + $rate) / 100, 0, PHP_ROUND_HALF_UP) / 100, $rules, 1);
                $item->setPriceDefinition($def);
                $item->setPrice($this->prices->calculate($def, $context));
            }
            $pending[] = $item;
        }
        return $pending;
    }

    private function fingerprint(LineItem $item): array
    {
        $price = $item->getPrice() ?? throw new \RuntimeException('Missing portable price');
        return [$item->getId(), $item->getPayloadValue('ucir'), $item->getQuantity(),
            (int) round($price->getTotalPrice() * 100), (int) round($price->getCalculatedTaxes()->getAmount() * 100)];
    }

    /** Recheck the final calculation and the submitted fields before the order write. */
    public function convert(CartConvertedEvent $event): void
    {
        $request = $this->requests->getCurrentRequest();
        $posted = $request?->getPayload()->all('ucir') ?? [];
        $checkout = ['today' => (new \DateTimeImmutable('today', new \DateTimeZone('UTC')))->format('Y-m-d'), 'fields' => (object) $posted];
        $cart = $event->getCart();
        try {
            $result = $this->client->decide($this->snapshot($cart, $event->getSalesChannelContext()), $checkout);
        } catch (\UnexpectedValueException $error) {
            throw new \Symfony\Component\HttpKernel\Exception\UnprocessableEntityHttpException(
                'Check your checkout fields and delivery date.', $error);
        }
        $expected = [];
        foreach ($this->pricedLines($cart, $event->getSalesChannelContext(), $result) as $line) {
            $expected[] = $this->fingerprint($line);
        }
        $actual = [];
        foreach ($cart->getLineItems()->filterType(self::TYPE) as $line) {
            $actual[] = $this->fingerprint($line);
        }
        sort($expected);
        sort($actual);
        if ($expected !== $actual) {
            throw new \RuntimeException('Order requires recalculation');
        }
        $order = $event->getConvertedCart();
        foreach ($result['order_fields'] as $key => $date) {
            $order['customFields']['zx_checkout_portable__' . $key] = $date . 'T00:00:00.000+00:00';
        }
        $event->setConvertedCart($order);
    }
}
