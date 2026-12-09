<?php declare(strict_types=1);

namespace Zx\Bus;

use Psr\Cache\CacheItemPoolInterface;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Symfony\Contracts\Service\ResetInterface;
use Zx\Bus\Wire\Calls;
use Zx\Bus\Wire\Changes;
use Zx\Bus\Wire\Lazy;
use Zx\Bus\Wire\Opaque;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\ShopPolicy;
use Zx\Bus\Wire\Tree;
use Zx\Bus\Wire\Trusted;
use Zx\Bus\Wire\WireError;

/**
 * One synchronous hook, of any kind: the shop hands objects to a plugin that runs in an app's host and
 * takes back what the plugin changed.
 *
 *   1. The objects go into trees (Wire\Tree): the ones the plugin may change (`roots`) and the ones it
 *      only reads (`given`). Each tree travels as its hash once the host has it.
 *   2. The host builds them again, runs the plugin's own code on them and answers with one of:
 *      `missing`  trees it does not have: they are sent again, in full;
 *      `need`     calls it would have made to the shop: API reads (answered here, in-process, with the
 *                 app's rights) or the decorated service's own method (run here, on the shop's objects);
 *                 the host runs the plugin again with the answers;
 *      `done`     the changes to the roots (Wire\Changes), a return value, and writes (effects).
 *   3. The changes are checked (Guard, and the kind's own check on a dry run), then applied to the
 *      shop's objects. The effects are performed as the app.
 *
 * What is the same within a request is asked once: a hook with the same trees gets the same answer
 * (memo), an API read with the same request the same response (Channel). Reads a hook made with the
 * same request in two different calls are learned and answered before the next call, so the host does
 * not have to ask.
 */
class Bus implements ResetInterface
{
    private const ROUNDS = 16;

    /** a hook's budgetMs is for one round; the whole call, all rounds, has this many times that */
    private const BUDGET_ROUNDS = 3;

    /** no call sends more than this (the host takes 16 MB) */
    private const MAX_BYTES = 8 * 1024 * 1024;

    /** after a host did not answer, its hooks are skipped (as failed) this long, so pages do not each wait for it */
    public const DOWN = 5;

    private const INLINE = 4096;

    /** @var array<string, array{ops: list<array<string, mixed>>, ret: mixed}> */
    private array $memo = [];

    /** @var array<string, array<string, true>> per app: trees the host has taken */
    private array $delivered = [];

    public function __construct(
        private readonly Client $client,
        private readonly Channel $channel,
        private readonly DefinitionInstanceRegistry $registry,
        private readonly ?CacheItemPoolInterface $cache,
        string $servicesFile
    ) {
        if (is_file($servicesFile)) {
            Opaque::services((array) require $servicesFile);
        }
    }

    public function reset(): void
    {
        $this->memo = [];
        $this->degraded = null;
    }

    /**
     * @param array{app: string, url: string, hook: array<string, mixed>} $registration
     * @param array<string, mixed> $roots what the plugin may change, by name
     * @param array<string, mixed> $given what it only reads, by name
     * @param Guard $guard where it may change them
     * @param \Closure(array, array): ?string|null $check the kind's own check: (roots before, roots after) -> problem
     * @param \Closure(string, list<mixed>): mixed|null $inner runs the decorated service's method
     */
    public function run(array $registration, array $roots, array $given, Guard $guard, ?\Closure $check = null, ?\Closure $inner = null, ?array $first = null): Outcome
    {
        if (!$this->client->active($registration['app'])) {
            return new Outcome(false, 'the app is not active', null, [], true);
        }
        $outcome = $this->attempt($registration, $roots, $given, $guard, $check, $inner, $first);
        if (($registration['hook']['failure'] ?? 'closed') === 'closed') {
            $this->settle($registration, $outcome);
        }

        return $outcome;
    }

    /**
     * Fail-closed apps that could not take part recently: while there is one, the shop takes no orders
     * (DegradedValidator). Reading goes on, as if the app were not there.
     *
     * @return array<string, array{app: string, what: string, problem: ?string, at: int}>
     */
    public function degraded(): array
    {
        if ($this->degraded === null) {
            $item = $this->cache?->getItem(self::DEGRADED);
            $this->degraded = $item !== null && $item->isHit() ? (array) $item->get() : [];
        }

        // an app that was deactivated since takes no part, so it pauses nothing
        return array_filter($this->degraded, fn (array $d) => $d['at'] > time() - self::HOLD && $this->client->active($d['app']));
    }

