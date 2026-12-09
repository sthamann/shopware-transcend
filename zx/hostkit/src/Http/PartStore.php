<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Zx\Host\Host;

/**
 * The trees the shop sent, by their hash, shared by every worker of the host and, on a shared volume or
 * a Redis, by every node that serves the same app.
 *
 * The shop sends a large tree once and then only its hash. Kept only in the worker that took it, a hash
 * is useless to the next request when another worker (or another node behind a load balancer) takes it:
 * the host answers `missing` and the shop sends again, one round more. Shared, any worker can go on
 * with any hash. A tree is content-addressed (its hash is the sha1 of its JSON), so a shared entry
 * never changes and no worker has to lock: the worst race writes the same bytes twice. Each entry is
 * sealed with an HMAC of the host's secret, so a store shared with others cannot hand a worker a tree
 * the shop never sent.
 *
 *   ZX_PARTS unset          the host's var/parts directory (all workers of one host)
 *   ZX_PARTS=/some/dir      a directory on a volume the nodes share
 *   ZX_PARTS=redis://h:p    a Redis the nodes share (entries expire after ZX_PARTS_TTL seconds)
 *   ZX_PARTS=off            per worker only, as before
 *
 * Each worker still keeps the trees it used last in memory; the shared store is asked on a miss only.
 * Losing an entry is harmless: the host answers `missing` and the shop sends the tree again.
 */
final class PartStore
{
    private const TTL = 3600;

    private static ?self $instance = null;

    private ?string $dir = null;

    private ?\Redis $redis = null;

    private string $secret = '';

    public int $hits = 0;

    public static function instance(): self
    {
        return self::$instance ??= new self((string) (getenv('ZX_PARTS') ?: ''));
    }

    /** For tests: another store from now on. */
    public static function use(?self $store): void
    {
        self::$instance = $store;
    }

    public function __construct(string $where)
    {
        try {
            $this->secret = 'zx-parts:' . Host::secret();
        } catch (\RuntimeException) {
            return; // no secret to seal entries with: per worker only
        }
        if ($where === 'off') {
            return;
        }
        if (str_starts_with($where, 'redis://') && class_exists(\Redis::class)) {
            $url = parse_url($where) ?: [];
            try {
                $this->redis = new \Redis();
                $this->redis->connect((string) ($url['host'] ?? '127.0.0.1'), (int) ($url['port'] ?? 6379), 0.5);
                $this->redis->setOption(\Redis::OPT_PREFIX, 'zx:part:');
            } catch (\Throwable $e) {
                fwrite(\STDERR, 'zx host: no Redis for parts at ' . $where . ' (' . $e->getMessage() . "), per worker only\n");
                $this->redis = null;
            }

            return;
        }
        $this->dir = $where !== '' ? rtrim($where, '/') : Host::var('parts');
    }

    public function shared(): bool
    {
        return $this->dir !== null || $this->redis !== null;
    }

    public function get(string $hash): mixed
    {
        if (!self::valid($hash)) {
            return null;
        }
        try {
            $raw = $this->redis !== null ? $this->redis->get($hash) : ($this->dir !== null ? @file_get_contents($this->file($hash)) : false);
        } catch (\Throwable) {
            return null;
        }
        if (!\is_string($raw) || \strlen($raw) <= 32) {
            return null;
        }
        $body = substr($raw, 32);
        if (!hash_equals(substr($raw, 0, 32), $this->seal($hash, $body))) {
            return null;
        }
        $tree = \function_exists('igbinary_unserialize') ? @igbinary_unserialize($body) : @unserialize($body, ['allowed_classes' => false]);
        if ($tree === false && $body !== self::encode(false)) {
            return null;
        }
        ++$this->hits;

        return $tree;
    }

    public function put(string $hash, mixed $tree): void
    {
        if (!self::valid($hash) || ($this->dir === null && $this->redis === null)) {
            return;
        }
        try {
            $body = self::encode($tree);
            $raw = $this->seal($hash, $body) . $body;
            if ($this->redis !== null) {
                $this->redis->set($hash, $raw, ['nx', 'ex' => (int) (getenv('ZX_PARTS_TTL') ?: self::TTL)]);

                return;
            }
            $file = $this->file($hash);
            if (is_file($file)) {
                return;
            }
            $dir = \dirname($file);
            if (!is_dir($dir)) {
                @mkdir($dir, 0o770, true);
            }
            $tmp = $file . '.' . getmypid() . '.tmp';
            if (@file_put_contents($tmp, $raw) !== false) {
                @rename($tmp, $file);
            }
            if (mt_rand(0, 499) === 0) {
                $this->sweep();
            }
        } catch (\Throwable) {
            // a store that cannot take it: the worker's own memory still has it
        }
    }

    private static function encode(mixed $tree): string
    {
        return \function_exists('igbinary_serialize') ? (string) igbinary_serialize($tree) : serialize($tree);
    }

    private function seal(string $hash, string $body): string
    {
        return hash_hmac('sha256', $hash . "\0" . $body, $this->secret, true);
    }

    /** Entries not written for a while go: the shop sends them again when it needs them. */
    public function sweep(): int
    {
        if ($this->dir === null || !is_dir($this->dir)) {
            return 0;
        }
        $before = time() - (int) (getenv('ZX_PARTS_TTL') ?: self::TTL);
        $gone = 0;
        foreach (glob($this->dir . '/*/*.part') ?: [] as $file) {
            if (@filemtime($file) < $before && @unlink($file)) {
                ++$gone;
            }
        }

        return $gone;
    }

    private function file(string $hash): string
    {
        return $this->dir . '/' . substr($hash, 0, 2) . '/' . $hash . '.part';
    }

    private static function valid(string $hash): bool
    {
        return \strlen($hash) === 40 && ctype_xdigit($hash);
    }
}
