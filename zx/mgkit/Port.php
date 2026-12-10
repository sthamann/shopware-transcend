<?php declare(strict_types=1);

namespace Zx\Mg;

require_once __DIR__ . '/Mg.php';

/**
 * Magento's side of the port contract (zx/portkit/Port.php): the shop's request in Magento's terms
 * (Request), and the places of a bundle's Magento modules (Port). The modules are loaded together in one
 * Magento; each place asks the ones the merchant switched on, and what each did is told apart by module.
 */
final class Request
{
    /** The port request as Magento reads it: Magento's codes of methods, countries and groups, a quote, an order. */
    public static function magento(array $r): array
    {
        $r['quoteId'] = $r['cartId'] ?? null;
        $r['store'] = (array) ($r['store'] ?? []) + ['code' => 'default', 'rate' => 1.0];
        $r['taxState'] = ($r['taxState'] ?? 'gross') === 'gross' ? 'gross' : 'net';
        $c = (array) ($r['customer'] ?? []);
        $default = (string) ($r['store']['customerGroupId'] ?? '');
        $c['group'] = empty($c['loggedIn']) ? '0' : (!empty($c['defaultGroup']) ? '1' : (string) ($c['groupId'] ?? '1'));
        $r['customer'] = $c;
        $r['groupCodes'] = $default !== '' ? [$default => '1'] : (!empty($c['defaultGroup']) && isset($c['groupId']) ? [(string) $c['groupId'] => '1'] : []);
        $r['payment'] = self::payment((array) ($r['payment'] ?? []));
        $r['paymentMethods'] = array_map([self::class, 'payment'], (array) ($r['paymentMethods'] ?? []));
        $r['paymentCodes'] = array_column($r['paymentMethods'], 'code', 'id');
        $r['shippingMethod'] = self::shipping((array) ($r['shippingMethod'] ?? []));
        $r['shippingMethods'] = array_map([self::class, 'shipping'], (array) ($r['shippingMethods'] ?? []));
        $r['shippingCodes'] = array_column($r['shippingMethods'], 'code', 'id');
        $r['countryCodes'] = (array) ($r['countries'] ?? []);
        $r['coupon'] = $r['coupons'][0] ?? null;
        foreach ($r['items'] ?? [] as $i => $item) {
            $r['items'][$i]['type'] = !empty($item['bundle']) ? 'bundle' : (!empty($item['parentId']) ? 'configurable' : 'simple');
            $r['items'][$i]['weight'] = (float) ($item['weight'] ?? 0);
        }
        // what the ports' lines of the order or the cart are, by code: Magento's totals of the modules
        $mg = [];
        foreach ((array) ($r['order']['lines'] ?? $r['lines'] ?? []) as $l) {
            if (($l['type'] ?? '') === 'zx-port' && isset($l['code'])) {
                $mg[(string) $l['code']] = ($mg[(string) $l['code']] ?? 0.0) + (float) ($l['net'] ?? $l['rowTotal'] ?? 0);
            }
        }
        $r['totals']['mg'] = $mg;
        // the checkout fields of the modules (db_schema.xml columns of quote): the customer's comment, the order's fields
        $quote = [];
        foreach ((array) (Mg::$conf['checkoutFields'] ?? []) as $f) {
            $key = (string) $f['key'];
            $quote[$key] = ($f['kind'] ?? '') === 'comment' ? (($r['checkout']['comment'] ?? '') !== '' ? $r['checkout']['comment'] : null)
                : ($r['checkout']['fields'][$key] ?? null);
        }
        $r['quoteData'] = $quote;
        if (isset($r['order'])) {
            $r['order'] = self::order($r);
        }

        return $r;
    }

