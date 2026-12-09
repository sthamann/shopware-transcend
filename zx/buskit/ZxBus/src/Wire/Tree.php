<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Symfony\Component\HttpFoundation\Request;

/**
 * An object graph as JSON data, exact enough to build it again on the other side.
 *
 *   null, bool, int, float, string     themselves
 *   {"l": [...]}  {"a": {k: v}}        a list, an array with keys
 *   {"o": class, "p": {name: v}, "id": n}   an object with all its properties, private and protected ones too
 *   {"r": n}                           the object with that id again (shared objects, cycles)
 *   {"rp": [path]}                     an object the other side already has, at that place (in changes only)
 *   {"e": class, "v": case}            an enum case
 *   {"t": class, "v": time, "z": zone} a date
 *   {"d": entity, "c": class}          an entity definition, by its entity name and class
 *   {"q": {...}}                       a request: method, URI, parameters, headers, attributes
 *   {"x": class}                       a service or handle: does not cross
 *   {"b": base64}, {"f": "NAN"}        bytes that are no UTF-8, a float JSON cannot hold
 *   {"g": class, "id": n}              an object not sent yet (Lazy): the receiver asks for it when it is read
 *   {"j": json, "s": [types]}          added to an object of a class only the sender has: its jsonSerialize(),
 *                                      and its parent classes and interfaces
 *
 * One Tree numbers the objects of everything it writes, so several roots written with the same Tree
 * share objects. It remembers where it met each object first: `paths` (object id -> path), which is
 * what a later diff needs to say "this object is the one you have at that place".
 */
final class Tree
{
    public const LIMIT = 400000;

    /** @var array<int, int> spl_object_id -> wire id */
    private array $ids = [];

    /** @var array<int, list<int|string>> spl_object_id -> path where the object was met first */
    public array $paths = [];

    /** @var list<object> keeps the objects alive, so that their spl_object_id is not given to another */
    private array $hold = [];

    private int $next = 0;

    private int $count = 0;

    /**
     * @param \Closure(object): bool|null $foreign classes the receiver does not have: their jsonSerialize() goes along
     * @param array<int, list<int|string>> $known objects the receiver has (spl_object_id -> path): written as {"rp": path}
     */
    public function __construct(private readonly ?\Closure $foreign = null, private readonly array $known = [])
    {
    }

    /** @param list<int|string> $path */
    public function node(mixed $value, array $path): mixed
    {
        if (++$this->count > self::LIMIT) {
            throw WireError::at($path, 'more than ' . self::LIMIT . ' values');
        }
        if ($value === null || \is_bool($value) || \is_int($value)) {
            return $value;
        }
        if (\is_float($value)) {
            return is_finite($value) ? $value : ['f' => is_nan($value) ? 'NAN' : ($value > 0 ? 'INF' : '-INF')];
        }
        if (\is_string($value)) {
            return mb_check_encoding($value, 'UTF-8') ? $value : ['b' => base64_encode($value)];
        }
        if (\is_array($value)) {
            $out = [];
            foreach ($value as $k => $v) {
                // a scalar needs no path of its own: only objects remember where they were met
                $out[$k] = \is_int($v) || \is_bool($v) || $v === null || (\is_string($v) && $this->count < self::LIMIT) ? $this->leaf($v) : $this->node($v, [...$path, $k]);
            }

            return array_is_list($value) ? ['l' => $out] : ['a' => $out];
        }
        if (!\is_object($value)) {
            return ['x' => get_debug_type($value)];
        }
        if ($value instanceof \UnitEnum) {
            return ['e' => $value::class, 'v' => $value->name];
        }
        $oid = spl_object_id($value);
        if (isset($this->known[$oid])) {
            return ['rp' => $this->known[$oid]];
        }
        if (isset($this->ids[$oid])) {
            return ['r' => $this->ids[$oid]];
        }
        $id = $this->ids[$oid] = $this->next++;
        $this->paths[$oid] = $path;
        $this->hold[] = $value;
        // most objects are plain data: what kind a class is, is worked out once
        if (self::$kindsOf !== Opaque::version()) {
            self::$kinds = [];
            self::$kindsOf = Opaque::version();
        }
        $kind = self::$kinds[$value::class] ??= self::kind($value);
        if ($kind === 0) {
            return $this->plain($value, $value::class, $path, $id);
        }
        if ($value instanceof \DateTimeInterface) {
            return ['t' => $value::class, 'v' => $value->format('Y-m-d\TH:i:s.uP'), 'z' => $value->getTimezone()->getName(), 'id' => $id];
        }
        if ($value instanceof EntityDefinition) {
            return ['d' => $value->getEntityName(), 'c' => $value::class, 'id' => $id];
        }
        if ($value instanceof Request) {
            return ['q' => $this->request($value, $path), 'id' => $id];
        }
        if ($value instanceof \Symfony\Component\HttpFoundation\Response) {
            return ['h' => $this->response($value, $path), 'id' => $id];
        }
        if (Opaque::is($value)) {
            return ['x' => $value::class, 'id' => $id];
        }
        if (Classes::untouched($value)) {
            return ['g' => Classes::name($value), 'id' => $id];
        }
        if ($value instanceof Foreign) {
            $props = [];
            foreach ($value->zxProperties() as $key => $v) {
                $props[$key] = $this->node($v, [...$path, $key]);
            }

            // what it is built on, for a receiver that does not have the plugin's class either (another app's host)
            $types = array_values(array_filter(array_merge(class_parents($value), class_implements($value)),
                static fn (string $t) => !str_starts_with($t, 'Zx\\Bus\\')));

            return ['o' => $value->zxClass(), 'p' => $props, 'id' => $id, 's' => $types];
        }
        $node = $this->plain($value, Classes::name($value), $path, $id);
        if ($this->foreign !== null && $value instanceof \JsonSerializable && ($this->foreign)($value)) {
            $node['j'] = json_decode((string) json_encode($value, \JSON_PRESERVE_ZERO_FRACTION | \JSON_PARTIAL_OUTPUT_ON_ERROR), true);
            $node['s'] = array_values(array_merge(class_parents($value), class_implements($value)));
        }

        return $node;
    }

