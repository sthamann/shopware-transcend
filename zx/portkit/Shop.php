<?php declare(strict_types=1);

namespace Zx\Port;

if (\class_exists(Shop::class, false)) {
    return;
}

use Shopware\Core\Checkout\Cart\Cart;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Checkout\Cart\Price\Struct\CalculatedPrice;
use Shopware\Core\Checkout\Cart\Price\Struct\CartPrice;
use Shopware\Core\Checkout\Order\OrderEntity;
use Shopware\Core\Content\Product\ProductEntity;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\System\SalesChannel\SalesChannelContext;

/**
 * The shop's objects as the port request (see Port.php): the cart and its context, the placed order, a
 * product the shop loaded. The only file of the ports that knows Shopware's cart and order; every
 * platform's runtime reads the request, never the shop.
 */
final class Shop
{
    /** The line item type of every port's own lines (fees, surcharges, totals a collector added). */
    public const LINE = 'zx-port';

    /** @var array<string, array{at: int, payment: list<array>, shipping: list<array>}> a sales channel's methods, five minutes */
    private static array $methods = [];

    /** @var array<string, array{at: int, fields: array<string, mixed>, d: array<string, mixed>}> a product's fields, five minutes */
    private static array $products = [];

    /** @var array<string, string>|null country id => ISO, per worker */
    private static ?array $countries = null;

    /**
     * @param array{payment?: EntityRepository, shipping?: EntityRepository, country?: EntityRepository, product?: EntityRepository} $repos
     */
    public static function cart(Cart $cart, SalesChannelContext $context, array $repos = []): array
    {
        $gross = $context->getTaxState() === CartPrice::TAX_STATE_GROSS;
        if (isset($repos['product'])) {
            // the shop keeps a line item's custom fields only for its rules: it drops them when it stores the cart,
            // so from the second calculation on they are read from the product (cached five minutes)
            self::productFields(array_values(array_filter(array_map(
                static fn (LineItem $li) => $li->getType() === LineItem::PRODUCT_LINE_ITEM_TYPE ? $li->getReferencedId() : null,
                $cart->getLineItems()->getElements()))), $context->getContext(), $repos['product']);
        }
        $items = [];
        $lines = [];
        $subtotal = $subtotalIncl = $discount = $tax = 0.0;
        $taxes = [];
        foreach ($cart->getLineItems() as $li) {
            $price = $li->getPrice();
            if ($price === null) {
                continue;
            }
            [$net, $incl, $itemTax] = self::split($price, $gross);
            if (!$li->isGood() || $li->getType() === self::LINE) {
                // a port's own line (a gift of a port too: a line of 0 with the product's number, not an item the cart had)
                $lines[] = ['id' => $li->getId(), 'type' => $li->getType(), 'label' => (string) $li->getLabel(), 'code' => $li->getPayloadValue('code') ?? $li->getReferencedId(),
                    'port' => $li->getPayloadValue('port'), 'net' => $net, 'gross' => $incl, 'tax' => $itemTax, 'qty' => $li->getQuantity(),
                    'gift' => $li->getPayloadValue('gift') ? ['sku' => $li->getPayloadValue('productNumber')] : null];
                if ($li->getType() !== self::LINE) {
                    $discount += $net;
                    $tax += $itemTax;
                }
                continue;
            }
            $items[] = self::item($li, $net, $incl, $itemTax);
            foreach ($price->getCalculatedTaxes() as $t) {
                $taxes[(string) $t->getTaxRate()] = ($taxes[(string) $t->getTaxRate()] ?? 0.0) + $t->getTax();
            }
            $subtotal += $net;
            $subtotalIncl += $incl;
            $tax += $itemTax;
        }
        $ship = $cart->getDeliveries()->first()?->getShippingCosts();
        [$shipping, $shippingIncl, $shipTax] = $ship !== null ? self::split($ship, $gross) : [0.0, 0.0, 0.0];
        $request = self::context($context, $repos);
        $request['cartId'] = $cart->getToken();
        $request['items'] = $items;
        $request['lines'] = $lines;
        $request['totals'] = [
            'subtotal' => round($subtotal, 4), 'subtotalInclTax' => round($subtotalIncl, 4), 'discount' => round($discount, 4),
            'shipping' => round($shipping, 4), 'shippingInclTax' => round($shippingIncl, 4), 'shippingTax' => round($shipTax, 4),
            'tax' => round($tax + $shipTax, 4), 'taxes' => $taxes,
            'grand' => round($subtotalIncl + $discount + $shippingIncl, 4),
            'taxRate' => $subtotal > 0 ? round(($subtotalIncl - $subtotal) / $subtotal * 100, 4) : 0.0,
        ];
        $request['coupons'] = array_values(array_filter(array_map(static fn (LineItem $p) => $p->getPayloadValue('code') ?? $p->getReferencedId(),
            $cart->getLineItems()->filterType(LineItem::PROMOTION_LINE_ITEM_TYPE)->getElements())));
        $request['checkout'] = ['comment' => (string) ($cart->getCustomerComment() ?? ''), 'fields' => []];

        return $request;
    }