    /** A Magento order made from the quote, before it is placed: what sales_model_service_quote_submit_before gets. */
    public static function draftOrder(): \Magento\Sales\Model\Order
    {
        $r = Mg::$request;
        $q = Mg::quote();

        return new \Magento\Sales\Model\Order([
            'entity_id' => null, 'increment_id' => null, 'quote_id' => $q->getId(), 'store_id' => $q->getStoreId(),
            'customer_id' => $q->getCustomerId(), 'customer_email' => $q->getCustomerEmail(), 'customer_firstname' => $q->getCustomerFirstname(),
            'customer_lastname' => $q->getCustomerLastname(), 'customer_group_id' => $q->getCustomerGroupId(), 'customer_is_guest' => $q->getCustomerIsGuest(),
            'grand_total' => $r['totals']['grand'] ?? 0, 'base_grand_total' => $r['totals']['grand'] ?? 0, 'subtotal' => $r['totals']['subtotal'] ?? 0,
            'shipping_amount' => $r['totals']['shipping'] ?? 0, 'tax_amount' => $r['totals']['tax'] ?? 0, 'order_currency_code' => $r['store']['currency'] ?? 'EUR',
            'state' => 'new', 'status' => 'pending', 'shipping_method' => $r['shippingMethod']['code'] ?? null, 'customer_note' => $r['checkout']['comment'] ?? null,
            'zx_items' => array_map(static fn ($i) => ['item_id' => $i['id'], 'product_id' => $i['productId'], 'sku' => $i['sku'], 'name' => $i['name'],
                'qty_ordered' => $i['qty'], 'price' => $i['price'], 'row_total' => $i['rowTotal'], 'price_incl_tax' => $i['priceInclTax'],
                'product_type' => $i['type'], 'weight' => $i['weight'] ?? null], (array) ($r['items'] ?? [])),
            'zx_payment' => $r['payment'] ?? [], 'zx_shipping' => $r['shipping'] ?? [], 'zx_billing' => $r['billing'] ?? [],
        ]);
    }

    /** The placed order as Magento's order data. */
    private static function order(array $r): array
    {
        $o = (array) $r['order'];
        $items = [];
        foreach ((array) ($o['lines'] ?? []) as $l) {
            $sku = ($l['type'] ?? '') === 'zx-port' ? (string) ($l['code'] ?? $l['sku']) : (string) $l['sku'];
            $items[] = ['item_id' => $l['id'], 'product_id' => $l['productId'] ?? null, 'sku' => $sku, 'name' => $l['name'], 'qty_ordered' => $l['qty'],
                'price' => $l['price'], 'row_total' => $l['rowTotal'], 'price_incl_tax' => $l['priceInclTax'], 'row_total_incl_tax' => $l['rowTotalInclTax'],
                'tax_amount' => $l['taxAmount'], 'product_type' => ($l['type'] ?? '') === 'product' ? 'simple' : (string) ($l['type'] ?? '')];
        }

        return [
            'entity_id' => $o['id'], 'increment_id' => $o['number'], 'quote_id' => null, 'store_id' => $r['store']['id'] ?? null,
            'customer_id' => $r['customer']['id'] ?? null, 'customer_email' => $r['customer']['email'] ?? null, 'customer_firstname' => $r['customer']['firstname'] ?? null,
            'customer_lastname' => $r['customer']['lastname'] ?? null, 'customer_group_id' => $r['customer']['group'] ?? '0',
            'customer_is_guest' => !empty($r['customer']['loggedIn']) ? 0 : 1,
            'grand_total' => $o['amountTotal'] ?? 0, 'base_grand_total' => $o['amountTotal'] ?? 0, 'subtotal' => $o['positionPrice'] ?? 0,
            'shipping_amount' => $o['shippingTotal'] ?? 0, 'tax_amount' => (float) ($o['amountTotal'] ?? 0) - (float) ($o['amountNet'] ?? 0),
            'total_qty_ordered' => array_sum(array_column($items, 'qty_ordered')),
            'order_currency_code' => $r['store']['currency'] ?? 'EUR', 'base_currency_code' => $r['store']['currency'] ?? 'EUR', 'state' => 'new', 'status' => 'pending',
            'created_at' => $o['createdAt'] ?? null, 'shipping_method' => $r['shippingMethod']['code'] ?? null,
            'shipping_description' => $r['shippingMethod']['title'] ?? null, 'customer_note' => $o['comment'] ?? null,
            'zx_items' => $items, 'zx_payment' => $r['payment'] ?? [], 'zx_shipping' => $r['shipping'] ?? [], 'zx_billing' => $r['billing'] ?? [],
        ];
    }

    /** A payment method by Magento's code: cash on delivery, bank transfer, check / money order; else its technical name. */
    public static function payment(array $m): array
    {
        if ($m === []) {
            return [];
        }
        $m['code'] = self::paymentCode((string) ($m['technicalName'] ?? ''), (string) ($m['id'] ?? ''));

        return $m;
    }

