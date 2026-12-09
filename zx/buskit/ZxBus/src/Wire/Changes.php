<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Symfony\Component\HttpFoundation\Request;

/**
 * What code changed in an object graph, as operations on places, and applying them to the original.
 *
 * diff() runs where the code ran: it compares the objects afterwards with the tree they were built
 * from. An operation is {"p": path, "s": value} (set) or {"p": path, "u": true} (unset). A value
 * names objects the other side has as {"rp": path}: an object that moved, or that is now also held at
 * a second place, stays the same object there.
 *
 * apply() runs where the originals are: every value is built first (by the receiver's Policy) and
 * every place is checked; only then is anything changed.
 */
final class Changes
{
    private const ABSENT = "\0absent";

    /** @var array<int, array<string, mixed>> wire id -> object node of the trees before */
    private array $nodes = [];

    /** @var array<int, list<int|string>> wire id -> path */
    private array $idPaths = [];

    /** @var array<int, true> */
    private array $visited = [];

    /** @var list<array{p: list<int|string>, s?: mixed, u?: true}> */
    private array $ops = [];

    /** @var array<int, array{0: object, 1: list<int|string>}> */
    private array $pending = [];

    /**
     * @param array<int, list<int|string>> $known spl_object_id -> path, for every object the other side has
     */
    private function __construct(private readonly array $known, private readonly ?\Closure $foreign)
    {
    }

    /**
     * @param array<string, mixed> $before trees, by root
     * @param array<string, mixed> $after the objects now, by root
     * @param array<int, list<int|string>> $known spl_object_id -> path (Rebuild::paths, Tree::paths)
     * @param array<string, mixed> $read the trees of the roots that were only read, numbered with the others
     *
     * @return list<array{p: list<int|string>, s?: mixed, u?: true}>
     */
    public static function diff(array $before, array $after, array $known, ?\Closure $foreign = null, array $read = []): array
    {
        $d = new self($known, $foreign);
        foreach ($read + $before as $root => $tree) {
            $d->index($tree, [$root]);
        }
        foreach ($after as $root => $value) {
            $d->walk(\array_key_exists($root, $before) ? $before[$root] : self::ABSENT, $value, [$root]);
        }
        while ($d->pending !== []) {
            $id = array_key_first($d->pending);
            [$object, $path] = $d->pending[$id];
            unset($d->pending[$id]);
            if (!isset($d->visited[$id])) {
                $d->walk($d->nodes[$id], $object, $path);
            }
        }

        return $d->ops;
    }

    /** @param list<int|string> $path */
    private function index(mixed $node, array $path): void
    {
        if (!\is_array($node)) {
            return;
        }
        if (isset($node['l']) || isset($node['a'])) {
            foreach ((array) ($node['l'] ?? $node['a']) as $k => $v) {
                if (\is_array($v)) {
                    $this->index($v, [...$path, $k]);
                }
            }

            return;
        }
        if (isset($node['id'])) {
            $this->nodes[(int) $node['id']] = $node;
            $this->idPaths[(int) $node['id']] = $path;
        }
        foreach ((array) ($node['p'] ?? []) as $k => $v) {
            if (\is_array($v)) {
                $this->index($v, [...$path, (string) $k]);
            }
        }
        if (isset($node['q']['a'])) {
            foreach ((array) $node['q']['a'] as $k => $v) {
                $this->index($v, [...$path, 'attributes', $k]);
            }
        }
    }

    /** @param list<int|string> $path */
    private function walk(mixed $before, mixed $value, array $path): void
    {
        if (\is_array($before) && isset($before['x'])) {
            return; // a service or handle: it did not cross, so the other side's stays as it is
        }
        if (\is_object($value) && !$value instanceof \UnitEnum) {
            $this->object($before, $value, $path);

            return;
        }
        if (\is_array($value)) {
            if (!\is_array($before) || !(\array_key_exists('l', $before) || \array_key_exists('a', $before))) {
                $this->set($path, $value);

                return;
            }
            $old = (array) ($before['l'] ?? $before['a']);
            $common = array_values(array_intersect(array_keys($value), array_keys($old)));
            if ($common !== array_values(array_intersect(array_keys($old), array_keys($value)))) {
                $this->set($path, $value); // the order changed: the array as a whole

                return;
            }
            foreach ($value as $k => $v) {
                $o = \array_key_exists($k, $old) ? $old[$k] : self::ABSENT;
                if (!self::same($o, $v)) {
                    $this->walk($o, $v, [...$path, $k]);
                }
            }
            foreach ($old as $k => $o) {
                if (!\array_key_exists($k, $value) && !(\is_array($o) && isset($o['x']))) {
                    $this->ops[] = ['p' => [...$path, $k], 'u' => true];
                }
            }

            return;
        }
        if ($before === self::ABSENT || (new Tree())->node($value, $path) !== $before) {
            $this->set($path, $value);
        }
    }

