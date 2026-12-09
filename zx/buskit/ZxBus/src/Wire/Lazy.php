<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/**
 * Only what the plugin reads crosses.
 *
 * The shop writes the whole tree of what a hook gets (Tree), but sends a view of it: an object whose
 * subtree is large goes as a ghost, {"g": class, "id": n}, a name and a number. The host builds a lazy
 * object for it; the moment the plugin's code touches it, the host asks for that node (a need of kind
 * `node`), and the shop sends it, one level deep: its own large children are ghosts again. Siblings
 * at the same kind of place come along (a listener that reads one product of a list reads them all),
 * and the places a hook asked for are learned, so that the next call sends them at once.
 *
 *   view   the roots, with ghosts for large objects outside the places wanted
 *   expand the node of a ghost, one level deep
 *   fill   (host) ghosts replaced by the nodes the shop sent, before anything is built
 *
 * Numbering is the full tree's: a ghost keeps its object's id, so references to it stay what they
 * were. Where an object's first place was left out, its definition moves to the first place the view
 * reaches it; the receiver resolves references in any order (Rebuild).
 */
final class Lazy
{
    /** An object whose subtree is smaller than this (bytes, about) goes whole. */
    public const SMALL = 2048;

    /** @var array<int, array{0: array<string, mixed>, 1: list<int|string>}> id -> defining node, path */
    private array $defs = [];

    /** @var array<int, int> id -> size of its subtree, about */
    private array $size = [];

    /** @var array<int, true> ids the receiver has, whole or as a ghost */
    private array $defined = [];

    /** @var array<int, list<int|string>> ids sent as ghosts and not expanded yet -> their place */
    private array $ghosts = [];

    /** @var array<string, true> */
    private array $visiting = [];

    /**
     * @param array<string, mixed> $full trees by root, numbered together, in the order they are sent
     * @param list<list<string>> $wanted places (patterns, see pattern()) to send whole, with the way to them
     * @param \Closure(string): bool $ghostable classes the receiver can build lazily
     */
    public function __construct(private readonly array $full, private array $wanted, private readonly \Closure $ghostable)
    {
        foreach ($full as $name => $tree) {
            $this->measure($tree, [$name]);
        }
    }

    /** @return array<string, mixed> the view of every root */
    public function view(): array
    {
        $out = [];
        foreach ($this->full as $name => $tree) {
            $out[$name] = $this->emit($tree, [$name]);
        }

        return $out;
    }

    /** @return array<int, list<int|string>> ghosts not expanded yet, by id */
    public function ghosts(): array
    {
        return $this->ghosts;
    }

    /**
     * The nodes of these ghosts, one level deep, with the ghosts at places of the same pattern.
     *
     * @param list<int> $ids
     *
     * @return array{0: array<int, mixed>, 1: list<list<string>>} nodes by id, the patterns they were wanted at
     */
    public function expand(array $ids): array
    {
        $patterns = [];
        foreach ($ids as $id) {
            if (isset($this->ghosts[$id])) {
                $patterns[implode("\0", self::pattern($this->ghosts[$id]))] = self::pattern($this->ghosts[$id]);
            }
        }
        $nodes = [];
        foreach ($this->ghosts as $id => $path) {
            foreach ($patterns as $pattern) {
                if (self::matches($path, $pattern)) {
                    $nodes[$id] = $path;
                    break;
                }
            }
        }
        foreach ($ids as $id) {
            if (!isset($nodes[$id]) && isset($this->defs[$id]) && !isset($this->ghosts[$id])) {
                // asked for again (an earlier answer was lost): the same node once more
                $nodes[$id] = $this->defs[$id][1];
            }
        }
        $out = [];
        foreach ($nodes as $id => $path) {
            unset($this->ghosts[$id]);
            [$node] = $this->defs[$id];
            $out[$id] = $this->whole($node, $path);
        }
        foreach ($patterns as $pattern) {
            $this->wanted[] = $pattern;
        }

        return [$out, array_values($patterns)];
    }

    /** A place with list positions and ids as wildcards: the same place in the next call, or for a sibling. @param list<int|string> $path @return list<string> */
    public static function pattern(array $path): array
    {
        return array_map(static fn ($s) => \is_int($s) || preg_match('/^[0-9a-f]{32}$/', (string) $s) ? '*' : (string) $s, $path);
    }

    /** @param list<int|string> $path @param list<string> $pattern */
    private static function matches(array $path, array $pattern): bool
    {
        if (\count($path) !== \count($pattern)) {
            return false;
        }
        foreach ($pattern as $i => $p) {
            if ($p !== '*' && $p !== (string) $path[$i]) {
                return false;
            }
        }

        return true;
    }

    /** On the way to a wanted place, or at one. @param list<int|string> $path */
    private function isWanted(array $path): bool
    {
        $n = \count($path);
        foreach ($this->wanted as $pattern) {
            if (\count($pattern) >= $n && self::matches($path, \array_slice($pattern, 0, $n))) {
                return true;
            }
        }

        return false;
    }

