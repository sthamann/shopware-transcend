<?php declare(strict_types=1);

namespace Zx\Bus;

use Zx\Bus\Wire\Path;

/**
 * Which places a hook may change. Every operation of an answer is checked against the rules before
 * anything is applied; one place outside them refuses the whole answer.
 *
 *   - never: identities (ids, versions, entity names) and the read-only roots a hook got along;
 *   - money (prices, price definitions, amounts) only where the registration says the hook decides
 *     about money (`money: true`, which the logic graph sets when the handler writes one);
 *   - for the rest, the patterns of the hook's kind and of the registration (`allow`).
 */
final class Guard
{
    private const NEVER = ['**/id', '**/versionId', '**/parentVersionId', '**/_uniqueIdentifier', '**/_entityName', '**/_fieldVisibility/**',
        '**/context/**', '**/salesChannelContext/**', '**/request/**', '*/context', '*/salesChannelContext', '*/request'];

    private const MONEY = ['**/price', '**/price/**', '**/prices', '**/prices/**', '**/calculatedPrice', '**/calculatedPrice/**',
        '**/calculatedPrices', '**/calculatedPrices/**', '**/cheapestPrice', '**/cheapestPrice/**', '**/calculatedCheapestPrice',
        '**/calculatedCheapestPrice/**', '**/priceDefinition', '**/priceDefinition/**', '**/listPrice/**', '**/purchasePrices/**',
        '**/amountTotal', '**/amountNet', '**/positionPrice', '**/shippingTotal', '**/shippingCosts/**'];

    /** @var list<list<string>> */
    private array $allow;

    /**
     * @param list<string> $allow patterns of places the hook may change
     */
    public function __construct(array $allow, private readonly bool $money)
    {
        $this->allow = array_map([Path::class, 'pattern'], $allow);
    }

    /** @param array<string, mixed> $registration */
    public static function of(array $registration, array $kindAllows): self
    {
        $hook = (array) ($registration['hook'] ?? []);

        return new self(array_merge($kindAllows, (array) ($hook['allow'] ?? [])), (bool) ($hook['money'] ?? false));
    }

    private const MONEY_KEYS = ['price', 'prices', 'calculatedPrice', 'calculatedPrices', 'cheapestPrice', 'calculatedCheapestPrice',
        'priceDefinition', 'listPrice', 'purchasePrices', 'amountTotal', 'amountNet', 'positionPrice', 'shippingTotal'];

    /** A new value that holds a price somewhere in it. */
    private static function money(mixed $node): ?string
    {
        if (!\is_array($node)) {
            return null;
        }
        if (isset($node['o']) && (str_starts_with((string) $node['o'], 'Shopware\\Core\\Checkout\\Cart\\Price\\')
            || str_starts_with((string) $node['o'], 'Shopware\\Core\\Framework\\DataAbstractionLayer\\Pricing\\'))) {
            return (string) $node['o'];
        }
        foreach ((array) ($node['p'] ?? []) as $key => $value) {
            if (\in_array((string) $key, self::MONEY_KEYS, true) && $value !== null) {
                return (string) $key;
            }
        }
        foreach (['p', 'l', 'a'] as $k) {
            foreach ((array) ($node[$k] ?? []) as $value) {
                if (($found = self::money($value)) !== null) {
                    return $found;
                }
            }
        }

        return null;
    }

    /**
     * @param list<array<string, mixed>> $ops
     *
     * @return string|null the first place that may not be changed, with the reason
     */
    public function refuse(array $ops): ?string
    {
        foreach ($ops as $op) {
            $path = array_values((array) ($op['p'] ?? []));
            foreach (self::NEVER as $never) {
                if (Path::matches($path, Path::pattern($never))) {
                    return Path::show($path) . ' may not be changed by an app';
                }
            }
            // a criteria's associations are named like the fields they load ('prices'): a query, not money
            if (!$this->money && !\in_array('associations', $path, true)) {
                foreach (self::MONEY as $money) {
                    if (Path::matches($path, Path::pattern($money))) {
                        return Path::show($path) . ' is money; this hook is not registered to decide about money';
                    }
                }
            }
            if (!$this->money && isset($op['s']) && ($what = self::money($op['s'])) !== null) {
                return Path::show($path) . ' would carry money (' . $what . '); this hook is not registered to decide about money';
            }
            $allowed = false;
            foreach ($this->allow as $pattern) {
                if (Path::matches($path, $pattern)) {
                    $allowed = true;
                    break;
                }
            }
            if (!$allowed) {
                return Path::show($path) . ' is outside what this hook may change';
            }
        }

        return null;
    }
}
