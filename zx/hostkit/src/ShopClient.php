<?php declare(strict_types=1);

namespace Zx\Host;

/**
 * One registered shop: its Admin API with the credentials it handed over at registration, and its
 * Store API with the access key and context token of the customer the current request is about.
 */
final class ShopClient
{
    /** Set per request from the gateway payload; the Store API needs them. */
    public ?string $accessKey = null;

    public ?string $contextToken = null;

    /** @var list<array{0: string, 1: string, 2: int, 3: float}> calls made, for the request log */
    public array $calls = [];

    /** @param array<string, mixed> $record */
    public function __construct(public readonly string $id, private array $record)
    {
    }

    public function secret(): string
    {
        return (string) $this->record['secret'];
    }

    /** The address the shop gave. Links for customers are built from this. */
    /** When the app was registered in this shop (Unix time), if the record says. */
    public function registered(): ?int
    {
        return isset($this->record['registered']) ? (int) $this->record['registered'] : null;
    }

    public function publicUrl(): string
    {
        return rtrim((string) $this->record['shopUrl'], '/');
    }

    /** The address the host reaches the shop at. Differs only where a development setup says so. */
    public function url(): string
    {
        $url = $this->publicUrl();
        foreach (array_filter(explode(',', (string) getenv('ZX_SHOP_URL_MAP'))) as $pair) {
            [$from, $to] = explode('=', $pair, 2) + [1 => ''];
            if (rtrim($from, '/') === $url && $to !== '') {
                return rtrim($to, '/');
            }
        }

        return $url;
    }

    private bool $renewed = false;

    private function tokenFile(): string
    {
        return Host::var('token-' . preg_replace('/[^A-Za-z0-9]/', '', $this->id) . '.json');
    }

    /** Drop what is remembered about access to this shop. */
    public function forget(): void
    {
        @unlink($this->tokenFile());
    }

    private function token(): string
    {
        $file = $this->tokenFile();
        $cached = json_decode((string) @file_get_contents($file), true);
        if (\is_array($cached) && ($cached['until'] ?? 0) > time() + 30) {
            return (string) $cached['token'];
        }
        [$status, $reply] = $this->send('POST', '/api/oauth/token', [
            'grant_type' => 'client_credentials', 'client_id' => $this->record['apiKey'] ?? '', 'client_secret' => $this->record['secretKey'] ?? '',
        ], ['Content-Type: application/json', 'Accept: application/json']);
        if ($status !== 200 || empty($reply['access_token'])) {
            throw new ShopError($status, 'POST /api/oauth/token', $reply);
        }
        file_put_contents($file, json_encode(['token' => $reply['access_token'], 'until' => time() + (int) ($reply['expires_in'] ?? 600)]));
        chmod($file, 0600);

        return (string) $reply['access_token'];
    }

    /**
     * @param array<mixed>|null $body
     * @param list<string> $headers
     *
     * @return array{0: int, 1: mixed}
     */
    private function send(string $method, string $path, ?array $body, array $headers): array
    {
        $started = microtime(true);
        if ($this->url() !== $this->publicUrl() && ($public = parse_url($this->publicUrl())) && isset($public['host'])) {
            // reached at another address in development: the shop still sees its own name, and the
            // URLs it makes (media, links) are the ones its customers use
            $headers[] = 'Host: ' . $public['host'] . (isset($public['port']) ? ':' . $public['port'] : '');
        }
        $curl = curl_init($this->url() . $path);
        curl_setopt_array($curl, [
            \CURLOPT_CUSTOMREQUEST => $method, \CURLOPT_RETURNTRANSFER => true, \CURLOPT_HTTPHEADER => $headers,
            \CURLOPT_TIMEOUT => 30, \CURLOPT_CONNECTTIMEOUT => 5,
        ]);
        if ($body !== null) {
            curl_setopt($curl, \CURLOPT_POSTFIELDS, json_encode($body === [] ? new \stdClass() : $body, \JSON_THROW_ON_ERROR));
        }
        $raw = curl_exec($curl);
        $status = (int) curl_getinfo($curl, \CURLINFO_RESPONSE_CODE);
        if ($raw === false) {
            $error = curl_error($curl);
            curl_close($curl);
            throw new ShopError(0, "$method $path", ['errors' => [['detail' => 'The shop could not be reached: ' . $error]]]);
        }
        curl_close($curl);
        $this->calls[] = [$method, $path, $status, round((microtime(true) - $started) * 1000)];

        return [$status, $raw === '' ? null : (json_decode((string) $raw, true) ?? $raw)];
    }