    /** Seconds an app stays degraded after its last failure, unless a call succeeds before. */
    public const HOLD = 120;

    private const DEGRADED = 'zx_bus_degraded';

    /** @var array<string, array{app: string, what: string, problem: ?string, at: int}>|null */
    private ?array $degraded = null;

    /**
     * A fail-closed hook took part (or not): it stops pausing orders, or starts to. Public for a hook
     * that ran inside a bundle, whose own registration is not the one that was called.
     *
     * @param array{app: string, url: string, hook: array<string, mixed>} $registration
     */
    public function settle(array $registration, Outcome $outcome): void
    {
        $what = (string) ($registration['hook']['handler'] ?? $registration['hook']['service'] ?? '?');
        $known = $this->degraded();
        if ($outcome->ok && !isset($known[$what])) {
            return;
        }
        if ($outcome->ok) {
            unset($this->degraded[$what]);
        } else {
            $this->degraded[$what] = ['app' => $registration['app'], 'what' => $what, 'problem' => $outcome->problem, 'at' => time()];
        }
        if ($this->cache !== null) {
            $this->cache->save($this->cache->getItem(self::DEGRADED)->set($this->degraded));
        }
    }

    /** @see run() */
    private function attempt(array $registration, array $roots, array $given, Guard $guard, ?\Closure $check, ?\Closure $inner, ?array $first = null): Outcome
    {
        $started = hrtime(true);
        $hook = $registration['hook'];
        $log = ['hook' => $hook['hook'] ?? '?', 'app' => $registration['app'], 'service' => $hook['service'] ?? null, 'rounds' => 0, 'resent' => 0,
            'needs' => 0, 'learned' => 0, 'memo' => false, 'hostMs' => 0.0, 'pluginMs' => 0.0, 'bytesOut' => 0, 'bytesIn' => 0];
        try {
            // 1. trees: what is read first, so that its numbering does not depend on what changes
            $tree = new Tree();
            $full = [];
            foreach ($given + $roots as $name => $value) {
                $full[$name] = $tree->node($value, [$name]);
            }
            $all = $given + $roots;
            $id = (string) ($hook['handler'] ?? ($hook['hook'] . ':' . ($hook['service'] ?? '')));
            // one handler, several methods (a decorated service, a Twig extension's filters): each its own
            if (isset($hook['method']) && \is_string($hook['method'])) {
                $id .= '#' . $hook['method'] . (\is_array($hook['callable'] ?? null) ? ':' . ($hook['callable']['name'] ?? '') : '');
            }
            $callKey = hash("xxh128", $id . "\0" . self::stable((string) json_encode($full, \JSON_PRESERVE_ZERO_FRACTION | \JSON_UNESCAPED_SLASHES)));
            // what crosses: the view, with large objects outside the places this hook reads as ghosts
            // a route's request and context are read whole by the controller: nothing is left out
            $whole = ($registration['hook']['hook'] ?? null) === 'route.call';
            $lazy = new Lazy($full, $this->wanted($id), fn (string $class): bool => !$whole && self::ghostable($class));
            $parts = array_map(static fn ($v) => (string) json_encode($v, \JSON_PRESERVE_ZERO_FRACTION | \JSON_UNESCAPED_SLASHES), $lazy->view());
            $hashes = array_map('sha1', $parts);
            $log['ghosts'] = \count($lazy->ghosts());
            $log['treeMs'] = round((hrtime(true) - $started) / 1e6, 3);

            if (isset($this->memo[$callKey])) {
                $log['memo'] = true;
                $answer = $this->memo[$callKey];
            } else {
                $answer = $this->ask($registration, $parts, $hashes, array_keys($roots), $all, $roots, $tree, $inner, $log, $id, $guard, $lazy, $first);
                if ($answer['effects'] === []) {
                    $this->memo[$callKey] = ['ops' => $answer['ops'], 'ret' => $answer['ret'], 'effects' => []];
                }
            }

            // 3. check, dry run, apply
            $checked = hrtime(true);
            $ops = $answer['ops'];
            $problem = $guard->refuse($ops);
            // the same call answered the same way passed the dry run already: its input differed in nothing it can see
            if ($problem === null && $check !== null && $ops !== [] && !($log['memo'] && ($this->memo[$callKey]['checked'] ?? false))) {
                $trusted = new Trusted(fn (string $e, ?string $c = null) => $this->definition($e, $c));
                // a dry run on copies built from the shop's own trees: all of them, as the roots refer to what was read;
                // what it is compared with is the shop's own objects, which nothing has changed yet (the checks only read them)
                $after = (new Rebuild($trusted))->roots($full);
                Changes::apply($after, $ops, $trusted);
                $problem = $check($roots, array_intersect_key($after, $roots));
            }
            if ($problem !== null) {
                return $this->done(new Outcome(false, 'refused: ' . $problem, null, $log), $started);
            }
            if (isset($this->memo[$callKey])) {
                $this->memo[$callKey]['checked'] = true;
            }
            $log['checkMs'] = round((hrtime(true) - $checked) / 1e6, 3);
            $policy = $this->policy();
            $live = $all;
            Changes::apply($live, $ops, $policy);
            $returned = null;
            if ($answer['ret'] !== null) {
                $returned = (new Rebuild($policy, static fn (array $path) => Changes::at($live, $path)))->value($answer['ret'], ['return']);
            }
            $log['ops'] = \count($ops);
            foreach ($answer['effects'] as $effect) {
                $result = $this->channel->answer($registration['app'], (array) $effect, false);
                $log['effects'][] = [$effect['method'] ?? '?', $effect['path'] ?? '?', $result['status']];
            }

            return $this->done(new Outcome(true, null, $returned, $log), $started);
        } catch (WireError|\JsonException $e) {
            return $this->done(new Outcome(false, 'wire: ' . $e->getMessage(), null, $log), $started);
        } catch (Failed $e) {
            return $this->done(new Outcome(false, $e->getMessage(), null, $log), $started);
        }
    }