    /** The placed order: its context, its goods as items, every line of it as order.lines. */
    public static function order(OrderEntity $order, array $repos = [], ?Context $context = null): array
    {
        if (isset($repos['product']) && $context !== null) {
            self::productFields(array_values(array_filter(array_map(static fn ($li) => $li->getProductId(), ($order->getLineItems() ?? [])->getElements()))), $context, $repos['product']);
        }
        $gross = $order->getTaxStatus() !== CartPrice::TAX_STATE_NET && $order->getTaxStatus() !== CartPrice::TAX_STATE_FREE;
        $customer = $order->getOrderCustomer();
        $items = [];
        $all = [];
        foreach ($order->getLineItems() ?? [] as $li) {
            $price = $li->getPrice();
            [$net, $incl, $tax] = $price !== null ? self::split($price, $gross) : [0.0, 0.0, 0.0];
            $qty = max(1, $li->getQuantity());
            $payload = (array) ($li->getPayload() ?? []);
            $line = ['id' => $li->getId(), 'type' => $li->getType(), 'productId' => $li->getProductId(), 'sku' => (string) ($payload['productNumber'] ?? $payload['code'] ?? $li->getIdentifier()),
                'name' => (string) $li->getLabel(), 'qty' => $qty, 'price' => round($net / $qty, 4), 'priceInclTax' => round($incl / $qty, 4),
                'rowTotal' => $net, 'rowTotalInclTax' => $incl, 'taxAmount' => $tax, 'good' => (bool) $li->getGood(),
                'port' => $payload['port'] ?? null, 'code' => $payload['code'] ?? null, 'gift' => !empty($payload['gift'])];
            $all[] = $line;
            if ($li->getGood() && $li->getType() === LineItem::PRODUCT_LINE_ITEM_TYPE) {
                $p = self::$products[(string) $li->getProductId()] ?? null;
                $items[] = $line + ['parentId' => $payload['parentId'] ?? null, 'taxPercent' => $price?->getTaxRules()->first()?->getTaxRate() ?? 0.0,
                    'weight' => $p['d']['weight'] ?? null, 'virtual' => false, 'listPrice' => null, 'categories' => $payload['categoryIds'] ?? [],
                    'tags' => $payload['tagIds'] ?? [], 'attributes' => self::scalars((array) ($payload['customFields'] ?? []) + (array) ($p['fields'] ?? []))];
            }
        }
        $payment = $order->getTransactions()?->last()?->getPaymentMethod();
        $delivery = $order->getDeliveries()?->first();
        $shippingMethod = $delivery?->getShippingMethod();
        $billing = $order->getBillingAddress() ?? $order->getAddresses()?->get((string) $order->getBillingAddressId());
        $locale = str_replace('-', '_', (string) ($order->getLanguage()?->getLocale()?->getCode() ?? 'en-GB'));
        $guest = $customer?->getCustomer() === null || $customer->getCustomer()->getGuest();
        $request = [
            'store' => ['id' => $order->getSalesChannelId(), 'name' => '', 'currency' => $order->getCurrency()?->getIsoCode() ?? 'EUR',
                'symbol' => $order->getCurrency()?->getSymbol() ?? '', 'decimals' => $order->getItemRounding()?->getDecimals() ?? 2, 'locale' => $locale,
                'country' => $billing?->getCountry()?->getIso(), 'url' => ''],
            'customer' => ['id' => $customer?->getCustomerId(), 'email' => $customer?->getEmail(), 'firstname' => $customer?->getFirstName(),
                'lastname' => $customer?->getLastName(), 'loggedIn' => !$guest, 'groupId' => $customer?->getCustomer()?->getGroupId(),
                'groupName' => '', 'defaultGroup' => false, 'orderCount' => $customer?->getCustomer()?->getOrderCount() ?? 0,
                'attributes' => (array) ($customer?->getCustomer()?->getCustomFields() ?? [])],
            'taxState' => (string) ($order->getTaxStatus() ?? CartPrice::TAX_STATE_GROSS),
            'payment' => $payment !== null ? ['id' => $payment->getId(), 'technicalName' => (string) $payment->getTechnicalName(), 'title' => (string) ($payment->getTranslation('name') ?? $payment->getName())] : [],
            'shippingMethod' => $shippingMethod !== null ? ['id' => $shippingMethod->getId(), 'technicalName' => (string) $shippingMethod->getTechnicalName(),
                'title' => (string) ($shippingMethod->getTranslation('name') ?? $shippingMethod->getName()), 'price' => $order->getShippingTotal()] : [],
            'paymentMethods' => [], 'shippingMethods' => [], 'countries' => [],
            'shipping' => self::address($delivery?->getShippingOrderAddress()),
            'billing' => self::address($billing),
            'cartId' => null,
            'items' => $items,
            'lines' => array_values(array_filter($all, static fn ($l) => !$l['good'])),
            'totals' => ['subtotal' => $order->getPositionPrice(), 'grand' => $order->getAmountTotal(), 'shipping' => $order->getShippingTotal(),
                'tax' => $order->getAmountTotal() - $order->getAmountNet(), 'discount' => 0.0],
            'coupons' => [],
            'checkout' => ['comment' => (string) ($order->getCustomerComment() ?? ''), 'fields' => Fields::of((array) ($order->getCustomFields() ?? []))],
            'order' => ['id' => $order->getId(), 'number' => $order->getOrderNumber(), 'createdAt' => $order->getCreatedAt()?->format('Y-m-d H:i:s'),
                'state' => $order->getStateMachineState()?->getTechnicalName() ?? 'open', 'comment' => $order->getCustomerComment(),
                'deepLinkCode' => $order->getDeepLinkCode(), 'customFields' => (array) ($order->getCustomFields() ?? []),
                'amountNet' => $order->getAmountNet(), 'amountTotal' => $order->getAmountTotal(), 'positionPrice' => $order->getPositionPrice(),
                'shippingTotal' => $order->getShippingTotal(), 'lines' => $all],
        ];

        return $request;
    }

