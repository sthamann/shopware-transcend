<?php declare(strict_types=1);

namespace Zx\Mg;

/**
 * Magento's object manager: constructor injection by type, preferences and arguments of di.xml, virtual
 * types, shared instances, and plugins (interceptors) on the classes it makes.
 */
final class ObjectManager implements \Magento\Framework\ObjectManagerInterface
{
    /** @var array<string, object> */
    private array $shared = [];

    /** @var array<string, string> interface or class -> class: the runtime's own, then the module's di.xml */
    private array $preferences;

    /** @param array<string, mixed> $di */
    public function __construct(private readonly array $di)
    {
        $this->preferences = RuntimeMap::PREFERENCES;
        foreach ((array) ($di['preferences'] ?? []) as $for => $type) {
            $this->preferences[ltrim($for, '\\')] = ltrim((string) $type, '\\');
        }
    }

    /**
     * A new request: Magento makes its objects for one request, and modules keep state in them (caches keyed
     * by quote id, values read once). So every object is made again; the generated classes stay.
     */
    public function forgetRequest(): void
    {
        $this->shared = [];
    }

    public function get($type)
    {
        $type = ltrim((string) $type, '\\');
        if ($type === 'Magento\\Quote\\Model\\Quote' || $type === 'Magento\\Quote\\Api\\Data\\CartInterface') {
            return Mg::quote();
        }
        if ($type === 'Magento\\Framework\\ObjectManagerInterface' || $type === self::class) {
            return $this;
        }
        // one object per class, as in Magento: an interface and its preference are the same object
        $key = isset($this->di['virtualTypes'][$type]) ? $type : $this->resolve($type);

        return $this->shared[$key] ??= $this->create($type);
    }

    public function create($type, array $arguments = [])
    {
        $type = ltrim((string) $type, '\\');
        $virtual = $this->di['virtualTypes'][$type] ?? null;
        $args = $arguments;
        if ($virtual !== null) {
            $args += $this->arguments($type);
            $type = ltrim((string) $virtual['type'], '\\');
        }
        $class = $this->resolve($type);
        $args += $this->arguments($class);
        if ($class !== $type) {
            $args += $this->arguments($type);
        }
        $made = Interception::of($class, $this);
        $ref = new \ReflectionClass($made);
        if ($ref->isInterface() || $ref->isAbstract()) {
            Mg::unsupported($type . ' (no class for it: neither the module nor the runtime has a preference)');
        }
        $ctor = $ref->getConstructor();
        if ($ctor === null) {
            return $ref->newInstance();
        }
        $pass = [];
        foreach ($ctor->getParameters() as $p) {
            $name = $p->getName();
            if (\array_key_exists($name, $args)) {
                $pass[$name] = $this->value($args[$name]);
                continue;
            }
            if ($p->isVariadic()) {
                break;
            }
            $t = $p->getType();
            $named = $t instanceof \ReflectionNamedType && !$t->isBuiltin() ? $t->getName() : null;
            if ($named === null && $t instanceof \ReflectionUnionType) {
                foreach ($t->getTypes() as $u) {
                    if ($u instanceof \ReflectionNamedType && !$u->isBuiltin()) {
                        $named = $u->getName();
                        break;
                    }
                }
            }
            if ($named !== null && $named !== 'self') {
                try {
                    $pass[$name] = $this->get($named);
                    continue;
                } catch (\Throwable $e) {
                    if (!$p->isDefaultValueAvailable() && !$p->allowsNull()) {
                        throw $e;
                    }
                }
            }
            if ($p->isDefaultValueAvailable()) {
                $pass[$name] = $p->getDefaultValue();
            } elseif ($p->allowsNull()) {
                $pass[$name] = null;
            } else {
                $pass[$name] = match ($t instanceof \ReflectionNamedType ? $t->getName() : '') {
                    'array' => [], 'int' => 0, 'float' => 0.0, 'bool' => false, 'string' => '', default => null,
                };
            }
        }

        return $ref->newInstanceArgs($pass);
    }

    public function configure(array $configuration)
    {
    }

    /** The class to make for a type: the module's preference, the runtime's, the type itself. */
    public function resolve(string $type): string
    {
        $seen = [];
        while (isset($this->preferences[$type]) && !isset($seen[$type])) {
            $seen[$type] = true;
            $type = $this->preferences[$type];
        }

        return $type;
    }

    /** @return array<string, mixed> the constructor arguments di.xml gives a type */
    private function arguments(string $type): array
    {
        return (array) ($this->di['types'][$type]['arguments'] ?? $this->di['virtualTypes'][$type]['arguments'] ?? []);
    }

    /** An argument of di.xml: {type: string|number|boolean|null|const|object|array|init_parameter, value}. */
    private function value(mixed $arg): mixed
    {
        if (!\is_array($arg) || !isset($arg['xsi'])) {
            return $arg;
        }
        $v = $arg['value'] ?? null;

        return match ($arg['xsi']) {
            'object' => ($arg['shared'] ?? true) ? $this->get((string) $v) : $this->create((string) $v),
            'array' => array_map(fn ($x) => $this->value($x), (array) $v),
            'boolean' => \in_array(strtolower((string) $v), ['1', 'true'], true),
            'number' => is_numeric($v) ? $v + 0 : $v,
            'null' => null,
            'const', 'init_parameter' => \defined((string) $v) ? \constant((string) $v) : $v,
            default => $v,
        };
    }