    /**
     * 2. the conversation with the host
     *
     * @param array<string, string> $parts
     * @param array<string, string> $hashes
     * @param list<string> $rootNames
     * @param array<string, mixed> $all
     * @param array<string, mixed> $roots
     * @param array<string, mixed> $log
     *
     * @return array{ops: list<array<string, mixed>>, ret: mixed, effects: list<array<string, mixed>>}
     */
    private function ask(array $registration, array $parts, array $hashes, array $rootNames, array $all, array $roots, Tree $tree, ?\Closure $inner, array &$log, string $id, Guard $guard, Lazy $lazy, ?array $first = null): array
    {
        $app = $registration['app'];
        $hook = $registration['hook'];
        if ($this->isDown($app)) {
            throw new Failed('the host did not answer a moment ago; not asked again for ' . self::DOWN . ' s');
        }
        $budget = (int) ($hook['budgetMs'] ?? 250) * self::BUDGET_ROUNDS;
        $supplied = [];
        $learned = $this->learned($id);
        foreach ($learned as $key => $call) {
            $supplied[$key] = $this->channel->answer($app, $call);
        }
        // the budget is the host's: what the shop does to answer it (its reads, its own inner service,
        // a whole order written by the service a decorator wraps) moves the deadline on by as long
        $deadline = hrtime(true) / 1e6 + $budget;
        $log['learned'] = \count($supplied);
        $asked = [];
        $full = [];
        $answered = [];
        $nodes = [];
        $patterns = [];
        $customer = self::customer($all);
        $innerFirst = null;
        if ($first !== null) {
            $snapshot = new Tree();
            foreach ($roots as $name => $value) {
                $snapshot->node($value, [$name]);
            }
            $innerFirst = ['method' => $first['method'], 'ret' => $first['result'] === null ? null : (new Tree(null, $snapshot->paths))->node($first['result'], ['return'])];
        }
        for ($round = 1; $round <= self::ROUNDS + 2; ++$round) {
            $body = '{"hook":' . json_encode($hook, \JSON_UNESCAPED_SLASHES | \JSON_PRESERVE_ZERO_FRACTION) . ',"roots":' . json_encode($rootNames) . ',"parts":{';
            $lead = true;
            foreach ($parts as $name => $json) {
                $send = isset($full[$name]) || \strlen($json) < self::INLINE || !$this->delivered($app, $hashes[$name]);
                $log['parts'][$name] = [\strlen($json), $send, substr($hashes[$name], 0, 8)];
                $body .= ($lead ? '' : ',') . json_encode((string) $name) . ':{"h":"' . $hashes[$name] . '"' . ($send ? ',"v":' . $json : '') . '}';
                $lead = false;
            }
            $body .= '},"supplied":' . ($supplied === [] ? '{}' : json_encode($supplied, \JSON_UNESCAPED_SLASHES | \JSON_PRESERVE_ZERO_FRACTION))
                . ',"nodes":' . json_encode((object) $nodes, \JSON_UNESCAPED_SLASHES | \JSON_PRESERVE_ZERO_FRACTION)
                . ($customer !== null ? ',"customer":' . json_encode($customer) : '')
                . ($innerFirst !== null ? ',"innerFirst":' . json_encode($innerFirst, \JSON_UNESCAPED_SLASHES | \JSON_PRESERVE_ZERO_FRACTION) : '') . '}';
            if (\strlen($body) > self::MAX_BYTES) {
                throw new Failed(sprintf('the call would send %d bytes, more than %d', \strlen($body), self::MAX_BYTES));
            }
            // one budget for the whole call, all rounds together: a round gets what is left of it
            $left = (int) floor($deadline - hrtime(true) / 1e6);
            if ($left < 5) {
                throw new Failed(sprintf('over the budget of %d ms after %d round(s)', $budget, $round - 1));
            }
            $reply = $this->client->call($app, $registration['url'] . '/bus/call', $body, $left);
            $answering = hrtime(true);
            ++$log['rounds'];
            $log['httpMs'] = round(($log['httpMs'] ?? 0) + (float) ($reply['ms'] ?? 0), 3);
            $log['bytesOut'] += $reply['bytesOut'];
            $log['bytesIn'] += $reply['bytesIn'];
            if ($reply['error'] !== null) {
                if ($reply['status'] === 0 && ($left >= (int) ($hook['budgetMs'] ?? 250) || $reply['ms'] < $left - 5)) {
                    // unreachable, or silent for a whole round's budget: the next requests do not wait for it.
                    // A round that only had the rest of a budget is this call's problem, not the host's.
                    $this->down($app);
                }
                throw new Failed('host: ' . $reply['error']);
            }
            $answer = (array) $reply['body'];
            $log['hostMs'] += (float) ($answer['ms'] ?? 0);
            $log['pluginMs'] += (float) ($answer['pluginMs'] ?? 0);
            if (isset($answer['steps'])) {
                $log['hostSteps'] = $answer['steps'];
            }
            if (isset($answer['missing'])) {
                foreach ((array) $answer['missing'] as $name) {
                    $full[(string) $name] = true;
                }
                ++$log['resent'];
                continue;
            }
            $this->deliver($app, $hashes);
            if (isset($answer['need'])) {
                if ($round > self::ROUNDS) {
                    throw new Failed('the host still needs answers after ' . self::ROUNDS . ' rounds');
                }
                $ghosts = [];
                foreach ((array) $answer['need'] as $key => $need) {
                    if (($need['kind'] ?? '') === 'node') {
                        $ghosts[] = (int) $need['id'];
                        continue;
                    }
                    $log['needs']++;
                    if (($need['kind'] ?? '') === 'service') {
                        // a service of the shop the plugin calls: run now, as the app (Admin API route, its rights)
                        $log['asked'][] = substr((string) $key, 0, 8) . ' service ' . ($need['service'] ?? '') . '::' . ($need['method'] ?? '');
                        $reply = $this->channel->answer($app, ['api' => 'admin', 'method' => 'POST', 'path' => '/_action/zx-bus/service',
                            'body' => ['service' => $need['service'] ?? '', 'method' => $need['method'] ?? '', 'args' => $need['args'] ?? ['l' => []]]], false);
                        $supplied[$key] = $answered[$key] ??= ((int) $reply['status'] === 200 ? (array) $reply['body']
                            : ['error' => $reply['body']['errors'][0]['detail'] ?? ('HTTP ' . $reply['status'])]);
                        continue;
                    }
                    if (($need['kind'] ?? 'api') === 'inner') {
                        $log['asked'][] = substr((string) $key, 0, 8) . ' inner ' . ($need['method'] ?? '');
                        $supplied[$key] = $answered[$key] ??= $this->inner((array) $need, $all, $roots, $tree, $inner, $guard);
                    } else {
                        $call = array_intersect_key((array) $need, array_flip(['api', 'method', 'path', 'body', 'headers']));
                        $supplied[$key] = $this->channel->answer($app, $call);
                        $asked[$key] = $call;
                        $log['asked'][] = substr((string) $key, 0, 8) . ' ' . ($call['method'] ?? '') . ' ' . ($call['path'] ?? '');
                    }
                }
                if ($ghosts !== []) {
                    [$expanded, $found] = $lazy->expand($ghosts);
                    $nodes += $expanded;
                    foreach ($found as $pattern) {
                        $patterns[implode('/', $pattern)] = $pattern;
                    }
                    $log['nodes'] = ($log['nodes'] ?? 0) + \count($expanded);
                }
                $deadline += (hrtime(true) - $answering) / 1e6;
                continue;
            }
            if (!isset($answer['ops'])) {
                throw new Failed('the host gave no answer the bus understands');
            }
            if ($innerFirst !== null && !\in_array('inner-first', (array) ($answer['used'] ?? []), true)) {
                // the shop ran the inner service for a call the plugin did not make: its answer cannot stand
                throw new Failed('the plugin did not begin with its inner service, as the logic graph said');
            }
            $this->learn($id, $asked, $learned, array_flip(array_map('strval', (array) ($answer['used'] ?? []))));
            $this->learnWanted($id, $patterns);

            return ['ops' => (array) $answer['ops'], 'ret' => $answer['ret'] ?? null, 'effects' => (array) ($answer['effects'] ?? [])];
        }
        throw new Failed('the host did not take the trees');
    }

