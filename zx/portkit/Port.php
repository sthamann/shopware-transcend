<?php declare(strict_types=1);

/**
 * TRANSCEND's port contract: the one place every carried platform meets the shop.
 *
 * An extension of another shop system (a WooCommerce extension, a Magento 2 module) runs in a runtime of
 * its own platform's API (zx/wpkit, zx/mgkit). That runtime never sees Shopware: it gets the shop's request
 * as one neutral array (the request schema, built by Zx\Port\Shop from the shop's cart, order or product)
 * and answers with one neutral array (the result schema). The Shopware side (Zx\Port\Bridge\*) turns the
 * answers into what the shop does: line items, cart errors, blocked methods, purchase limits, custom
 * fields of the order. A new platform is a runtime that implements Platform; nothing here changes.
 *
 * Request (transcend.port/request/1), the parts a place fills:
 *   store       id, name, currency, symbol, decimals, locale, country, url, customerGroupId (the default group)
 *   customer    id, email, firstname, lastname, loggedIn, groupId, groupName, defaultGroup, orderCount, attributes
 *   taxState    gross | net | tax-free
 *   payment, shippingMethod             the chosen methods: id, technicalName, title (shipping: price)
 *   paymentMethods, shippingMethods     the sales channel's active methods
 *   countries   id => ISO code
 *   shipping, billing                   addresses: country, postcode, city, region, regionCode, street[], firstname, ...
 *   cartId, items[]                     the goods: id, productId, parentId, sku, name, qty, price, priceInclTax,
 *                                       rowTotal, rowTotalInclTax, taxPercent, taxAmount, listPrice, weight, stock,
 *                                       virtual, freeShipping, categories, tags, minPurchase, maxPurchase,
 *                                       purchaseSteps, attributes (the product's custom fields)
 *   lines[]     the cart's other lines: id, type, label, code, port, net, gross, tax (discounts, ports' own lines)
 *   totals      subtotal, subtotalInclTax, discount, shipping, shippingInclTax, tax, taxes{rate: amount}, grand, taxRate
 *   coupons[]   promotion codes
 *   checkout    comment (the customer's), fields (the order's custom fields of the ports' checkout fields)
 *   order       (order.placed) id, number, createdAt, state, comment, customFields, lines[] with every line of the order
 *   product     (product.loaded) one product as items[] has it, with minPurchase, maxPurchase, purchaseSteps
 *
 * Result (transcend.port/result/1), per place:
 *   cart        lines[]: port, code, label, amount (net), tax ('goods' | 'none' | ['rate' => float]),
 *               gift ({sku, qty}: the shop's product of that number, added for nothing)
 *               messages[]: port, type (error | warning | notice), text
 *   check       messages[], payments (ids left, null: untouched), shipping (ids left, null: untouched)
 *   product     minPurchase, maxPurchase, purchaseSteps (any of them; null: untouched)
 *   order       ports{id: {data, comments}}, messages[]
 */

namespace Zx\Port;

if (\interface_exists(Platform::class, false)) {
    return; // another carried extension of this process loaded the contract already
}

interface Platform
{
    /**
     * @param list<array<string, mixed>> $extensions this platform's extensions of the bundle: id, dir, conf, and
     *        config, a Closure(string $key): mixed over the shop's configuration of that extension
     */
    public function __construct(array $extensions);

    /** @return array{lines: list<array<string, mixed>>, messages: list<array<string, mixed>>} */
    public function cart(array $request): array;

    /** @return array{messages: list<array<string, mixed>>, payments: ?list<string>, shipping: ?list<string>} */
    public function check(array $request): array;

    /** @return array{minPurchase?: ?int, maxPurchase?: ?int, purchaseSteps?: ?int}|null */
    public function product(array $request, array $product): ?array;

    /** @return array{ports: array<string, array{data: array<string, mixed>, comments: list<string>}>, messages: list<array<string, mixed>>} */
    public function order(array $request): array;
}

/**
 * The extensions of one bridge plugin (port/ports.json), grouped by platform: one runtime per platform,
 * with all of its extensions loaded together, as that platform loads them (one WordPress with its
 * plugins, one Magento with its modules).
 */
