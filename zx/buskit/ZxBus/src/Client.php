<?php declare(strict_types=1);

namespace Zx\Bus;

use Doctrine\DBAL\Connection;
use Shopware\Core\Framework\App\ShopId\ShopIdProvider;

/**
 * Calls an app's host: signed with the app's secret as Shopware signs webhooks, over one connection per
 * host that stays open between calls, with a hard time limit. Writes one line per call to
 * var/log/zx-bus.jsonl.
 */
class Client
{
    /** @var array<string, \CurlHandle> */
    private static array $handles = [];

    /** @var array<string, array{secret: string, version: string}> */
    private array $apps = [];

    private ?string $shopId = null;

    public function __construct(
        private readonly Connection $connection,
        private readonly ShopIdProvider $shopIdProvider,
        private readonly string $logs
    ) {
    }

    /**
     * @param string $payload a JSON object, written by the caller (it carries trees already encoded)
     *
     * @return array{status: int, body: array<string, mixed>|null, ms: float, bytesOut: int, bytesIn: int, error: ?string}
     */
    public function call(string $app, string $url, string $payload, int $budgetMs): array
    {
        $info = $this->app($app);
        if ($info === null) {
            return ['status' => 0, 'body' => null, 'ms' => 0.0, 'bytesOut' => 0, 'bytesIn' => 0, 'error' => "the app $app is not installed or not active"];
        }
        $source = json_encode(['url' => (string) ($_SERVER['APP_URL'] ?? getenv('APP_URL') ?: ''), 'shopId' => $this->shopId(), 'appVersion' => $info['version']], \JSON_UNESCAPED_SLASHES);
        $body = '{"source":' . $source . ',' . substr(ltrim($payload), 1);
        $host = (string) parse_url($url, \PHP_URL_SCHEME) . '://' . parse_url($url, \PHP_URL_HOST) . ':' . (parse_url($url, \PHP_URL_PORT) ?? '');
        $curl = self::$handles[$host] ??= curl_init();
        curl_setopt_array($curl, [
            \CURLOPT_URL => $url, \CURLOPT_POST => true, \CURLOPT_POSTFIELDS => $body, \CURLOPT_RETURNTRANSFER => true,
            \CURLOPT_HTTPHEADER => ['Content-Type: application/json', 'Accept: application/json', 'Expect:',
                'shopware-shop-signature: ' . hash_hmac('sha256', (string) $body, $info['secret'])],
            \CURLOPT_TIMEOUT_MS => $budgetMs, \CURLOPT_CONNECTTIMEOUT_MS => min($budgetMs, 1000), \CURLOPT_TCP_KEEPALIVE => 1,
        ]);
        $headers = [];
        curl_setopt($curl, \CURLOPT_HEADERFUNCTION, static function ($curl, string $line) use (&$headers): int {
            $colon = strpos($line, ':');
            if ($colon !== false) {
                $headers[strtolower(trim(substr($line, 0, $colon)))] = trim(substr($line, $colon + 1));
            }

            return \strlen($line);
        });
        $started = hrtime(true);
        $raw = curl_exec($curl);
        $ms = (hrtime(true) - $started) / 1e6;
        $status = (int) curl_getinfo($curl, \CURLINFO_RESPONSE_CODE);
        $error = $raw === false ? curl_error($curl) : null;
        $decoded = null;
        if ($raw !== false && $error === null && $status === 200) {
            // the answer is signed with the same secret; an answer that is not is not taken
            if (!hash_equals(hash_hmac('sha256', (string) $raw, $info['secret']), $headers['shopware-app-signature'] ?? '')) {
                $error = 'the answer is not signed with the app\'s secret';
            } else {
                $decoded = json_decode((string) $raw, true);
                if (!\is_array($decoded)) {
                    $error = 'the answer is not JSON';
                }
            }
        }
        if ($raw === false) {
            unset(self::$handles[$host]);
        }

        return ['status' => $status, 'body' => \is_array($decoded) ? $decoded : null, 'ms' => $ms, 'bytesOut' => \strlen((string) $body),
            'bytesIn' => \is_string($raw) ? \strlen($raw) : 0, 'error' => $error ?? ($status !== 200 ? 'HTTP ' . $status . ': ' . substr((string) $raw, 0, 300) : null)];
    }

    /** @param array<string, mixed> $record */
    public function log(array $record): void
    {
        @file_put_contents(rtrim($this->logs, '/') . '/zx-bus.jsonl', json_encode($record + ['at' => gmdate('c')], \JSON_UNESCAPED_SLASHES) . "\n", \FILE_APPEND | \LOCK_EX);
    }

    /** @return array{secret: string, version: string}|null */
    /** An app that is not installed or not active takes no part: its hooks are as if not there. */
    public function active(string $app): bool
    {
        return $this->app($app) !== null;
    }

    private function app(string $name): ?array
    {
        if (!\array_key_exists($name, $this->apps)) {
            $row = $this->connection->fetchAssociative('SELECT app_secret, version FROM app WHERE name = :name AND active = 1', ['name' => $name]);
            $this->apps[$name] = $row && $row['app_secret'] ? ['secret' => (string) $row['app_secret'], 'version' => (string) $row['version']] : null;
        }

        return $this->apps[$name];
    }

    private function shopId(): string
    {
        if ($this->shopId === null) {
            $id = $this->shopIdProvider->getShopId();
            $this->shopId = \is_string($id) ? $id : (string) $id->id;
        }

        return $this->shopId;
    }
}