    /** A product the shop loaded (a product page, a listing): the request of product.loaded is its context and this. */
    public static function product(ProductEntity $p): array
    {
        $price = self::safe(static fn () => $p->getCalculatedPrice());
        $gross = self::safe(static fn () => $p->getPrice()?->first()?->getGross());
        $states = (array) self::safe(static fn () => $p->getStates());

        return ['id' => $p->getId(), 'productId' => $p->getId(), 'parentId' => $p->getParentId(), 'sku' => (string) $p->getProductNumber(),
            'name' => (string) ($p->getTranslation('name') ?? $p->getName()), 'qty' => 1, 'price' => $price?->getUnitPrice() ?? $gross,
            'listPrice' => $price?->getListPrice()?->getPrice(), 'weight' => $p->getWeight(), 'stock' => self::safe(static fn () => $p->getAvailableStock() ?? $p->getStock()),
            'virtual' => $states !== [] && !\in_array('is-physical', $states, true),
            'categories' => array_values((array) self::safe(static fn () => $p->getCategoryTree() ?? $p->getCategoryIds() ?? [])),
            'tags' => array_values((array) self::safe(static fn () => $p->getTagIds() ?? [])),
            'attributes' => self::scalars((array) ($p->getTranslation('customFields') ?? $p->getCustomFields() ?? [])) + ['height' => $p->getHeight(), 'width' => $p->getWidth(), 'length' => $p->getLength()],
            'minPurchase' => $p->getMinPurchase(), 'maxPurchase' => $p->getMaxPurchase(), 'purchaseSteps' => $p->getPurchaseSteps()];
    }

