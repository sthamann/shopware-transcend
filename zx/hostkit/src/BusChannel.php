<?php declare(strict_types=1);

namespace Zx\Host;

use Zx\Bus\Wire\Calls;
use Zx\Bus\Wire\Changes;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\Tree;
use Zx\Bus\Wire\Trusted;

/**
 * The shop, as the plugin sees it during a synchronous hook. Nothing goes over the network:
 *
 *   - an API call that reads is answered from what the shop supplied with this call, or recorded as a
 *     need (and the hook stops: Pending);
 *   - an API call that writes is recorded as an effect, which the shop performs once it has taken
 *     the hook's changes;
 *   - a call of the decorated service (Relay) is answered the same way: the shop runs its own service
 *     on its own objects and says what that changed and returned.
 */
final class BusChannel
{
    /** @var array<string, array<string, mixed>> */
    public array $needs = [];

    /** @var list<array<string, mixed>> */
    public array $effects = [];

    /** @var array<string, mixed> the roots, as the plugin's code holds them */
    public array $roots = [];

    /** @var array{method: string, ret: mixed}|null the shop ran the inner service before it asked (logic graph: the plugin begins with that call) */
    public ?array $innerFirst = null;

    /** @var list<mixed> the decorator's arguments as the shop passed them */
    public array $arguments = [];

    private bool $innerCalled = false;

    /** @var array<string, true> supplied answers the plugin's code took: the shop learns from them which reads to send along */
    public array $used = [];

    /**
     * @param array<string, mixed> $supplied answers by key
     * @param array<string, mixed> $trees the roots as the shop sent them
     * @param array<string, mixed> $read the trees of what the hook only reads
     */
    public function __construct(
        private readonly array $supplied,
        private readonly array $trees,
        private readonly array $read,
        private readonly Rebuild $rebuild,
        private readonly \Closure $foreign,
        private readonly Trusted $trusted
    ) {
    }

    /**
     * A service of the shop, called by the plugin during the hook (ShopServices): the shop runs it now.
     *
     * @param array<string, mixed> $args the arguments as a tree
     *
     * @return array{ops?: list<mixed>, ret?: mixed}
     */
    public function service(string $service, string $method, array $args): array
    {
        $call = ['kind' => 'service', 'service' => $service, 'method' => $method, 'args' => $args];
        $key = sha1((string) json_encode($call, \JSON_PRESERVE_ZERO_FRACTION | \JSON_UNESCAPED_SLASHES));
        if (!\array_key_exists($key, $this->supplied)) {
            $this->needs[$key] = $call;
            throw new Pending("$service::$method");
        }
        $this->used[$key] = true;
        $answer = (array) $this->supplied[$key];
        if (isset($answer['error'])) {
            throw new ShopError(403, "service $service::$method", $answer['error']);
        }

        return $answer;
    }

    /** A ghost was touched: the shop sends that object's node (Zx\Bus\Wire\Lazy). @param list<int|string> $path */
    public function needNode(int $id, array $path): void
    {
        $this->needs['node:' . $id] = ['kind' => 'node', 'id' => $id, 'path' => $path];
    }

    /** @param array<mixed>|null $body @param array<string, string> $headers */
    public function api(string $api, string $method, string $path, ?array $body, array $headers): mixed
    {
        $call = ['api' => $api, 'method' => strtoupper($method), 'path' => $path, 'body' => $body, 'headers' => $headers];
        if (!Calls::reads($call)) {
            $this->effects[] = $call;

            return [];
        }
        $key = Calls::key($call);
        if (\array_key_exists($key, $this->supplied)) {
            $this->used[$key] = true;
            $answer = (array) $this->supplied[$key];
            if ((int) ($answer['status'] ?? 500) >= 400) {
                throw new ShopError((int) $answer['status'], "$method /$api$path", $answer['body'] ?? null);
            }

            return $answer['body'] ?? null;
        }
        $this->needs[$key] = ['kind' => 'api'] + $call;
        throw new Pending("$method $path");
    }

    /** @param list<mixed> $arguments */
    public function inner(string $service, string $method, array $arguments): mixed
    {
        $paths = $this->rebuild->paths;
        $call = [
            'kind' => 'inner', 'service' => $service, 'method' => $method,
            'ops' => Changes::diff($this->trees, $this->roots, $paths, $this->foreign, $this->read),
            'args' => (new Tree($this->foreign, $paths))->node($arguments, ['args']),
        ];
        if ($this->innerFirst !== null && !$this->innerCalled) {
            $this->innerCalled = true;
            $unchanged = (new Tree($this->foreign, $paths))->node(array_values($this->arguments), ['args']);
            if ($method !== $this->innerFirst['method'] || $call['ops'] !== [] || $call['args'] != $unchanged) {
                throw new \LogicException('the decorator did not begin with ' . $this->innerFirst['method'] . ' and its own arguments; the shop has run it already');
            }
            $this->used['inner-first'] = true;
            if (($this->innerFirst['ret'] ?? null) === null) {
                return null;
            }
            $roots = $this->roots;

            return (new Rebuild($this->trusted, static fn (array $path) => Changes::at($roots, $path)))->value($this->innerFirst['ret'], ['return']);
        }
        $key = sha1((string) json_encode($call, \JSON_PRESERVE_ZERO_FRACTION | \JSON_UNESCAPED_SLASHES));
        if (!\array_key_exists($key, $this->supplied)) {
            $this->needs[$key] = $call;
            throw new Pending("$service::$method");
        }
        $this->used[$key] = true;
        $answer = (array) $this->supplied[$key];
        Changes::apply($this->roots, (array) ($answer['ops'] ?? []), $this->trusted);
        if (($answer['ret'] ?? null) === null) {
            return null;
        }
        $roots = $this->roots;

        return (new Rebuild($this->trusted, static fn (array $path) => Changes::at($roots, $path)))->value($answer['ret'], ['return']);
    }
}
