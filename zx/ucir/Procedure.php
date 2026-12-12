<?php declare(strict_types=1);
// This generated bridge is private to one extension. No endpoints and no caller-supplied entry names.
namespace Transcend\Generated;

final class Module__ID__
{
    public const DIGEST = '__DIGEST__';
    public static int $returned = 0;
    public static int $fallback = 0;
    private static ?\FFI $ffi = null;
    private static ?string $code = null;
    private static string $hash;

    private static ?\FFI $control = null;
    private static ?array $plans = null;
    public static int $started = 0;
    public static int $steps = 0;
    public static int $closed = 0;

    private static function init(): void
    {
        if (self::$plans !== null) return;
        $payload = base64_decode('__CODE__', true);
        if (!hash_equals(self::DIGEST, hash('sha256', $payload))) throw new \RuntimeException('UCIR digest mismatch');
        $meta = json_decode($payload, true, flags: JSON_THROW_ON_ERROR);
        self::$code = $meta['module'];
        self::$hash = hash('sha256', self::$code);
        self::$plans = $meta['flows'];
    }

    public static function begin(string $key): int
    {
        try {
            $lib = getenv('ZX_UCIR_LIB');
            if (!$lib || !str_starts_with($lib, '/')) return 0;
            self::init();
            if (!isset(self::$plans[$key])) return 0;
            self::$control ??= \FFI::cdef('long long transcend_flow_begin(const char *);
                int transcend_flow_step(long long, int); void transcend_flow_close(long long);', $lib);
            $frame = self::$control->transcend_flow_begin(self::$plans[$key]);
            if ($frame) ++self::$started;
            return $frame;
        } catch (\Throwable) {
            // No host instruction has executed yet.
            return 0;
        }
    }

    public static function step(int $frame, int $reply): int
    {
        $pc = self::$control->transcend_flow_step($frame, $reply);
        if ($pc < 0) throw new \RuntimeException('UCIR control flow stopped');
        if ($pc) ++self::$steps;
        return $pc;
    }

    public static function close(int $frame): void
    {
        self::$control->transcend_flow_close($frame);
        ++self::$closed;
    }

    private static function plain(mixed $v, int &$left, int $depth = 0): bool
    {
        if ($depth > 20 || --$left < 0) return false;
        if (is_array($v)) {
            foreach ($v as $item) {
                if (!self::plain($item, $left, $depth + 1)) return false;
            }
            return true;
        }
        return $v === null || is_bool($v) || is_int($v) || is_string($v);
    }

    public static function invoke(string $entry, array $args, array $properties, array $names): ?array
    {
        try {
            $state = [];
            foreach ($names as $key) {
                if (!array_key_exists($key, $properties)) return null;
                $state[$key] = $properties[$key];
            }
            if ($names) $args['this'] = $state;
            $left = 16000;
            if (!self::plain($args, $left)) return null;
            $lib = getenv('ZX_UCIR_LIB');
            if (!$lib || !str_starts_with($lib, '/')) return null;
            self::init();
            $code = self::$code;
            if (self::$ffi === null) {
                self::$ffi = \FFI::cdef('char *transcend_invoke_pinned(const char *, const char *, const char *); void transcend_free(char *);', $lib);
            }
            $wire = json_encode(['entry'=>$entry,'args'=>(object)$args], JSON_THROW_ON_ERROR);
            $result = self::$ffi->transcend_invoke_pinned(self::$hash, $code, $wire);
            if ($result === null || \FFI::isNull($result)) return null;
            try {
                $reply = json_decode(\FFI::string($result), true, flags: JSON_THROW_ON_ERROR);
            } finally {
                self::$ffi->transcend_free($result);
            }
            if (($reply['status'] ?? '') === 'returned') {
                self::$returned++;
                return [$reply['value']];
            }
        } catch (\Throwable) {
            // A pure procedure may be replayed in the source language.
        }
        self::$fallback++;
        return null;
    }
    public static int $operations = 0;
    public static int $completed = 0;

    // The local callback is generated in the original class scope. No shop
    // object, credential, service result or arbitrary callback crosses the ABI.
    public static function drive(string $entry, array $params, array $slots, \Closure $dispatch): ?array
    {
        $started = false;
        try {
            $lib = getenv('ZX_UCIR_LIB');
            if (!$lib || !str_starts_with($lib, '/')) return null;
            self::init();
            self::$ffi ??= \FFI::cdef('char *transcend_invoke_pinned(const char *, const char *, const char *); void transcend_free(char *);', $lib);
            $args = [];
            foreach ($params as $name => $v) {
                $args[$name] = count($slots);
                $slots[] = $v;
            }
            $answers = [];
            for ($step = 0; $step <= 24; ++$step) {
                $wire = json_encode(['entry'=>$entry,'args'=>(object)$args,'answers'=>$answers], JSON_THROW_ON_ERROR);
                $ptr = self::$ffi->transcend_invoke_pinned(self::$hash, self::$code, $wire);
                if ($ptr === null || \FFI::isNull($ptr)) throw new \RuntimeException('UCIR transport stopped');
                try {
                    $reply = json_decode(\FFI::string($ptr), true, flags: JSON_THROW_ON_ERROR);
                } finally {
                    self::$ffi->transcend_free($ptr);
                }
                if ($reply['status'] === 'returned') {
                    $index = $reply['value'];
                    if ($index !== null && (!is_int($index) || !array_key_exists($index, $slots))) {
                        throw new \RuntimeException('Unknown UCIR result');
                    }
                    ++self::$completed;
                    return [$index === null ? null : $slots[$index]];
                }
                if ($reply['status'] !== 'import' || $step === 24 || $reply['call']['seq'] !== $step) {
                    throw new \RuntimeException('UCIR call stopped');
                }
                $call = $reply['call'];
                $values = [];
                foreach ($call['args'] as $index) {
                    if (!is_int($index) || !array_key_exists($index, $slots)) {
                        throw new \RuntimeException('Unknown UCIR argument');
                    }
                    $values[] = $slots[$index];
                }
                $started = true;
                ++self::$operations;
                $response = $dispatch($call['symbol'], $values);
                if (str_starts_with($call['symbol'], 'test')) {
                    $answer = (bool)$response;
                } else {
                    $answer = count($slots);
                    $slots[] = $response;
                }
                $answers[] = ['call'=>$call,'result'=>$answer];
            }
            throw new \RuntimeException('UCIR call limit');
        } catch (\Throwable $error) {
            if ($started) throw $error;
            ++self::$fallback;
            return null;
        }
    }

}