    /**
     * The input as a memo sees it. A line item's uniqueIdentifier is a random id its constructor draws:
     * a processor that adds its own line item draws a new one in every pass of a calculation, so the cart
     * is never the same twice although nothing in it changed (passes 2 to 8 of an add-to-cart differed in
     * nothing else). No plugin can depend on its value, so a call that differs only there is the same call.
     */
    private static function stable(string $json): string
    {
        return (string) preg_replace('/"uniqueIdentifier":"[0-9a-f]{32}"/', '"uniqueIdentifier":""', $json);
    }

    private function down(string $app): void
    {
        if ($this->cache !== null) {
            $this->cache->save($this->cache->getItem('zx_bus_down_' . sha1($app))->set(time())->expiresAfter(self::DOWN));
        }
    }

    private function isDown(string $app): bool
    {
        return $this->cache !== null && $this->cache->getItem('zx_bus_down_' . sha1($app))->isHit();
    }

    /** @return list<list<string>> places this hook read in earlier calls: sent whole (Lazy) */
    private function wanted(string $id): array
    {
        $item = $this->cache?->getItem('zx_bus_wanted_' . sha1($id));

        return $item !== null && $item->isHit() ? array_values(array_column((array) $item->get(), 'p')) : [];
    }

    /** @param array<string, list<string>> $patterns */
    private function learnWanted(string $id, array $patterns): void
    {
        if ($patterns === [] || $this->cache === null) {
            return;
        }
        $item = $this->cache->getItem('zx_bus_wanted_' . sha1($id));
        $all = $item->isHit() ? (array) $item->get() : [];
        foreach ($patterns as $key => $pattern) {
            $all[$key] = ['p' => $pattern, 'n' => ($all[$key]['n'] ?? 0) + 1];
        }
        if (\count($all) > 64) {
            uasort($all, static fn ($a, $b) => $b['n'] <=> $a['n']);
            $all = \array_slice($all, 0, 64, true);
        }
        $this->cache->save($item->set($all));
    }