    /** @param list<int|string> $path */
    private function measure(mixed $node, array $path): int
    {
        if (!\is_array($node)) {
            return \is_string($node) ? \strlen($node) + 3 : 8;
        }
        if (isset($node['l']) || isset($node['a']) || \array_key_exists('l', $node) || \array_key_exists('a', $node)) {
            $n = 8;
            foreach ((array) ($node['l'] ?? $node['a']) as $k => $v) {
                $n += \strlen((string) $k) + 4 + $this->measure($v, [...$path, $k]);
            }

            return $n;
        }
        if (isset($node['r'])) {
            return 12;
        }
        $id = isset($node['id']) ? (int) $node['id'] : null;
        if ($id !== null && !isset($this->defs[$id])) {
            $this->defs[$id] = [$node, $path];
        }
        $n = 24 + \strlen((string) ($node['o'] ?? ''));
        foreach ((array) ($node['p'] ?? []) as $k => $v) {
            $n += \strlen((string) $k) + 4 + $this->measure($v, [...$path, (string) $k]);
        }
        if (isset($node['q'])) {
            $n += 400;
            foreach ((array) ($node['q']['a'] ?? []) as $k => $v) {
                $n += $this->measure($v, [...$path, 'attributes', $k]);
            }
        }
        if ($id !== null) {
            $this->size[$id] = $n;
        }

        return $n;
    }

    /** @param list<int|string> $path */
    private function emit(mixed $node, array $path): mixed
    {
        if (!\is_array($node)) {
            return $node;
        }
        if (\array_key_exists('l', $node) || \array_key_exists('a', $node)) {
            $k = \array_key_exists('l', $node) ? 'l' : 'a';
            $out = [];
            foreach ((array) $node[$k] as $key => $v) {
                $out[$key] = $this->emit($v, [...$path, $key]);
            }

            return [$k => $out];
        }
        if (isset($node['r'])) {
            $id = (int) $node['r'];
            if (isset($this->defined[$id]) || !isset($this->defs[$id])) {
                return $node;
            }

            return $this->define($this->defs[$id][0], $path);
        }
        if (!isset($node['id'])) {
            return $node;
        }
        if (isset($this->defined[(int) $node['id']])) {
            return ['r' => (int) $node['id']];
        }

        return $this->define($node, $path);
    }

    /** The first place the receiver meets an object. @param list<int|string> $path */
    private function define(array $node, array $path): mixed
    {
        $id = (int) $node['id'];
        $this->defined[$id] = true;
        if (isset($node['o']) && \count($path) > 1 && ($this->size[$id] ?? 0) > self::SMALL
            && ($node['j'] ?? null) === null && !$this->isWanted($path) && ($this->ghostable)((string) $node['o'])) {
            $this->ghosts[$id] = $path;

            return ['g' => $node['o'], 'id' => $id];
        }

        return $this->whole($node, $path);
    }

    /** A node with its children in the view. @param list<int|string> $path */
    private function whole(array $node, array $path): array
    {
        if (isset($node['p'])) {
            $props = [];
            foreach ((array) $node['p'] as $k => $v) {
                $props[$k] = $this->emit($v, [...$path, (string) $k]);
            }
            $node['p'] = $props;
        }
        if (isset($node['q']['a'])) {
            $attributes = [];
            foreach ((array) $node['q']['a'] as $k => $v) {
                $attributes[$k] = $this->emit($v, [...$path, 'attributes', $k]);
            }
            $node['q']['a'] = $attributes;
        }

        return $node;
    }

    /**
     * (Host) The trees with every ghost whose node the shop sent replaced by that node.
     *
     * @param array<string, mixed> $trees
     * @param array<int|string, mixed> $nodes by id
     *
     * @return array<string, mixed>
     */
    public static function fill(array $trees, array $nodes): array
    {
        if ($nodes === []) {
            return $trees;
        }
        $fill = static function (mixed $node) use (&$fill, $nodes): mixed {
            if (!\is_array($node)) {
                return $node;
            }
            if (isset($node['g'], $node['id']) && \array_key_exists((string) $node['id'], $nodes)) {
                return $fill($nodes[(string) $node['id']]);
            }
            foreach (['l', 'a', 'p'] as $k) {
                if (isset($node[$k]) && \is_array($node[$k])) {
                    foreach ($node[$k] as $key => $v) {
                        $node[$k][$key] = $fill($v);
                    }
                }
            }
            if (isset($node['q']['a']) && \is_array($node['q']['a'])) {
                foreach ($node['q']['a'] as $key => $v) {
                    $node['q']['a'][$key] = $fill($v);
                }
            }

            return $node;
        };

        return array_map($fill, $trees);
    }
}
