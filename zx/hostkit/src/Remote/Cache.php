<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Psr\Cache\CacheItemInterface;
use Symfony\Component\Cache\Adapter\FilesystemTagAwareAdapter;
use Symfony\Component\Cache\Adapter\TagAwareAdapterInterface;
use Symfony\Component\Cache\CacheItem;
use Symfony\Component\Cache\PruneableInterface;
use Symfony\Contracts\Cache\TagAwareCacheInterface;
use Symfony\Contracts\Service\ResetInterface;
use Zx\Host\Host;

/**
 * A cache pool of the shop (cache.object, cache.app, cache.rate_limiter, ...), kept by the host.
 *
 * It is on disk, not in memory: what a plugin puts into a pool it expects to find in the next request
 * (a captcha's used challenges, a token, a rate limit). And it is one pool per shop: a host serves
 * several shops, and a key means the same thing in each of them.
 *
 * It is the host's pool, not the shop's: what the shop's own code caches under the same name is not
 * in here, and clearing the shop's cache does not clear this.
 */
final class Cache implements TagAwareAdapterInterface, TagAwareCacheInterface, PruneableInterface, ResetInterface
{
    /** @var array<string, FilesystemTagAwareAdapter> shop -> pool */
    private array $pools = [];

    public function __construct(private readonly string $name = 'object')
    {
    }

    private function pool(): FilesystemTagAwareAdapter
    {
        $shop = Host::shopId() ?? '_none';
        $key = (string) preg_replace('/[^A-Za-z0-9_-]/', '_', $shop);

        return $this->pools[$key] ??= new FilesystemTagAwareAdapter(
            (string) preg_replace('/[^-+_.A-Za-z0-9]/', '_', $this->name), 0, Host::var('cache/pools/' . $key)
        );
    }

    public function getItem(mixed $key): CacheItem
    {
        return $this->pool()->getItem($key);
    }

    public function getItems(array $keys = []): iterable
    {
        return $this->pool()->getItems($keys);
    }

    public function hasItem(string $key): bool
    {
        return $this->pool()->hasItem($key);
    }

    public function clear(string $prefix = ''): bool
    {
        return $this->pool()->clear($prefix);
    }

    public function deleteItem(string $key): bool
    {
        return $this->pool()->deleteItem($key);
    }

    public function deleteItems(array $keys): bool
    {
        return $this->pool()->deleteItems($keys);
    }

    public function save(CacheItemInterface $item): bool
    {
        return $this->pool()->save($item);
    }

    public function saveDeferred(CacheItemInterface $item): bool
    {
        return $this->pool()->saveDeferred($item);
    }

    public function commit(): bool
    {
        return $this->pool()->commit();
    }

    public function get(string $key, callable $callback, ?float $beta = null, ?array &$metadata = null): mixed
    {
        return $this->pool()->get($key, $callback, $beta, $metadata);
    }

    public function delete(string $key): bool
    {
        return $this->pool()->delete($key);
    }

    public function invalidateTags(array $tags): bool
    {
        return $this->pool()->invalidateTags($tags);
    }

    public function prune(): bool
    {
        return $this->pool()->prune();
    }

    public function reset(): void
    {
        foreach ($this->pools as $pool) {
            $pool->reset();
        }
    }
}