    /** @var array<string, bool> */
    private static array $ghostable = [];

    /** Can the host stand in for an object of this class lazily (a subclass that fills itself)? */
    private static function ghostable(string $class): bool
    {
        if (!isset(self::$ghostable[$class])) {
            $ok = class_exists($class);
            if ($ok) {
                $r = new \ReflectionClass($class);
                $ok = !$r->isFinal() && !$r->isAbstract() && !(\PHP_VERSION_ID < 80300 && $r->isReadOnly()) && !$r->hasMethod('__destruct');
                for ($c = $r; $ok && $c !== false; $c = $c->getParentClass()) {
                    $ok = !$c->isInternal();
                }
            }
            self::$ghostable[$class] = $ok;
        }

        return self::$ghostable[$class];
    }

    /**
     * The customer of the request, for Store API calls of the plugin: named along, as the host may not
     * have the context's sales channel.
     *
     * @param array<string, mixed> $all
     *
     * @return array{accessKey: string, token: string}|null
     */
    private static function customer(array $all): ?array
    {
        foreach ($all as $value) {
            $context = $value instanceof \Shopware\Core\System\SalesChannel\SalesChannelContext ? $value
                : (\is_object($value) && method_exists($value, 'getSalesChannelContext') ? $value->getSalesChannelContext() : null);
            if ($context instanceof \Shopware\Core\System\SalesChannel\SalesChannelContext) {
                return ['accessKey' => $context->getSalesChannel()->getAccessKey(), 'token' => $context->getToken()];
            }
        }

        return null;
    }