    /** The context of a request: store, customer, methods, addresses. */
    public static function context(SalesChannelContext $context, array $repos = []): array
    {
        $customer = $context->getCustomer();
        $payment = $context->getPaymentMethod();
        $shippingMethod = $context->getShippingMethod();
        $location = $context->getShippingLocation();
        $group = $context->getCurrentCustomerGroup();
        $request = [
            'store' => ['id' => $context->getSalesChannelId(), 'name' => (string) ($context->getSalesChannel()->getTranslation('name') ?? $context->getSalesChannel()->getName()),
                'currency' => $context->getCurrency()->getIsoCode(), 'symbol' => $context->getCurrency()->getSymbol(),
                'decimals' => $context->getItemRounding()->getDecimals(), 'locale' => str_replace('-', '_', $context->getLanguageInfo()->localeCode),
                'country' => $location->getCountry()->getIso(), 'url' => (string) ($context->getSalesChannel()->getDomains()?->first()?->getUrl() ?? ''),
                'customerGroupId' => $context->getSalesChannel()->getCustomerGroupId()],
            'customer' => ['id' => $customer?->getId(), 'email' => $customer?->getEmail(), 'firstname' => $customer?->getFirstName(), 'lastname' => $customer?->getLastName(),
                'loggedIn' => $customer !== null && !$customer->getGuest(), 'groupId' => $group->getId(), 'groupName' => (string) ($group->getTranslation('name') ?? ''),
                'defaultGroup' => $group->getId() === $context->getSalesChannel()->getCustomerGroupId(), 'orderCount' => $customer?->getOrderCount() ?? 0,
                'attributes' => (array) ($customer?->getCustomFields() ?? [])],
            'taxState' => $context->getTaxState(),
            'payment' => ['id' => $payment->getId(), 'technicalName' => (string) $payment->getTechnicalName(), 'title' => (string) ($payment->getTranslation('name') ?? $payment->getName())],
            'shippingMethod' => ['id' => $shippingMethod->getId(), 'technicalName' => (string) $shippingMethod->getTechnicalName(),
                'title' => (string) ($shippingMethod->getTranslation('name') ?? $shippingMethod->getName()), 'price' => null],
            'shipping' => $customer?->getActiveShippingAddress() !== null ? self::address($customer->getActiveShippingAddress())
                : ['country' => $location->getCountry()->getIso(), 'regionCode' => $location->getState()?->getShortCode(), 'postcode' => $location->getAddress()?->getZipcode(), 'street' => []],
            'billing' => $customer?->getActiveBillingAddress() !== null ? self::address($customer->getActiveBillingAddress()) : null,
        ];
        if (isset($repos['country'])) {
            if (self::$countries === null) {
                self::$countries = [];
                foreach ($repos['country']->search(new Criteria(), $context->getContext())->getEntities() as $c) {
                    self::$countries[$c->getId()] = (string) $c->getIso();
                }
            }
            $request['countries'] = self::$countries;
        }
        if (isset($repos['payment'], $repos['shipping'])) {
            $m = self::methods($context, $repos['payment'], $repos['shipping']);
            $request['paymentMethods'] = $m['payment'];
            $request['shippingMethods'] = $m['shipping'];
            foreach ($m['shipping'] as $s) {
                if ($s['id'] === $shippingMethod->getId()) {
                    $request['shippingMethod']['price'] = $s['price'];
                }
            }
        } else {
            $request['paymentMethods'] = [$request['payment']];
            $request['shippingMethods'] = [$request['shippingMethod']];
        }

        return $request;
    }

    /** @return array{0: float, 1: float, 2: float} net, gross and tax of a price in the request's tax state */
    public static function split(CalculatedPrice $price, bool $gross): array
    {
        $total = $price->getTotalPrice();
        $tax = $price->getCalculatedTaxes()->getAmount();

        return [$gross ? $total - $tax : $total, $gross ? $total : $total + $tax, $tax];
    }

    private static function item(LineItem $li, float $net, float $incl, float $tax): array
    {
        $qty = max(1, $li->getQuantity());
        $d = $li->getDeliveryInformation();
        $states = $li->getStates();
        $price = $li->getPrice();

        return ['id' => $li->getId(), 'type' => $li->getType(), 'productId' => $li->getReferencedId(), 'parentId' => $li->getPayloadValue('parentId'),
            'sku' => (string) ($li->getPayloadValue('productNumber') ?? $li->getReferencedId()), 'name' => (string) $li->getLabel(), 'qty' => $qty,
            'price' => round($net / $qty, 4), 'priceInclTax' => round($incl / $qty, 4), 'rowTotal' => $net, 'rowTotalInclTax' => $incl,
            'taxPercent' => $price?->getTaxRules()->first()?->getTaxRate() ?? 0.0, 'taxAmount' => $tax,
            'listPrice' => $price?->getListPrice()?->getPrice(), 'weight' => $d?->getWeight(), 'stock' => $d?->getStock(),
            'freeShipping' => (bool) ($d?->getFreeDelivery() ?? false), 'virtual' => $states !== [] && !\in_array('is-physical', $states, true),
            'bundle' => $li->getChildren()->count() > 0,
            'categories' => array_values((array) ($li->getPayloadValue('categoryIds') ?? [])), 'tags' => array_values((array) ($li->getPayloadValue('tagIds') ?? [])),
            'minPurchase' => $li->getQuantityInformation()?->getMinPurchase(), 'maxPurchase' => $li->getQuantityInformation()?->getMaxPurchase(),
            'purchaseSteps' => $li->getQuantityInformation()?->getPurchaseSteps(),
            'attributes' => self::scalars((array) ($li->getPayloadValue('customFields') ?? []) + (array) (self::$products[(string) $li->getReferencedId()]['fields'] ?? []))
                + ($d !== null ? ['height' => $d->getHeight(), 'width' => $d->getWidth(), 'length' => $d->getLength()] : [])];
    }

