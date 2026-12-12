<?php declare(strict_types=1);

namespace Zx\Portable;

/** Private, one request per connection. Never send customer data, PHP objects or credentials. */
final class Client
{
    private array $rules = [];
    private string $digest;
    private string $tenant;
    private string $raw;
    private ?\FFI $ffi = null;

    public function __construct()
    {
        $raw = $this->raw = file_get_contents(__DIR__ . '/Resources/plan.json');
        $plan = json_decode($raw, true, flags: JSON_THROW_ON_ERROR);
        $this->digest = hash('sha256', $raw);
        $this->tenant = $plan['tenant'];
        foreach ($plan['rules'] as $r) {
            $this->rules[$r['id']] = $r;
        }
    }

    public function decide(array $items, ?array $checkout = null): array
    {
        $socket = getenv('ZX_UCIR_SOCKET');
        if (getenv('ZX_UCIR_PLAN') !== $this->digest) {
            throw new \RuntimeException('Portable plan is not pinned');
        }
        $request = ['tenant' => $this->tenant, 'currency' => 'EUR', 'items' => array_values($items), 'checkout' => $checkout];
        $request['revision'] = hash('sha256', json_encode($request, JSON_THROW_ON_ERROR));
        $wire = json_encode($request, JSON_THROW_ON_ERROR) . "\n";
        $library = getenv('ZX_UCIR_LIB');
        if ($library && str_starts_with($library, '/')) {
            $ffi = $this->ffi ??= \FFI::cdef('char *transcend_eval(const char *plan, const char *request); void transcend_free(char *response);', $library);
            $result = $ffi->transcend_eval($this->raw, $wire);
            if ($result === null || \FFI::isNull($result)) {
                throw new \RuntimeException('Native evaluation failed');
            }
            try {
                $answer = json_decode(\FFI::string($result), true, flags: JSON_THROW_ON_ERROR);
            } finally {
                $ffi->transcend_free($result);
            }
        } elseif ($socket && str_starts_with($socket, '/')) {
            $fp = @stream_socket_client('unix://' . $socket, $errno, $err, 0.15);
            if (!$fp) {
                throw new \RuntimeException('Portable runtime unavailable');
            }
            try {
                stream_set_timeout($fp, 0, 250000);
                if (fwrite($fp, $wire) !== strlen($wire)) {
                    throw new \RuntimeException('Short write');
                }
                $raw = fgets($fp, 524289);
                if (!$raw || !str_ends_with($raw, "\n")) {
                    throw new \RuntimeException('Incomplete response');
                }
                $answer = json_decode($raw, true, flags: JSON_THROW_ON_ERROR);
            } finally {
                fclose($fp);
            }
        } else {
            throw new \RuntimeException('Configure a private socket or a trusted native library');
        }
        if (($answer['plan'] ?? null) !== $this->digest || ($answer['tenant'] ?? null) !== $this->tenant
            || ($answer['revision'] ?? null) !== $request['revision'] || ($answer['errors'] ?? null) !== []
            || !is_array($answer['proposals'] ?? null) || !is_array($answer['order_fields'] ?? null)) {
            throw new \RuntimeException('Portable decision rejected');
        }
        $seen = [];
        foreach ($answer['proposals'] as $line) {
            $id = $line['id'] ?? '';
            $rule = $this->rules[$id] ?? [];
            $cap = $rule['emit'] ?? [];
            $ok = match ($cap['op'] ?? '') {
                'wasm_fee', 'fee' => $line['op'] === 'fee' && $line['tax'] === $cap['tax'] && is_int($line['net'])
                    && $line['net'] > 0 && ($cap['op'] === 'fee' ? $line['net'] === $cap['net'] : $line['net'] <= $cap['cap']),
                'discount' => $line['op'] === 'discount' && $line['bps'] === $cap['bps'] && is_array($line['items'])
                    && $line['items'] === array_values(array_map(static fn ($i) => $i['id'],
                        array_filter($items, static fn ($i) => !$cap['exclude_topsellers'] || !$i['topseller']))),
                default => false,
            };
            if (!$ok || isset($seen[$id]) || $line['owner'] !== $rule['owner'] || $line['label'] !== $cap['label']) {
                throw new \RuntimeException('Unauthorized proposal');
            }
            $seen[$id] = true;
        }
        $allowed = [];
        foreach ($this->rules as $rule) {
            if ($rule['emit']['op'] === 'date') {
                $allowed[$rule['emit']['key']] = true;
            }
        }
        foreach ($answer['order_fields'] as $key => $date) {
            if (!isset($allowed[$key]) || $date !== ($checkout['fields']->$key ?? null)) {
                throw new \RuntimeException('Unexpected field');
            }
        }
        return $answer;
    }
}