    public static function paymentCode(string $technical, string $id): string
    {
        return match ($technical) {
            'payment_cashpayment' => 'cashondelivery',
            'payment_prepayment' => 'banktransfer',
            'payment_invoicepayment' => 'checkmo',
            'payment_debitpayment' => 'debit',
            'payment_defaultpayment' => 'purchaseorder',
            '' => $id,
            default => (string) preg_replace('/^payment_/', '', $technical),
        };
    }

    /** A shipping method as Magento's rate: carrier_method from its technical name. */
    public static function shipping(array $m): array
    {
        if ($m === []) {
            return [];
        }
        $technical = (string) ($m['technicalName'] ?? '');
        $carrier = $technical !== '' ? (string) preg_replace('/^shipping_/', '', $technical) : (string) ($m['id'] ?? '');
        $carrier = strtolower((string) preg_replace('/[^A-Za-z0-9]+/', '', $carrier));

        return ['code' => $carrier . '_' . $carrier, 'carrier' => $carrier, 'method' => $carrier] + $m;
    }
}

final class Port implements \Zx\Port\Platform
{
    /** @var array<string, array<string, mixed>> the bundle's extensions by module name */
    private array $exts = [];

    public function __construct(array $extensions)
    {
        $modules = [];
        foreach ($extensions as $ext) {
            $conf = (array) $ext['conf'];
            $module = (string) ($conf['module'] ?? $ext['id']);
            $this->exts[$module] = $ext;
            $modules[] = ['id' => (string) $ext['id'], 'module' => $module, 'dir' => $ext['dir'] . '/module', 'conf' => $conf];
        }
        $exts = $this->exts;
        Mg::$config = static function (string $path) use ($exts) {
            $field = Mg::$conf['fields'][$path] ?? null;
            if ($field !== null && isset($exts[$field['module'] ?? ''])) {
                return ($exts[$field['module']]['config'])((string) $field['key']);
            }
            // paths the modules read that no system.xml declares: each module's "further configuration" (JSON, path => value)
            foreach ($exts as $ext) {
                $further = (array) (json_decode((string) ($ext['config'])('mgConfig'), true) ?: []);
                if (\array_key_exists($path, $further)) {
                    return $further[$path];
                }
            }

            return null;
        };
        Mg::bootModules($modules);
        // (after the runtime is loaded) the merchant's cart price rules of each module (Magento keeps them in its database): mgSalesRules
        \Zx\Mg\SalesRules::$source = static function () use ($exts): array {
            $rules = [];
            foreach ($exts as $module => $ext) {
                if (!Mg::takesPart($module)) {
                    continue;
                }
                $list = json_decode((string) (($ext['config'])('mgSalesRules') ?? ''), true);
                foreach (\is_array($list) ? $list : [] as $r) {
                    if (\is_array($r)) {
                        $rules[] = $r + ['zx_module' => $module];
                    }
                }
            }

            return $rules;
        };
    }

    /** The request: Magento's view of it, with the modules the merchant switched on. */
    private function begin(array $request): void
    {
        $on = [];
        foreach ($this->exts as $module => $ext) {
            $on[$module] = \Zx\Port\Port::active($ext);
        }
        Mg::$enabled = $on;
        Mg::$only = null;
        Mg::request(Request::magento($request));
    }

    private function port(?string $module): string
    {
        return (string) ($this->exts[(string) $module]['id'] ?? array_values($this->exts)[0]['id']);
    }

    /** @return list<array<string, mixed>> */
    private function messages(array $extra = []): array
    {
        return array_merge($extra, Mg::takeMessages());
    }

    /**
     * The rate of a line's tax. Magento rounds the tax (0.475 is 0.48 on 2.50); a rate of the cart that gives the
     * same rounded tax is that rate (19, not 19.2), else the quotient.
     */
    private static function rate(float $tax, float $amount, array $request): float
    {
        $rates = array_map('floatval', array_keys((array) ($request['totals']['taxes'] ?? [])));
        foreach ((array) ($request['items'] ?? []) as $i) {
            $rates[] = (float) ($i['taxPercent'] ?? 0);
        }
        foreach (array_unique($rates) as $r) {
            if ($r > 0 && abs(round($amount * $r / 100, 2) - round($tax, 2)) < 0.00001) {
                return $r;
            }
        }

        return round($tax / $amount * 100, 2);
    }

