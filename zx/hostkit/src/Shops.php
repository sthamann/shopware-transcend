<?php declare(strict_types=1);

namespace Zx\Host;

/**
 * The registered shops and the app protocol: registration, confirmation, signatures.
 * Kept in one JSON file; replace with a database when more than one process writes.
 */
final class Shops
{
    public static function sign(string $data, string $secret): string
    {
        return hash_hmac('sha256', $data, $secret);
    }

    /** @return array<string, array<string, mixed>> */
    private static function read(): array
    {
        $raw = @file_get_contents(Host::var('shops.json'));

        return $raw ? (json_decode($raw, true) ?: []) : [];
    }

    /** @param callable(array<string, mixed>): array<string, mixed> $change */
    private static function update(string $shopId, callable $change): void
    {
        $lock = fopen(Host::var('shops.lock'), 'c');
        flock($lock, \LOCK_EX);
        try {
            $all = self::read();
            $all[$shopId] = $change($all[$shopId] ?? []);
            $tmp = Host::var('shops.json.tmp');
            file_put_contents($tmp, json_encode($all, \JSON_PRETTY_PRINT));
            chmod($tmp, 0600);
            rename($tmp, Host::var('shops.json'));
        } finally {
            flock($lock, \LOCK_UN);
            fclose($lock);
        }
    }

    public static function get(string $shopId): ?ShopClient
    {
        $record = self::read()[$shopId] ?? null;

        return $record && !empty($record['secret']) ? new ShopClient($shopId, $record) : null;
    }

    /** @return list<ShopClient> */
    public static function all(): array
    {
        $out = [];
        foreach (self::read() as $id => $record) {
            if (!empty($record['secret'])) {
                $out[] = new ShopClient((string) $id, $record);
            }
        }

        return $out;
    }

    /**
     * @param array<string, string> $headers lower-case names
     *
     * @return array<string, string>
     */
    public static function register(string $query, array $headers): array
    {
        if (!hash_equals(self::sign($query, Host::secret()), $headers['shopware-app-signature'] ?? '')) {
            throw new Refused(401, 'The registration request is not signed with the app secret.');
        }
        parse_str($query, $values);
        $shopId = (string) ($values['shop-id'] ?? '');
        $shopUrl = (string) ($values['shop-url'] ?? '');
        if ($shopId === '' || $shopUrl === '') {
            throw new Refused(400, 'shop-id and shop-url are required.');
        }
        $known = self::read()[$shopId] ?? null;
        if ($known && !empty($known['secret']) && getenv('ALLOW_UNSIGNED_REREGISTRATION') !== '1'
            && !hash_equals(self::sign($query, (string) $known['secret']), $headers['shopware-shop-signature'] ?? '')) {
            // A shop we know proves that it is the same shop by signing with its current secret.
            throw new Refused(401, 'This shop is registered; the request does not carry its current signature.');
        }
        $secret = bin2hex(random_bytes(32));
        self::update($shopId, static fn (array $r): array => ['pending' => ['secret' => $secret, 'shopUrl' => $shopUrl]] + $r);

        return [
            'proof' => self::sign($shopId . $shopUrl . Host::$config['app'], Host::secret()),
            'secret' => $secret,
            'confirmation_url' => Host::url() . '/register/confirm',
        ];
    }

    /** @param array<string, string> $headers */
    public static function confirm(string $body, array $headers): void
    {
        $data = json_decode($body, true);
        $shopId = \is_array($data) ? (string) ($data['shopId'] ?? '') : '';
        $waiting = (self::read()[$shopId] ?? [])['pending'] ?? null;
        if (!$waiting || !hash_equals(self::sign($body, (string) $waiting['secret']), $headers['shopware-shop-signature'] ?? '')) {
            throw new Refused(401, 'The confirmation is not signed with the secret of the registration.');
        }
        self::update($shopId, static function (array $r) use ($waiting, $data): array {
            unset($r['pending']);

            return ['secret' => $waiting['secret'], 'shopUrl' => $data['shopUrl'] ?? $waiting['shopUrl'],
                'apiKey' => $data['apiKey'] ?? null, 'secretKey' => $data['secretKey'] ?? null, 'registered' => $r['registered'] ?? time()] + $r;
        });
        // new credentials: what was cached for the old ones is void
        self::get($shopId)?->forget();
        Remote\SchemaLink::forget($shopId);
    }

    /**
     * Who sent a signed POST.
     *
     * @param array<string, string> $headers
     *
     * @return array{0: ShopClient, 1: array<string, mixed>}
     */
    public static function sender(string $body, array $headers): array
    {
        $payload = json_decode($body, true);
        if (!\is_array($payload)) {
            throw new Refused(400, 'The request is not JSON.');
        }
        $shop = self::get((string) ($payload['source']['shopId'] ?? ''));
        if ($shop === null) {
            throw new Refused(401, 'Unknown shop.');
        }
        if (!hash_equals(self::sign($body, $shop->secret()), $headers['shopware-shop-signature'] ?? '')) {
            throw new Refused(401, "The request is not signed with the shop's secret.");
        }

        return [$shop, $payload];
    }

    /** A signed GET, as Shopware sends for admin modules. */
    public static function iframe(string $query): ShopClient
    {
        $marker = '&shopware-shop-signature=';
        $cut = strrpos($query, $marker);
        parse_str($query, $values);
        $shop = self::get((string) ($values['shop-id'] ?? ''));
        if ($shop === null) {
            throw new Refused(401, 'Unknown shop.');
        }
        if ($cut === false || !hash_equals(self::sign(substr($query, 0, $cut), $shop->secret()), substr($query, $cut + \strlen($marker)))) {
            throw new Refused(401, "The request is not signed with the shop's secret.");
        }

        return $shop;
    }
}