    /** @param list<int|string> $path */
    private function object(mixed $before, object $value, array $path): void
    {
        $oid = spl_object_id($value);
        if (\is_array($before) && isset($before['r'])) {
            if (($this->known[$oid] ?? null) === ($this->idPaths[(int) $before['r']] ?? false)) {
                return; // the same shared object as before; its content is compared where it lives
            }
            $this->set($path, $value);

            return;
        }
        if (isset($this->known[$oid])) {
            $home = $this->known[$oid];
            if ($home !== $path) {
                $this->set($path, $value); // written as {"rp": home}
                foreach ($this->idPaths as $id => $p) {
                    if ($p === $home) {
                        $this->pending[$id] = [$value, $home];
                        break;
                    }
                }

                return;
            }
            $id = \is_array($before) && isset($before['id']) ? (int) $before['id'] : null;
            if ($id !== null) {
                $this->visited[$id] = true;
            }
            if (Classes::untouched($value)) {
                return; // a ghost nobody read: as it came
            }
            if ($value instanceof \Symfony\Component\HttpFoundation\Response && \is_array($before) && isset($before['h'])) {
                // a response crosses as what it says (status, headers, cookies, content): compared with
                // what it said when it was rebuilt here, and sent whole when that changed
                $now = self::said($value, $path);
                if ($now !== (self::$responses[$value] ?? $now)) {
                    $this->ops[] = ['p' => $path, 's' => (new Tree($this->foreign))->node($value, $path)];
                }

                return;
            }
            if ($value instanceof Request || $value instanceof EntityDefinition || Opaque::is($value)) {
                return; // not compared: changes to these do not cross
            }
            if ($value instanceof \DateTimeInterface) {
                $now = (new Tree())->node($value, $path);
                $then = (array) $before;
                unset($now['id'], $then['id']);
                if ($now != $then) {
                    $this->set($path, $value);
                }

                return;
            }
            $class = $value instanceof Foreign ? $value->zxClass() : Classes::name($value);
            if (!\is_array($before) || ($before['o'] ?? null) !== $class) {
                $this->set($path, $value);

                return;
            }
            $old = (array) ($before['p'] ?? []);
            if ($value instanceof Foreign) {
                $props = $value->zxProperties();
            } else {
                // the initialized properties in one call, as Tree reads them
                $props = [];
                $map = Classes::mangled($class, $value instanceof \Throwable);
                foreach (get_mangled_object_vars($value) as $mangled => $v) {
                    if (isset($map[$mangled])) {
                        $props[$map[$mangled]] = $v;
                    }
                }
            }
            $seen = [];
            foreach ($props as $key => $v) {
                $key = (string) $key;
                $seen[$key] = true;
                $o = \array_key_exists($key, $old) ? $old[$key] : self::ABSENT;
                if (!self::same($o, $v)) {
                    $this->walk($o, $v, [...$path, $key]);
                }
            }
            foreach ($old as $key => $o) {
                if (!isset($seen[(string) $key]) && !(\is_array($o) && isset($o['x']))) {
                    $this->ops[] = ['p' => [...$path, (string) $key], 'u' => true];
                }
            }

            return;
        }
        $this->set($path, $value);
    }

    /**
     * A scalar that is what the tree said, without writing it as a tree again: the common case of a diff,
     * where nearly nothing changed. Anything else (objects, arrays, floats JSON cannot hold, bytes) is
     * left to walk().
     */
    private static function same(mixed $before, mixed $value): bool
    {
        if ($value === null || \is_bool($value) || \is_int($value) || \is_string($value)) {
            return $before === $value;
        }
        if (\is_float($value)) {
            return is_finite($value) && $before === $value;
        }

        return false;
    }

    /** @param list<int|string> $path */
    private function set(array $path, mixed $value): void
    {
        $this->ops[] = ['p' => $path, 's' => (new Tree($this->foreign, $this->known))->node($value, $path)];
    }

    /** @var \WeakMap<\Symfony\Component\HttpFoundation\Response, string>|null what each rebuilt response said */
    private static ?\WeakMap $responses = null;

    /** A response as it was rebuilt from the wire, before the plugin had it. @param list<int|string> $path */
    public static function rebuilt(\Symfony\Component\HttpFoundation\Response $response, array $path): void
    {
        self::$responses ??= new \WeakMap();
        self::$responses[$response] = self::said($response, $path);
    }

    /** @param list<int|string> $path */
    private static function said(\Symfony\Component\HttpFoundation\Response $response, array $path): string
    {
        self::$responses ??= new \WeakMap();
        $h = (new Tree())->node($response, $path)['h'] ?? [];
        ksort($h);

        return md5(serialize($h));
    }