    public function cart(array $request): array
    {
        $this->begin($request);
        $extra = [];
        try {
            $totals = Totals::collect();
        } catch (\Magento\Framework\Exception\LocalizedException $e) {
            $totals = [];
            $extra[] = ['type' => 'error', 'text' => $e->getMessage()];
        }
        $lines = [];
        foreach ($totals as $t) {
            $amount = (float) $t['amount'];
            $tax = (float) $t['tax'];
            $line = ['port' => $this->port($t['module'] ?? null), 'code' => (string) $t['code'], 'label' => (string) $t['title'], 'amount' => $amount,
                'tax' => !empty($t['goods']) ? 'goods' : (abs($tax) > 0.00001 && abs($amount) > 0.00001 ? ['rate' => self::rate($tax, $amount, $request)] : 'none')];
            if (isset($t['gift'])) {
                $line['gift'] = $t['gift'];
            }
            $lines[] = $line;
        }

        return ['lines' => $lines, 'messages' => $this->messages($extra)];
    }

    public function check(array $request): array
    {
        $this->begin($request);
        $extra = [];
        $events = Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class);
        try {
            $quote = Mg::quote();
            $events->dispatch('checkout_submit_before', ['quote' => $quote]);
            $events->dispatch('sales_model_service_quote_submit_before', ['quote' => $quote, 'order' => Request::draftOrder()]);
            // the addresses the customer gave, as Magento's checkout assigns them: plugins on these services may refuse them
            Address::assign($quote);
        } catch (\Magento\Framework\Exception\LocalizedException|\Magento\Framework\Exception\InputException $e) {
            $extra[] = ['type' => 'error', 'text' => $e->getMessage()];
        } catch (\Throwable $e) {
            // an HTTP error of the checkout's call (403, 400, ...): Magento answers the request with it, the order is not placed
            if (!self::httpError($e)) {
                throw $e;
            }
            $extra[] = ['type' => 'error', 'text' => $e->getMessage() !== '' ? $e->getMessage() : 'This request is not permitted.'];
        }
        $ids = static function (?array $codes, array $methods): ?array {
            if ($codes === null) {
                return null;
            }

            return array_values(array_map(static fn ($m) => (string) $m['id'], array_filter($methods, static fn ($m) => \in_array($m['code'] ?? '', $codes, true))));
        };

        $meet = static fn (?array $a, ?array $b): ?array => $a === null ? $b : ($b === null ? $a : array_values(array_intersect($a, $b)));
        $quote = Mg::quote();

        return ['messages' => $this->messages($extra),
            'payments' => $ids($meet(Totals::paymentMethods(), Address::paymentList($quote)), (array) (Mg::$request['paymentMethods'] ?? [])),
            'shipping' => $ids($meet(Totals::shippingRates(), Address::groupedRates($quote)), (array) (Mg::$request['shippingMethods'] ?? []))];
    }

    private static function httpError(\Throwable $e): bool
    {
        return $e instanceof \Magento\Framework\Webapi\Exception
            || (interface_exists(\Symfony\Component\HttpKernel\Exception\HttpExceptionInterface::class) && $e instanceof \Symfony\Component\HttpKernel\Exception\HttpExceptionInterface);
    }

    public function product(array $request, array $product): ?array
    {
        return null;
    }

    public function order(array $request): array
    {
        $ports = [];
        foreach ($this->exts as $module => $ext) {
            if (!\Zx\Port\Port::active($ext) || !self::hasOrderEvents($module)) {
                continue;
            }
            // module by module, each on its own copy of the order: what it sets is its own custom field
            $this->begin($request);
            Mg::$only = $module;
            $order = Mg::$order;
            $quote = Mg::quote();
            $events = Mg::$om->get(\Magento\Framework\Event\ManagerInterface::class);
            foreach (self::ORDER_EVENTS as $name) {
                try {
                    $events->dispatch($name, ['order' => $order, 'quote' => $quote]);
                } catch (\Magento\Framework\Exception\LocalizedException|Unsupported $e) {
                    // the order is placed: an observer that would stop it is too late here, and is noted on the order
                    $order->comments[] = $name . ': ' . $e->getMessage();
                }
            }
            $ports[(string) $ext['id']] = ['data' => $order->zxChanges(), 'comments' => $order->comments];
        }
        Mg::$only = null;

        return ['ports' => $ports, 'messages' => []];
    }

    public const ORDER_EVENTS = ['sales_model_service_quote_submit_before', 'sales_order_place_before', 'sales_order_place_after', 'sales_order_save_after',
        'sales_model_service_quote_submit_success', 'checkout_submit_all_after', 'sales_order_save_commit_after', 'checkout_onepage_controller_success_action'];

    private static function hasOrderEvents(string $module): bool
    {
        foreach (self::ORDER_EVENTS as $e) {
            foreach ((array) (Mg::$conf['events'][$e] ?? []) as $o) {
                if (($o['module'] ?? null) === $module) {
                    return true;
                }
            }
        }

        return false;
    }
}

