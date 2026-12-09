<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/**
 * What a host asks the shop for during a hook, and how both sides name it.
 *
 * An API call: {"api": "admin"|"store", "method", "path", "body", "headers"}. A call that reads is
 * answered by the shop and the hook runs again with the answer; a call that writes is an effect: the
 * shop performs it after it has taken the hook's changes.
 */
final class Calls
{
    private const READS = ['#^/search/#', '#^/search-ids/#', '#^/aggregate/#', '#^/_action/system-config(\?|$)#'];

    private const STORE_READS = ['#^/product#', '#^/category#', '#^/navigation#', '#^/search#', '#^/cms/#', '#^/breadcrumb/#',
        '#^/country#', '#^/currency#', '#^/language#', '#^/salutation#', '#^/payment-method#', '#^/shipping-method#', '#^/landing-page/#'];

    /** @param array<string, mixed> $call */
    public static function key(array $call): string
    {
        $headers = (array) ($call['headers'] ?? []);
        ksort($headers);

        return sha1((string) json_encode([$call['api'] ?? 'admin', strtoupper((string) ($call['method'] ?? 'GET')), $call['path'] ?? '', $call['body'] ?? null, $headers],
            \JSON_PRESERVE_ZERO_FRACTION | \JSON_UNESCAPED_SLASHES));
    }

    /** @param array<string, mixed> $call */
    public static function reads(array $call): bool
    {
        $method = strtoupper((string) ($call['method'] ?? 'GET'));
        if ($method === 'GET') {
            return true;
        }
        if ($method !== 'POST') {
            return false;
        }
        foreach (($call['api'] ?? 'admin') === 'store' ? self::STORE_READS : self::READS as $pattern) {
            if (preg_match($pattern, (string) $call['path'])) {
                return ($call['api'] ?? 'admin') === 'store' || !str_starts_with((string) $call['path'], '/_action/system-config');
            }
        }

        return false;
    }
}