    /**
     * Admin API.
     *
     * @param array<mixed>|null $body
     * @param array<string, string> $headers
     */
    public function admin(string $method, string $path, ?array $body = null, array $headers = []): mixed
    {
        if (($bus = Host::busChannel()) !== null) {
            return $bus->api('admin', $method, $path, $body, $headers);
        }
        $all = ['Accept: application/json', 'Content-Type: application/json', 'Authorization: Bearer ' . $this->token()];
        foreach ($headers as $name => $value) {
            $all[] = "$name: $value";
        }
        [$status, $reply] = $this->send($method, '/api' . $path, $body, $all);
        if (($status === 401 || $status === 403) && !$this->renewed) {
            // A token of an app that was installed again still passes as a token, but has no rights left:
            // the shop answers 403, not 401. Ask for a new one, once.
            $this->renewed = true;
            $this->forget();
            $all[2] = 'Authorization: Bearer ' . $this->token();
            [$status, $reply] = $this->send($method, '/api' . $path, $body, $all);
        }
        if ($status >= 400) {
            throw new ShopError($status, "$method /api$path", $reply);
        }

        return $reply;
    }

    /**
     * An Admin API call passed on as it came: for the administration in the shop's iframe, whose
     * calls the host makes as the app.
     *
     * @param array<string, string> $headers
     *
     * @return array{0: int, 1: string, 2: string} status, content type, body
     */
    public function pass(string $method, string $path, string $body, array $headers): array
    {
        $once = function () use ($method, $path, $body, $headers): array {
            $started = microtime(true);
            $all = ['Authorization: Bearer ' . $this->token()];
            foreach ($headers as $name => $value) {
                $all[] = "$name: $value";
            }
            $curl = curl_init($this->url() . '/api' . $path);
            curl_setopt_array($curl, [
                \CURLOPT_CUSTOMREQUEST => $method, \CURLOPT_RETURNTRANSFER => true, \CURLOPT_HTTPHEADER => $all,
                \CURLOPT_TIMEOUT => 60, \CURLOPT_CONNECTTIMEOUT => 5,
            ]);
            if ($body !== '') {
                curl_setopt($curl, \CURLOPT_POSTFIELDS, $body);
            }
            $raw = curl_exec($curl);
            $status = (int) curl_getinfo($curl, \CURLINFO_RESPONSE_CODE);
            $type = (string) curl_getinfo($curl, \CURLINFO_CONTENT_TYPE);
            $error = $raw === false ? curl_error($curl) : null;
            curl_close($curl);
            if ($error !== null) {
                throw new ShopError(0, "$method /api$path", ['errors' => [['detail' => 'The shop could not be reached: ' . $error]]]);
            }
            $this->calls[] = [$method, $path, $status, round((microtime(true) - $started) * 1000)];

            return [$status, $type, (string) $raw];
        };
        $reply = $once();
        if ($reply[0] === 401 && !$this->renewed) {
            $this->renewed = true;
            $this->forget();
            $reply = $once();
        }

        return $reply;
    }

    /**
     * Store API, as the customer of the current request.
     *
     * @param array<mixed>|null $body
     */
    public function store(string $method, string $path, ?array $body = null, ?string $languageId = null): mixed
    {
        if ($this->accessKey === null) {
            throw new Unlinked('The Store API needs the sales channel of a storefront request; this code ran without one.');
        }
        if (($bus = Host::busChannel()) !== null) {
            $headers = ['sw-access-key' => $this->accessKey];
            if ($this->contextToken !== null) {
                $headers['sw-context-token'] = $this->contextToken;
            }
            if ($languageId !== null) {
                $headers['sw-language-id'] = $languageId;
            }

            return $bus->api('store', $method, $path, $body, $headers);
        }
        $all = ['Accept: application/json', 'Content-Type: application/json', 'sw-access-key: ' . $this->accessKey];
        if ($this->contextToken !== null) {
            $all[] = 'sw-context-token: ' . $this->contextToken;
        }
        if ($languageId !== null) {
            $all[] = 'sw-language-id: ' . $languageId;
        }
        [$status, $reply] = $this->send($method, '/store-api' . $path, $body, $all);
        if ($status >= 400) {
            throw new ShopError($status, "$method /store-api$path", $reply);
        }

        return $reply;
    }
}