final class Port
{
    /** @var array<string, array{platforms: list<Platform>, ports: array<string, array<string, mixed>>}> by directory */
    private static array $loaded = [];

    /** @var array<string, \Closure> the shop's configuration of the current request, by directory (a sales channel's) */
    private static array $config = [];

    /** @var array<string, array<string, int>> what the bridge noted: a runtime that failed, a place it skipped */
    public static array $notes = [];

    /**
     * @param \Closure(string $key): mixed $config the shop's configuration of the plugin, by key
     *
     * @return list<Platform> the runtimes of the extensions switched on, each booted once per worker
     */
    public static function platforms(string $dir, \Closure $config): array
    {
        $dir = rtrim($dir, '/');
        // the runtimes stay booted for the worker's life; the configuration is the current request's
        self::$config[$dir] = $config;
        if (!isset(self::$loaded[$dir])) {
            $manifest = (array) json_decode((string) file_get_contents($dir . '/ports.json'), true);
            $groups = [];
            $ports = [];
            foreach ((array) ($manifest['extensions'] ?? []) as $ext) {
                $prefix = (string) ($ext['configPrefix'] ?? '');
                $ext['dir'] = $dir . '/' . trim((string) $ext['dir'], '/');
                // x<i> and the key, capitalised: config.xml accepts letters and digits only (zx/port.py: prefixed)
                $ext['config'] = static fn (string $key) => (self::$config[$dir])($prefix === '' ? $key : $prefix . \ucfirst($key));
                $ext['conf'] = is_file($ext['dir'] . '/port.json') ? (array) json_decode((string) file_get_contents($ext['dir'] . '/port.json'), true) : [];
                $ports[(string) $ext['id']] = $ext;
                if (!empty($ext['runtime']['class'])) {
                    $groups[(string) $ext['runtime']['class']][] = $ext; // one of settings alone has no runtime
                }
            }
            $platforms = [];
            foreach ($groups as $class => $exts) {
                $file = $dir . '/' . trim((string) $exts[0]['runtime']['file'], '/');
                require_once $file;
                $platforms[] = new $class($exts);
            }
            self::$loaded[$dir] = ['platforms' => $platforms, 'ports' => $ports];
        }

        return self::$loaded[$dir]['platforms'];
    }

    /** @return array<string, array<string, mixed>> the extensions of the bundle by id */
    public static function ports(string $dir): array
    {
        return self::$loaded[rtrim($dir, '/')]['ports'] ?? [];
    }

    /** Whether the merchant switched an extension of a bundle off (its "active" field). */
    public static function active(array $ext): bool
    {
        if (empty($ext['switch'])) {
            return true;
        }
        $v = ($ext['config'])('active');

        return $v === null || $v === '' || (bool) $v;
    }

    public static function note(string $kind, string $what): void
    {
        if (!isset(self::$notes[$kind][$what])) {
            error_log('[zx-port] ' . $kind . ': ' . $what);   // once per worker: what a runtime left out or could not do
        }
        self::$notes[$kind][$what] = (self::$notes[$kind][$what] ?? 0) + 1;
    }

    /**
     * One call of a runtime: what it throws ends this runtime's part of the place, not the shop's request (the
     * hook's failure mode). @template T @param \Closure(): T $call @param T $fallback @return T
     */
    public static function guarded(string $what, \Closure $call, mixed $fallback): mixed
    {
        try {
            return $call();
        } catch (\Throwable $e) {
            self::note('failed', $what . ': ' . $e::class . ': ' . $e->getMessage());
            error_log('[zx-port] ' . $what . ': ' . $e::class . ': ' . $e->getMessage() . ' (' . basename($e->getFile()) . ':' . $e->getLine() . ')');

            return $fallback;
        }
    }

    /** The order's custom field of a port: its own, so that two ports (or two apps) never write over each other. */
    public static function field(string $port): string
    {
        return (string) preg_replace('/[^a-z0-9_]+/', '_', strtolower($port));
    }
}