    /**
     * Apply operations to the originals.
     *
     * @param array<string, mixed> $roots by name; arrays are changed in place
     * @param list<array<string, mixed>> $ops
     * @param \Closure(): Policy $policy
     */
    public static function apply(array &$roots, array $ops, Policy $policy): void
    {
        $resolve = static function (array $path) use (&$roots): mixed {
            return self::at($roots, $path);
        };
        $planned = [];
        foreach ($ops as $op) {
            $path = array_values((array) $op['p']);
            if (\count($path) < 2 || !\array_key_exists($path[0], $roots)) {
                throw WireError::at($path, 'not a place inside the objects sent');
            }
            self::at($roots, \array_slice($path, 0, -1)); // the parent must exist
            $planned[] = [$path, !empty($op['u']), empty($op['u']) ? (new Rebuild($policy, $resolve))->value($op['s'] ?? null, $path) : null];
        }
        foreach ($planned as [$path, $unset, $value]) {
            self::put($roots[$path[0]], \array_slice($path, 1), $unset, $value instanceof Missing ? null : $value, $path);
        }
    }

    /** The value at a place. @param list<int|string> $path */
    public static function at(array $roots, array $path): mixed
    {
        $at = $roots;
        foreach ($path as $i => $step) {
            if (\is_array($at)) {
                if (!\array_key_exists($step, $at)) {
                    throw WireError::at(\array_slice($path, 0, $i + 1), 'no such key');
                }
                $at = $at[$step];
            } elseif ($at instanceof Foreign && !Classes::property($at, (string) $step)) {
                $at = $at->zxProperties()[(string) $step] ?? throw WireError::at(\array_slice($path, 0, $i + 1), 'no such property');
            } elseif (\is_object($at)) {
                Classes::touch($at);
                $p = Classes::property($at, (string) $step) ?? throw WireError::at(\array_slice($path, 0, $i + 1), 'no such property of ' . $at::class);
                if (!$p->isInitialized($at)) {
                    throw WireError::at(\array_slice($path, 0, $i + 1), 'not initialized');
                }
                $at = $p->getValue($at);
            } else {
                throw WireError::at(\array_slice($path, 0, $i + 1), 'neither object nor array');
            }
        }

        return $at;
    }

    /**
     * The response the shop made, changed by the plugin: changed where it is, so that it stays of its class
     * and keeps what does not cross (its charset, the protocol version, ...). False when the two are not
     * that (a redirect replaces; a streamed or file response is not changed in place).
     */
    private static function merge(mixed $old, mixed $value): bool
    {
        if (!$value instanceof \Symfony\Component\HttpFoundation\Response || !$old instanceof \Symfony\Component\HttpFoundation\Response || $old === $value
            || $value instanceof \Symfony\Component\HttpFoundation\RedirectResponse
            || $old instanceof \Symfony\Component\HttpFoundation\StreamedResponse || $old instanceof \Symfony\Component\HttpFoundation\BinaryFileResponse) {
            return false;
        }
        $old->setStatusCode($value->getStatusCode());
        $old->headers->replace($value->headers->allPreserveCaseWithoutCookies());
        foreach ($old->headers->getCookies() as $cookie) {
            $old->headers->removeCookie($cookie->getName(), $cookie->getPath(), $cookie->getDomain());
        }
        foreach ($value->headers->getCookies() as $cookie) {
            $old->headers->setCookie($cookie);
        }
        if (!$old instanceof \Shopware\Core\System\SalesChannel\StoreApiResponse) {
            $old->setContent($value->getContent());
        }

        return true;
    }

    /** @param list<int|string> $steps @param list<int|string> $full */
    private static function put(mixed &$at, array $steps, bool $unset, mixed $value, array $full): void
    {
        $step = array_shift($steps);
        $last = $steps === [];
        if (\is_array($at)) {
            if ($last) {
                if ($unset) {
                    unset($at[$step]);
                } elseif (!self::merge($at[$step] ?? null, $value)) {
                    $at[$step] = $value;
                }

                return;
            }
            if (!\array_key_exists($step, $at)) {
                throw WireError::at($full, 'no such key on the way');
            }
            self::put($at[$step], $steps, $unset, $value, $full);

            return;
        }
        if (!\is_object($at)) {
            throw WireError::at($full, 'neither object nor array on the way');
        }
        $key = (string) $step;
        Classes::touch($at);
        if ($at instanceof Foreign && !Classes::property($at, $key)) {
            if ($last) {
                $at->zxSet($key, $unset ? null : $value);

                return;
            }
            $inner = $at->zxProperties()[$key] ?? null;
            self::put($inner, $steps, $unset, $value, $full);
            $at->zxSet($key, $inner);

            return;
        }
        if ($last && !$unset && ($p = Classes::property($at, $key)) !== null && $p->isInitialized($at) && self::merge($p->getValue($at), $value)) {
            return;
        }
        if ($last) {
            try {
                $unset ? Classes::erase($at, $key) : Classes::assign($at, $key, $value);
            } catch (\Error $e) {
                throw WireError::at($full, $e->getMessage());
            }

            return;
        }
        $p = Classes::property($at, $key) ?? throw WireError::at($full, 'no such property of ' . $at::class);
        $inner = $p->getValue($at);
        self::put($inner, $steps, $unset, $value, $full);
        if (\is_array($inner)) {
            try {
                Classes::assign($at, $key, $inner);
            } catch (\Error $e) {
                throw WireError::at($full, $e->getMessage());
            }
        }
    }
}
