<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Symfony\Component\HttpFoundation\Request;

/**
 * Objects from a tree (see Tree). What may be built is the Policy's decision. Remembers where each
 * object it built sits (`paths`), so that a diff of those objects afterwards can name places the
 * sender knows.
 */
final class Rebuild
{
    /** @var array<int, object> wire id -> object */
    private array $objects = [];

    /** @var array<int, list<int|string>> spl_object_id -> path */
    public array $paths = [];

    /** @var list<object> */
    private array $hold = [];

    /** @var array<int, array{0: array<string, mixed>, 1: list<int|string>}> wire id -> defining node, for references met before it */
    private array $index = [];

    /**
     * @param \Closure(list<int|string>): mixed|null $resolve finds an object the receiver has ({"rp": path})
     * @param \Closure(string, int, list<int|string>): object|null $ghost builds a lazy object for {"g": class, "id": n}
     */
    public function __construct(private readonly Policy $policy, private readonly ?\Closure $resolve = null, private readonly ?\Closure $ghost = null)
    {
    }

    /** @param list<int|string> $path */
    public function value(mixed $node, array $path): mixed
    {
        if (!\is_array($node)) {
            return $node;
        }
        if (\array_key_exists('l', $node) || \array_key_exists('a', $node)) {
            $out = [];
            foreach ((array) ($node['l'] ?? $node['a']) as $k => $v) {
                if (!\is_array($v)) {
                    $out[$k] = $v;
                    continue;
                }
                $value = $this->value($v, [...$path, $k]);
                $out[$k] = $value instanceof Missing ? null : $value;
            }

            return $out;
        }
        if (isset($node['r'])) {
            $id = (int) $node['r'];
            if (!isset($this->objects[$id])) {
                if (!isset($this->index[$id]) && !$this->indexed) {
                    // rare (a view moved an object's definition behind a reference to it): the trees are indexed once
                    $this->indexed = true;
                    foreach ($this->roots as $name => $root) {
                        $this->indexDefinitions($root, [$name]);
                    }
                }
                if (!isset($this->index[$id])) {
                    throw WireError::at($path, 'reference to an object not yet seen: ' . $id);
                }
                // its definition comes later in the trees (a view moved it): built now, met there again
                $this->value($this->index[$id][0], $this->index[$id][1]);
            }

            return $this->objects[$id];
        }
        if (isset($node['id']) && isset($this->objects[(int) $node['id']])) {
            return $this->objects[(int) $node['id']];
        }
        if (isset($node['g'])) {
            if ($this->ghost === null) {
                throw WireError::at($path, 'an object that was not sent: ' . $node['g']);
            }
            $class = $this->policy->build((string) $node['g'], [], $path);

            return $this->keep($node, ($this->ghost)($class, (int) $node['id'], $path), $path);
        }
        if (isset($node['rp'])) {
            if ($this->resolve === null) {
                throw WireError::at($path, 'a reference to the receiver\'s objects where none are known');
            }

            return ($this->resolve)((array) $node['rp']);
        }
        if (isset($node['f'])) {
            return ['NAN' => \NAN, 'INF' => \INF, '-INF' => -\INF][$node['f']] ?? throw WireError::at($path, 'unknown float ' . $node['f']);
        }
        if (isset($node['b'])) {
            return base64_decode((string) $node['b'], true);
        }
        if (isset($node['e'])) {
            $class = (string) $node['e'];
            if (!enum_exists($class)) {
                throw WireError::at($path, 'unknown enum ' . $class);
            }

            return (new \ReflectionEnum($class))->getCase((string) $node['v'])->getValue();
        }
        if (isset($node['x'])) {
            return new Missing((string) $node['x']);
        }
        if (isset($node['t'])) {
            $class = (string) $node['t'];
            if (!is_a($class, \DateTimeInterface::class, true) || !class_exists($class)) {
                throw WireError::at($path, $class . ' is no date');
            }

            // the text carries the offset, which wins over a zone given alongside; the zone comes after
            $date = new $class((string) $node['v']);
            $zoned = $date->setTimezone(new \DateTimeZone((string) $node['z']));

            return $this->keep($node, $zoned instanceof \DateTimeInterface ? $zoned : $date, $path);
        }
        if (isset($node['d'])) {
            return $this->keep($node, $this->policy->definition((string) $node['d'], isset($node['c']) ? (string) $node['c'] : null) ?? new Missing('definition of ' . $node['d']), $path);
        }
        if (isset($node['q'])) {
            return $this->request($node, $path);
        }
        if (isset($node['h'])) {
            return $this->keep($node, $this->response((array) $node['h'], $path), $path);
        }
        if (isset($node['o'])) {
            return $this->object($node, $path);
        }
        throw WireError::at($path, 'not a value of the wire: ' . substr((string) json_encode($node), 0, 80));
    }