    /** Has the host taken this tree before? Remembered across requests, so that a large tree is sent once. */
    private function delivered(string $app, string $hash): bool
    {
        if (!isset($this->delivered[$app])) {
            $item = $this->cache?->getItem('zx_bus_delivered_' . sha1($app));
            $this->delivered[$app] = $item !== null && $item->isHit() ? (array) $item->get() : [];
        }

        return isset($this->delivered[$app][$hash]);
    }

    /** @param array<string, string> $hashes */
    private function deliver(string $app, array $hashes): void
    {
        $new = array_diff_key(array_flip(array_values($hashes)), $this->delivered[$app] ?? []);
        if ($new === []) {
            return;
        }
        $this->delivered[$app] = \array_slice(($this->delivered[$app] ?? []) + array_map(static fn () => true, $new), -256, null, true);
        if ($this->cache !== null) {
            $this->cache->save($this->cache->getItem('zx_bus_delivered_' . sha1($app))->set($this->delivered[$app]));
        }
    }

    /**
     * The decorated service's own method, asked for by the plugin's decorator in the host: first the
     * changes the decorator made before it called (checked like any), then the call on the shop's
     * objects, then what that call changed and returned, for the host to go on with.
     *
     * @param array<string, mixed> $need
     * @param array<string, mixed> $all
     * @param array<string, mixed> $roots
     *
     * @return array{ops: list<array<string, mixed>>, ret: mixed}
     */
    private function inner(array $need, array $all, array $roots, Tree $tree, ?\Closure $inner, Guard $guard): array
    {
        if ($inner === null) {
            throw new Failed('the host asked for a decorated service where there is none');
        }
        // What the plugin changed before it called the inner service is applied to the shop's objects
        // now, so it passes the same guard as the final changes. (The inner service then works on the
        // live objects: once it ran, what it did stands, also if the plugin fails afterwards.)
        $problem = $guard->refuse((array) ($need['ops'] ?? []));
        if ($problem !== null) {
            throw new Failed('refused before the inner call: ' . $problem);
        }
        $policy = $this->policy();
        $live = $all;
        Changes::apply($live, (array) ($need['ops'] ?? []), $policy);
        $args = (new Rebuild($policy, static fn (array $path) => Changes::at($live, $path)))->value($need['args'] ?? ['l' => []], ['args']);
        $snapshot = new Tree();
        $before = [];
        foreach (array_intersect_key($live, $roots) as $name => $value) {
            $before[$name] = json_decode((string) json_encode($snapshot->node($value, [$name]), \JSON_PRESERVE_ZERO_FRACTION), true);
        }
        $returned = $inner((string) $need['method'], array_values((array) $args));
        $ops = Changes::diff($before, array_intersect_key($live, $roots), $snapshot->paths);

        return ['ops' => $ops, 'ret' => $returned === null ? null : (new Tree(null, $snapshot->paths))->node($returned, ['return'])];
    }