    /** @return array{payment: list<array>, shipping: list<array>} the sales channel's active methods (cached five minutes) */
    private static function methods(SalesChannelContext $context, EntityRepository $payments, EntityRepository $shippings): array
    {
        $key = $context->getSalesChannelId() . '|' . $context->getCurrencyId();
        if (isset(self::$methods[$key]) && self::$methods[$key]['at'] > time() - 300) {
            return self::$methods[$key];
        }
        $ctx = $context->getContext();
        $c = new Criteria();
        $c->addFilter(new EqualsFilter('active', true), new EqualsFilter('salesChannels.id', $context->getSalesChannelId()));
        $pay = [];
        foreach ($payments->search($c, $ctx)->getEntities() as $p) {
            $pay[] = ['id' => $p->getId(), 'technicalName' => (string) $p->getTechnicalName(), 'title' => (string) ($p->getTranslation('name') ?? $p->getName())];
        }
        $c = new Criteria();
        $c->addFilter(new EqualsFilter('active', true), new EqualsFilter('salesChannels.id', $context->getSalesChannelId()));
        $c->addAssociation('prices');
        $ship = [];
        foreach ($shippings->search($c, $ctx)->getEntities() as $s) {
            $price = null;
            foreach ($s->getPrices() ?? [] as $sp) {
                if ($sp->getRuleId() === null && $sp->getCalculationRuleId() === null) {
                    $price = $sp->getCurrencyPrice()?->getCurrencyPrice($context->getCurrencyId())?->getGross();
                    break;
                }
            }
            $ship[] = ['id' => $s->getId(), 'technicalName' => (string) $s->getTechnicalName(), 'title' => (string) ($s->getTranslation('name') ?? $s->getName()), 'price' => $price];
        }

        return self::$methods[$key] = ['at' => time(), 'payment' => $pay, 'shipping' => $ship];
    }

    /** @param list<string> $ids */
    private static function productFields(array $ids, Context $context, EntityRepository $products): void
    {
        $now = time();
        $missing = array_values(array_unique(array_filter($ids, static fn (string $id) => (self::$products[$id]['at'] ?? 0) < $now - 300)));
        if ($missing === []) {
            return;
        }
        $found = $context->enableInheritance(static fn (Context $ctx) => $products->search(new Criteria($missing), $ctx)->getEntities());
        foreach ($found as $product) {
            self::$products[$product->getId()] = ['at' => $now, 'fields' => (array) ($product->getTranslation('customFields') ?? $product->getCustomFields() ?? []),
                'd' => ['weight' => $product->getWeight()]];
        }
    }

    /** @return array<string, mixed> */
    private static function scalars(array $fields): array
    {
        $out = [];
        foreach ($fields as $k => $v) {
            if (\is_scalar($v) || $v === null) {
                $out[(string) $k] = $v;
            }
        }

        return $out;
    }

    private static function address(?object $a): array
    {
        if ($a === null) {
            return [];
        }

        return ['country' => $a->getCountry()?->getIso(), 'postcode' => $a->getZipcode(), 'city' => $a->getCity(),
            'region' => $a->getCountryState()?->getTranslation('name') ?? $a->getCountryState()?->getName(), 'regionCode' => $a->getCountryState()?->getShortCode(),
            'street' => array_values(array_filter([$a->getStreet(), $a->getAdditionalAddressLine1(), $a->getAdditionalAddressLine2()])),
            'firstname' => $a->getFirstName(), 'lastname' => $a->getLastName(), 'company' => $a->getCompany(), 'telephone' => $a->getPhoneNumber(),
            'vatId' => method_exists($a, 'getVatId') ? $a->getVatId() : null];
    }

    private static function safe(\Closure $read): mixed
    {
        try {
            return $read();
        } catch (\Error) {
            return null; // a typed property the shop has not filled yet
        }
    }
}