/**
 * Magento's checkout assigns the customer's addresses and lists the payment methods and shipping rates
 * through services modules plug into: to refuse an address (one it does not trust, a postcode it does not
 * deliver to) or to leave some methods out. The check asks them as the checkout does; a service no module
 * plugs into is not asked (Magento's own would take what the shop took).
 */
final class Address
{
    private static function intercepted(object $o): bool
    {
        return str_starts_with($o::class, 'Zx\\Mg\\Generated\\');
    }

    public static function assign(\Magento\Quote\Model\Quote $quote): void
    {
        $shipping = Mg::$om->get(\Magento\Quote\Model\ShippingAddressManagementInterface::class);
        $billing = Mg::$om->get(\Magento\Quote\Api\BillingAddressManagementInterface::class);
        if (!self::intercepted($shipping) && !self::intercepted($billing)) {
            return;
        }
        // Magento's checkout assigns them in a REST call (payment-information): its area and its body, while they run
        $address = static fn (\Magento\Quote\Model\Quote\Address $a): array => array_intersect_key($a->getData(), array_flip(
            ['firstname', 'lastname', 'company', 'street', 'city', 'postcode', 'region', 'region_id', 'country_id', 'telephone', 'email', 'vat_id']));
        \Magento\Framework\Webapi\Rest\Request::$body = [
            'cartId' => (string) $quote->getId(),
            'email' => (string) (Mg::$request['customer']['email'] ?? ''),
            'paymentMethod' => ['method' => (string) (Request::payment((array) (Mg::$request['payment'] ?? []))['code'] ?? ''),
                'extension_attributes' => ['comment' => (string) (Mg::$request['checkout']['comment'] ?? '')]],
            'billingAddress' => $address($quote->getBillingAddress()),
            'addressInformation' => ['shipping_address' => $address($quote->getShippingAddress())],
        ];
        $area = \Magento\Framework\App\State::$area;
        \Magento\Framework\App\State::$area = \Magento\Framework\App\Area::AREA_WEBAPI_REST;
        try {
            if (self::intercepted($shipping)) {
                $shipping->assign($quote->getId(), $quote->getShippingAddress());
            }
            if (self::intercepted($billing)) {
                $billing->assign($quote->getId(), $quote->getBillingAddress(), false);
            }
        } finally {
            \Magento\Framework\App\State::$area = $area;
            \Magento\Framework\Webapi\Rest\Request::$body = [];
        }
    }

    /** @return list<string>|null the payment methods the checkout's list leaves, by code (null: no module plugs into it) */
    public static function paymentList(\Magento\Quote\Model\Quote $quote): ?array
    {
        $management = Mg::$om->get(\Magento\Quote\Api\PaymentMethodManagementInterface::class);
        if (!self::intercepted($management)) {
            return null;
        }

        return array_values(array_map(static fn ($m) => (string) $m->getCode(), (array) $management->getList($quote->getId())));
    }

    /** @return list<string>|null the shipping rates the quote's address leaves, by code (null: no module plugs into it) */
    public static function groupedRates(\Magento\Quote\Model\Quote $quote): ?array
    {
        // the address as the request has it (the constructor's shape), so that the plugins see its country and postcode
        $a = ['address_type' => 'shipping'] + (array) (Mg::$request['shipping'] ?? []);
        $address = Mg::$om->create(\Magento\Quote\Model\Quote\Address::class, ['a' => $a, 'quote' => $quote]);
        if (!self::intercepted($address)) {
            return null;
        }
        $out = [];
        foreach ((array) $address->getGroupedAllShippingRates() as $rates) {
            foreach ((array) $rates as $r) {
                $out[] = (string) $r->getCarrier() . '_' . (string) $r->getMethod();
            }
        }

        return $out;
    }
}