    /** @var array<class-string, int> 0: plain data, nothing else to look at; 1: see node() */
    private static array $kinds = [];

    private static int $kindsOf = 0;

    private static function kind(object $value): int
    {
        return $value instanceof \DateTimeInterface || $value instanceof EntityDefinition || $value instanceof Request
            || $value instanceof \Symfony\Component\HttpFoundation\Response || $value instanceof Foreign || $value instanceof \JsonSerializable
            || $value instanceof \Symfony\Component\VarExporter\LazyObjectInterface || Opaque::is($value) ? 1 : 0;
    }

    /**
     * An object as its properties: all initialized ones in one call; the map says which are carried and by which key.
     *
     * @param list<int|string> $path
     *
     * @return array<string, mixed>
     */
    private function plain(object $value, string $class, array $path, int $id): array
    {
        $props = [];
        $map = Classes::mangled($class, $value instanceof \Throwable);
        foreach (get_mangled_object_vars($value) as $mangled => $v) {
            if (isset($map[$mangled])) {
                $key = $map[$mangled];
                $props[$key] = \is_int($v) || \is_bool($v) || $v === null || (\is_string($v) && $this->count < self::LIMIT) ? $this->leaf($v) : $this->node($v, [...$path, $key]);
            }
        }

        return ['o' => $class, 'p' => $props, 'id' => $id];
    }

    /** A scalar the node() above would give as it is (or a string as base64), without a path. */
    private function leaf(mixed $value): mixed
    {
        ++$this->count;
        if (\is_string($value) && !mb_check_encoding($value, 'UTF-8')) {
            return ['b' => base64_encode($value)];
        }

        return $value;
    }

    /** @param list<int|string> $path */
    /**
     * A response is data on the wire: its status, headers, cookies and body. A redirect keeps its target,
     * a Store API response the object the shop encodes; a streamed or file response is read whole.
     *
     * @param list<int|string> $path
     *
     * @return array<string, mixed>
     */
    private function response(\Symfony\Component\HttpFoundation\Response $response, array $path): array
    {
        $out = ['s' => $response->getStatusCode(), 'hd' => $response->headers->allPreserveCaseWithoutCookies(),
            'ck' => array_map('strval', $response->headers->getCookies())];
        if ($response instanceof \Symfony\Component\HttpFoundation\RedirectResponse) {
            $out['k'] = 'redirect';
            $out['u'] = $response->getTargetUrl();
        } elseif ($response instanceof \Shopware\Core\System\SalesChannel\StoreApiResponse) {
            $out['k'] = 'store';
            $out['o'] = $this->node($response->getObject(), [...$path, 'object']);
        } elseif ($response instanceof \Symfony\Component\HttpFoundation\BinaryFileResponse) {
            $out['c'] = $this->node((string) file_get_contents($response->getFile()->getPathname()), [...$path, 'content']);
        } elseif ($response instanceof \Symfony\Component\HttpFoundation\StreamedResponse) {
            ob_start();
            $response->sendContent();
            $out['c'] = $this->node((string) ob_get_clean(), [...$path, 'content']);
        } else {
            $out['k'] = $response instanceof \Symfony\Component\HttpFoundation\JsonResponse ? 'json' : 'plain';
            $out['c'] = $this->node((string) $response->getContent(), [...$path, 'content']);
        }

        return $out;
    }

    private function request(Request $request, array $path): array
    {
        $attributes = [];
        foreach ($request->attributes->all() as $k => $v) {
            $attributes[$k] = $this->node($v, [...$path, 'attributes', $k]);
        }

        return ['m' => $request->getMethod(), 'u' => $request->getUri(), 'g' => $request->query->all(), 'p' => $request->request->all(),
            'h' => $request->headers->all(), 'c' => $request->cookies->all(), 'a' => $attributes,
            'b' => $this->node((string) $request->getContent(), [...$path, 'content'])];
    }

    /** Several roots with one numbering. @param array<string, mixed> $roots @return array<string, mixed> */
    public function roots(array $roots): array
    {
        $out = [];
        foreach ($roots as $name => $value) {
            $out[$name] = $this->node($value, [$name]);
        }

        return $out;
    }
}