    private function policy(): ShopPolicy
    {
        return new ShopPolicy(fn (string $e, ?string $c = null) => $this->definition($e, $c));
    }

    /**
     * Reads to send along before the host asks: those this hook made the same way in at least two calls,
     * as long as the plugin takes them more often than it leaves them (a read that depends on the cart's
     * content is asked twice and then no more: it is dropped after a few unused sends).
     *
     * @return array<string, array<string, mixed>>
     */
    private function learned(string $id): array
    {
        $out = [];
        foreach ($this->learnedAll($id) as $key => $entry) {
            if (($entry['asked'] ?? 0) >= 2 && ($entry['misses'] ?? 0) <= 2 * ($entry['hits'] ?? 0) + 1) {
                $out[$key] = $entry['call'];
            }
        }

        return $out;
    }

    /** @return array<string, array{call: array<string, mixed>, asked: int, hits: int, misses: int}> */
    private function learnedAll(string $id): array
    {
        $item = $this->cache?->getItem('zx_bus_learned_' . sha1($id));

        return $item !== null && $item->isHit() ? (array) $item->get() : [];
    }

    /**
     * @param array<string, array<string, mixed>> $asked reads the host asked for in this call
     * @param array<string, array<string, mixed>> $sent reads sent along before it asked
     * @param array<string, int> $used keys of supplied answers the plugin took
     */
    private function learn(string $id, array $asked, array $sent, array $used): void
    {
        if (($asked === [] && $sent === []) || $this->cache === null) {
            return;
        }
        $all = $this->learnedAll($id);
        foreach ($asked as $key => $call) {
            // asked for again, the same way: sent along, it would have been taken. That counts as a hit, so
            // that a read dropped after misses (the cart changed under it) comes back once it is stable again
            $all[$key] = ['call' => $call, 'asked' => ($all[$key]['asked'] ?? 0) + 1,
                'hits' => ($all[$key]['hits'] ?? 0) + (isset($all[$key]) ? 1 : 0), 'misses' => $all[$key]['misses'] ?? 0];
        }
        foreach ($sent as $key => $call) {
            if (isset($all[$key])) {
                $all[$key][isset($used[$key]) ? 'hits' : 'misses']++;
            }
        }
        if (\count($all) > 64) {
            uasort($all, static fn ($a, $b) => ($b['hits'] - $b['misses'] + $b['asked']) <=> ($a['hits'] - $a['misses'] + $a['asked']));
            $all = \array_slice($all, 0, 64, true);
        }
        $this->cache->save($this->cache->getItem('zx_bus_learned_' . sha1($id))->set($all));
    }

    private function done(Outcome $outcome, int $started): Outcome
    {
        $log = $outcome->log + ['ok' => $outcome->ok, 'problem' => $outcome->problem, 'ms' => round((hrtime(true) - $started) / 1e6, 3)];
        // a plain answer (a rule's match, a filter's string) is worth seeing; anything else by its type only
        $returned = $outcome->returned;
        $log['returned'] = \is_bool($returned) || \is_int($returned) || $returned === null ? $returned
            : (\is_string($returned) ? (\strlen($returned) <= 40 ? $returned : 'string(' . \strlen($returned) . ')') : get_debug_type($returned));
        $log['hostMs'] = round((float) $log['hostMs'], 3);
        $log['pluginMs'] = round((float) $log['pluginMs'], 3);
        $this->client->log($log);

        return new Outcome($outcome->ok, $outcome->problem, $outcome->returned, $log);
    }

    private function definition(string $entity, ?string $class): ?\Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition
    {
        try {
            return $class !== null && $this->registry->has($entity) ? $this->registry->get($class) : ($this->registry->has($entity) ? $this->registry->getByEntityName($entity) : null);
        } catch (\Throwable) {
            return $this->registry->has($entity) ? $this->registry->getByEntityName($entity) : null;
        }
    }
}