    /** @param list<int|string> $path */
    private function object(array $node, array $path): object
    {
        $named = (string) $node['o'];
        $class = $this->policy->build($named, (array) ($node['s'] ?? []), $path);
        $object = Classes::blank($class);
        $this->keep($node, $object, $path);
        $slots = Classes::slots($class);
        $foreign = $object instanceof Foreign;
        $byClass = $keys = [];
        foreach ((array) ($node['p'] ?? []) as $key => $v) {
            $key = (string) $key;
            $value = \is_array($v) ? $this->value($v, [...$path, $key]) : $v;
            if (isset($slots[$key]) && !($foreign && \in_array($key, Foreign::KEPT, true))) {
                [$declaring, $name, $internal, $nullable] = $slots[$key];
                if ($value instanceof Missing) {
                    if (!$nullable) {
                        continue;
                    }
                    $value = null;
                }
                if ($internal) {
                    Classes::assign($object, $key, $value); // a closure cannot take the scope of a class of PHP itself
                } else {
                    $byClass[$declaring][$name] = $value;
                    $keys[$declaring][$name] = $key;
                }
            } elseif ($foreign) {
                $object->zxSet($key, $value instanceof Missing ? null : $value);
            }
            // a property the receiver's class does not have (another version): left out
        }
        try {
            Classes::assignAll($object, $byClass);
        } catch (\TypeError $e) {
            // which one: written again one by one, for the place
            foreach ($byClass as $declaring => $values) {
                foreach ($values as $name => $value) {
                    try {
                        Classes::assign($object, $keys[$declaring][$name], $value);
                    } catch (\TypeError $inner) {
                        throw WireError::at([...$path, $name], $inner->getMessage());
                    }
                }
            }
            throw WireError::at($path, $e->getMessage());
        }
        if ($object instanceof Foreign) {
            $object->zxDescribe($named, $node['j'] ?? null);
        }

        return $object;
    }

    /** @param list<int|string> $path */
    /** @param array<string, mixed> $h @param list<int|string> $path */
    private function response(array $h, array $path): \Symfony\Component\HttpFoundation\Response
    {
        $status = (int) ($h['s'] ?? 200);
        $headers = (array) ($h['hd'] ?? []);
        $response = match ($h['k'] ?? 'plain') {
            'redirect' => new \Symfony\Component\HttpFoundation\RedirectResponse((string) ($h['u'] ?? '/'), $status, $headers),
            'store' => new \Shopware\Core\System\SalesChannel\StoreApiResponse($this->storeObject($h, $path)),
            'json' => \Symfony\Component\HttpFoundation\JsonResponse::fromJsonString((string) $this->value($h['c'] ?? '', [...$path, 'content']), $status, $headers),
            default => new \Symfony\Component\HttpFoundation\Response((string) $this->value($h['c'] ?? '', [...$path, 'content']), $status, $headers),
        };
        if (($h['k'] ?? '') === 'store') {
            $response->setStatusCode($status);
            foreach ($headers as $name => $values) {
                $response->headers->set((string) $name, $values);
            }
        }
        foreach ((array) ($h['ck'] ?? []) as $cookie) {
            $response->headers->setCookie(\Symfony\Component\HttpFoundation\Cookie::fromString((string) $cookie));
        }
        Changes::rebuilt($response, $path);

        return $response;
    }

    /** @param array<string, mixed> $h @param list<int|string> $path */
    private function storeObject(array $h, array $path): \Shopware\Core\Framework\Struct\Struct
    {
        $object = $this->value($h['o'] ?? null, [...$path, 'object']);
        if (!$object instanceof \Shopware\Core\Framework\Struct\Struct) {
            throw WireError::at($path, 'a Store API response without a struct');
        }

        return $object;
    }

    private function request(array $node, array $path): Request
    {
        $q = (array) $node['q'];
        $content = isset($q['b']) ? $this->value($q['b'], [...$path, 'content']) : null;
        $request = Request::create((string) $q['u'], (string) $q['m'], (array) $q['p'], (array) $q['c'], [], [], \is_string($content) ? $content : ''); // never null: that would read this process's own input
        $this->keep($node, $request, $path);
        $request->headers->replace((array) $q['h']);
        $request->query->replace((array) $q['g']);
        $attributes = [];
        foreach ((array) $q['a'] as $k => $v) {
            $value = $this->value($v, [...$path, 'attributes', $k]);
            if (!$value instanceof Missing) {
                $attributes[$k] = $value;
            }
        }
        $request->attributes->replace($attributes);

        return $request;
    }

    /** @param list<int|string> $path */
    private function keep(array $node, object $object, array $path): object
    {
        if (isset($node['id'])) {
            $this->objects[(int) $node['id']] = $object;
        }
        $this->paths[spl_object_id($object)] = $path;
        $this->hold[] = $object;

        return $object;
    }

    /** @var array<string, mixed> the trees roots() builds, for indexing them when a reference comes before its object */
    private array $roots = [];

    private bool $indexed = false;

    /** Several roots, built with one numbering. @param array<string, mixed> $roots @return array<string, mixed> */
    public function roots(array $roots): array
    {
        $this->roots = $roots;
        $this->indexed = false;
        $out = [];
        foreach ($roots as $name => $node) {
            $out[$name] = $this->value($node, [$name]);
        }

        return $out;
    }

    /** @param list<int|string> $path */
    private function indexDefinitions(mixed $node, array $path): void
    {
        if (!\is_array($node)) {
            return;
        }
        if (\array_key_exists('l', $node) || \array_key_exists('a', $node)) {
            foreach ((array) ($node['l'] ?? $node['a']) as $k => $v) {
                $this->indexDefinitions($v, [...$path, $k]);
            }

            return;
        }
        if (isset($node['id']) && !isset($node['r']) && !isset($this->index[(int) $node['id']])) {
            $this->index[(int) $node['id']] = [$node, $path];
        }
        foreach ((array) ($node['p'] ?? []) as $k => $v) {
            $this->indexDefinitions($v, [...$path, (string) $k]);
        }
        foreach ((array) ($node['q']['a'] ?? []) as $k => $v) {
            $this->indexDefinitions($v, [...$path, 'attributes', $k]);
        }
    }
}