    /** @return list<array{name: string, type: string, sortOrder: int}> the module's plugins on a class (its parents and interfaces too) */
    public function pluginsFor(string $class): array
    {
        $names = [$class];
        if (class_exists($class) || interface_exists($class)) {
            $names = array_merge($names, array_values(class_parents($class) ?: []), array_values(class_implements($class) ?: []));
        }
        $out = [];
        foreach ($names as $n) {
            foreach ((array) ($this->di['types'][ltrim($n, '\\')]['plugins'] ?? []) as $p) {
                if (empty($p['disabled']) && !empty($p['type'])) {
                    $out[$p['name']] = $p;
                }
            }
        }
        $out = array_values($out);
        usort($out, static fn ($a, $b) => ((int) ($a['sortOrder'] ?? 0)) <=> ((int) ($b['sortOrder'] ?? 0)));

        return $out;
    }
}

/**
 * Plugins: a class with plugins is made as a subclass of it (generated, as Magento generates its
 * Interceptor) whose public methods run the plugins' before-, around- and after-methods around the
 * original, in their sort order.
 */
final class Interception
{
    /** @var array<string, string> class -> generated class (or the class itself: no plugins) */
    private static array $made = [];

    /** @var array<string, list<object>> */
    private static array $plugins = [];

    /** @var array<string, list<?string>> the module of each plugin: a module switched off for the request is passed by */
    private static array $modules = [];

    public static function of(string $class, ObjectManager $om): string
    {
        if (isset(self::$made[$class])) {
            return self::$made[$class];
        }
        $plugins = (class_exists($class) || interface_exists($class)) ? $om->pluginsFor($class) : [];
        $ref = class_exists($class) ? new \ReflectionClass($class) : null;
        if ($plugins === [] || $ref === null || $ref->isFinal() || $ref->isAbstract()) {
            return self::$made[$class] = $class;
        }
        $instances = [];
        $modules = [];
        foreach ($plugins as $p) {
            try {
                $instances[] = $om->get($p['type']);
                $modules[] = $p['module'] ?? null;
            } catch (\Throwable $e) {
                Mg::note('plugin not loaded', $p['type'] . ': ' . $e->getMessage());
            }
        }
        if ($instances === []) {
            return self::$made[$class] = $class;
        }
        $generated = 'Zx\\Mg\\Generated\\I' . substr(sha1($class), 0, 12);
        self::$plugins[$generated] = $instances;
        self::$modules[$generated] = $modules;
        $methods = [];
        foreach ($ref->getMethods(\ReflectionMethod::IS_PUBLIC) as $m) {
            if ($m->isStatic() || $m->isFinal() || $m->isConstructor() || str_starts_with($m->getName(), '__')) {
                continue;
            }
            $name = $m->getName();
            $has = false;
            foreach ($instances as $i) {
                foreach (['before', 'around', 'after'] as $k) {
                    $has = $has || method_exists($i, $k . ucfirst($name));
                }
            }
            if ($has) {
                $methods[] = Generated::override($m, 'return \\Zx\\Mg\\Interception::call(static::class, $this, %s, %s, fn (...$a) => parent::%s(...$a));');
            }
        }
        $short = substr($generated, strrpos($generated, '\\') + 1);
        eval('namespace Zx\\Mg\\Generated; class ' . $short . ' extends \\' . $class . " {\n" . implode("\n", $methods) . "\n}");

        return self::$made[$class] = $generated;
    }

    /** @param list<mixed> $args */
    public static function call(string $generated, object $subject, string $method, array $args, \Closure $original): mixed
    {
        $chain = [];
        foreach (self::$plugins[$generated] ?? [] as $i => $plugin) {
            if (Mg::takesPart(self::$modules[$generated][$i] ?? null)) {
                $chain[] = $plugin;
            }
        }
        $Method = ucfirst($method);
        $run = static function (int $i, array $args) use (&$run, $chain, $subject, $Method, $original): mixed {
            if ($i >= \count($chain)) {
                return $original(...$args);
            }
            $plugin = $chain[$i];
            if (method_exists($plugin, 'before' . $Method)) {
                $changed = $plugin->{'before' . $Method}($subject, ...$args);
                if (\is_array($changed)) {
                    $args = $changed;
                }
            }
            if (method_exists($plugin, 'around' . $Method)) {
                $proceed = static fn (...$a) => $run($i + 1, $a);
                $result = $plugin->{'around' . $Method}($subject, $proceed, ...$args);
            } else {
                $result = $run($i + 1, $args);
            }
            if (method_exists($plugin, 'after' . $Method)) {
                $result = $plugin->{'after' . $Method}($subject, $result, ...$args);
            }

            return $result;
        };

        return $run(0, $args);
    }
}

