<?php declare(strict_types=1);

namespace Zx\Bus\Hooks;

use Symfony\Component\VarExporter\ProxyHelper;

/**
 * Writes the shop's stand-in for a class of a plugin that the shop calls: a service under a tag
 * (document renderer, flow action, payment handler, CMS resolver, cart validator, tax provider, ...) or
 * a rule condition. The stand-in has the plugin's own class name, because the shop finds such classes
 * by name (a tax provider by its class, a rule in a stored payload, a payment method by its handler)
 * and because an object of it that crosses the wire is then built as the plugin's class in the host.
 *
 * A method that returns the same literal each time (getName, supports, requirements) is answered by
 * the stand-in itself; every other method the plugin's class has goes to the host.
 */
final class StandInWriter
{
    /**
     * @param list<string> $methods
     * @param array<string, mixed> $constants
     *
     * @return string the file
     */
    public static function service(string $class, string $type, array $methods, array $constants, string $directory, array $interfaces = [], array $defaults = [], array $shopInterfaces = []): string
    {
        $type = ltrim($type, '\\');
        $r = new \ReflectionClass($type);
        [$namespace, $short] = self::split($class);
        $lines = self::head($namespace, 'the plugin\'s ' . $type . ', answered by its app');
        // other interfaces of Shopware the plugin's class has (ApiContextRouteScopeDependant, ...): the shop asks for them by instanceof
        $extra = [];
        foreach ($shopInterfaces as $interface) {
            $interface = ltrim((string) $interface, '\\');
            if ($interface !== $type && interface_exists($interface) && !is_a($type, $interface, true)) {
                $extra[] = $interface;
            }
        }
        $own = [...$extra, ...self::names($interfaces)];
        $lines[] = 'class ' . $short . ($r->isInterface() ? ' implements \\' . implode(', \\', [$type, ...$own]) : ' extends \\' . $type . ($own !== [] ? ' implements \\' . implode(', \\', $own) : ''));
        $lines[] = '{';
        // a property of Shopware's class that the plugin's class sets by its default (allowedPaths of a route scope, ...)
        foreach ($defaults as $property => $value) {
            if (!\is_string($property) || !$r->hasProperty($property)) {
                continue;
            }
            $p = $r->getProperty($property);
            if ($p->isPrivate() || $p->isStatic() || $p->isReadOnly() || !self::plain($value)) {
                continue;
            }
            $lines[] = '    ' . ($p->isPublic() ? 'public' : 'protected') . ($p->getType() !== null ? ' ' . self::type((string) $p->getType()) : '') . ' $' . $property . ' = ' . var_export($value, true) . ';';
            $lines[] = '';
        }
        // the hook is a closure: the shop's container may build the stand-in while it compiles (route
        // scopes are), when the bus behind the hook cannot be made yet
        $lines[] = '    /** @param \\Closure(): \\' . TaggedHook::class . ' $zxHook */';
        $lines[] = '    public function __construct(private readonly \\Closure $zxHook)';
        $lines[] = '    {';
        $lines[] = '    }';
        $names = [];
        foreach ([$r, ...array_map(static fn (string $i) => new \ReflectionClass($i), $extra)] as $from) {
            foreach ($from->getMethods() as $method) {
                $names[$method->getName()] ??= $method;
            }
        }
        foreach ($names as $name => $method) {
            if ($method->isFinal() || $method->isPrivate() || $method->isConstructor() || $method->isDestructor() || str_starts_with($name, '__')) {
                continue;
            }
            $returns = self::returns($method);
            if (\array_key_exists($name, $constants)) {
                $body = $returns ? 'return ' . var_export($constants[$name], true) . ';' : 'return;';
            } elseif ($method->isStatic()) {
                if (!$method->isAbstract()) {
                    continue;
                }
                $body = 'throw new \LogicException(' . var_export($class . '::' . $name . ' is static and not a literal: the shop cannot ask the app for it', true) . ');';
            } elseif (\in_array($name, $methods, true)) {
                $body = ($returns ? 'return ' : '') . '($this->zxHook)()->call(__FUNCTION__, \func_get_args());';
            } elseif ($method->isAbstract()) {
                $body = 'throw new \LogicException(' . var_export($class . ' has no ' . $name, true) . ');';
            } else {
                continue; // Shopware's own implementation stands
            }
            $lines[] = '';
            $lines[] = '    ' . ProxyHelper::exportSignature($method, true);
            $lines[] = '    {';
            $lines[] = '        ' . $body;
            $lines[] = '    }';
        }
        // the methods of the plugin's own interfaces that Shopware's type does not have: asked of the host
        foreach (self::interfaceMethods($interfaces) as $name => $info) {
            if (isset($names[$name])) {
                continue;
            }
            $lines = [...$lines, ...self::method($class, $name, $info, '($this->zxHook)()->call(__FUNCTION__, \\func_get_args())')];
        }
        $lines[] = '}';

        return self::save($class, $lines, $directory);
    }

    /**
     * The plugin's own interfaces, as interfaces of the same name in the shop: what the stand-in is
     * `instanceof`. Their methods keep the plugin's signatures; a type that only the plugin has is a
     * name in a signature, which PHP does not load. Loaded only where the shop has no such interface.
     *
     * @param list<array{name: string, extends?: list<string>, methods?: array<string, array<string, mixed>>}> $interfaces
     *
     * @return array<string, string> interface => file
     */
    public static function interfaces(array $interfaces, string $directory): array
    {
        $files = [];
        foreach ($interfaces as $interface) {
            $name = ltrim((string) ($interface['name'] ?? ''), '\\');
            [$namespace, $short] = self::split($name);
            $lines = self::head($namespace, 'an interface of the plugin, so that its stand-ins are what its classes are');
            $extends = array_map(static fn ($e) => '\\' . ltrim((string) $e, '\\'), (array) ($interface['extends'] ?? []));
            $lines[] = 'interface ' . $short . ($extends !== [] ? ' extends ' . implode(', ', $extends) : '');
            $lines[] = '{';
            foreach ((array) ($interface['methods'] ?? []) as $method => $info) {
                if (!preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/', (string) $method)) {
                    continue;
                }
                $lines[] = '    ' . self::signature((string) $method, (array) $info) . ';';
            }
            $lines[] = '}';
            $files[$name] = self::save($name, $lines, $directory);
        }

        return $files;
    }

    private static function plain(mixed $value): bool
    {
        if (\is_array($value)) {
            foreach ($value as $v) {
                if (!self::plain($v)) {
                    return false;
                }
            }

            return true;
        }

        return $value === null || \is_scalar($value);
    }

    /** @param list<array<string, mixed>> $interfaces @return list<string> */
    private static function names(array $interfaces): array
    {
        $out = [];
        foreach ($interfaces as $interface) {
            $name = ltrim((string) ($interface['name'] ?? ''), '\\');
            if (preg_match('/^[A-Za-z_][A-Za-z0-9_\\\\]*$/', $name)) {
                $out[] = $name;
            }
        }

        return array_values(array_unique($out));
    }

    /** @param list<array<string, mixed>> $interfaces @return array<string, array<string, mixed>> */
    private static function interfaceMethods(array $interfaces): array
    {
        $out = [];
        foreach ($interfaces as $interface) {
            foreach ((array) ($interface['methods'] ?? []) as $method => $info) {
                if (preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/', (string) $method) && !str_starts_with((string) $method, '__')) {
                    $out[(string) $method] ??= (array) $info;
                }
            }
        }

        return $out;
    }

    /** @param array<string, mixed> $info @return list<string> */
    private static function method(string $class, string $name, array $info, string $call): array
    {
        $type = (string) ($info['returns'] ?? '');
        $returns = !\in_array(strtolower(ltrim($type, '?')), ['void', 'never'], true);
        // an unanswered call is null: a scalar return type gets its empty value, not a TypeError
        $cast = ['bool' => '(bool) ', 'int' => '(int) ', 'float' => '(float) ', 'string' => '(string) ', 'array' => '(array) '][strtolower($type)] ?? '';
        $body = !empty($info['static'])
            ? 'throw new \\LogicException(' . var_export($class . '::' . $name . ' is static: the shop cannot ask the app for it', true) . ');'
            : ($returns ? 'return ' . $cast : '') . ($cast !== '' ? '(' . $call . ')' : $call) . ';';

        return ['', '    ' . self::signature($name, $info), '    {', '        ' . $body, '    }'];
    }

    /** A method's signature from the plugin's code: parameter and return types as written. @param array<string, mixed> $info */
    private static function signature(string $name, array $info): string
    {
        $params = [];
        foreach ((array) ($info['params'] ?? []) as $param => $type) {
            if (!preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/', (string) $param)) {
                continue;
            }
            $params[] = ltrim(self::type($type) . ' $' . $param);
        }
        $returns = self::type($info['returns'] ?? null);

        return 'public ' . (!empty($info['static']) ? 'static ' : '') . 'function ' . $name . '(' . implode(', ', $params) . ')' . ($returns !== '' ? ': ' . $returns : '');
    }

    private static function type(mixed $type): string
    {
        if (!\is_string($type) || trim($type) === '') {
            return '';
        }
        $nullable = str_starts_with($type, '?');
        $parts = [];
        foreach (preg_split('/([|&])/', ltrim($type, '?'), -1, \PREG_SPLIT_DELIM_CAPTURE) ?: [] as $part) {
            $part = trim($part);
            if ($part === '|' || $part === '&') {
                $parts[] = $part;
            } elseif (\in_array(strtolower($part), ['int', 'float', 'string', 'bool', 'array', 'callable', 'iterable', 'object', 'mixed', 'void', 'null', 'never', 'static', 'self', 'false', 'true', 'parent'], true)) {
                $parts[] = strtolower($part);
            } elseif (preg_match('/^\\\\?[A-Za-z_][A-Za-z0-9_\\\\]*$/', $part)) {
                $parts[] = '\\' . ltrim($part, '\\');
            } else {
                return '';
            }
        }

        return ($nullable ? '?' : '') . implode('', $parts);
    }

    /**
     * A rule condition: the plugin's rule name and fields, its match asked of the host.
     *
     * @param array<string, string|null> $properties
     */
    public static function rule(string $class, string $name, array $properties, string $directory, array $interfaces = []): string
    {
        [$namespace, $short] = self::split($class);
        $lines = self::head($namespace, 'the plugin\'s rule condition ' . $name . ', matched by its app');
        $own = self::names($interfaces);
        $lines[] = 'class ' . $short . ' extends \\' . BusRule::class . ($own !== [] ? ' implements \\' . implode(', \\', $own) : '');
        $lines[] = '{';
        $lines[] = '    public const RULE_NAME = ' . var_export($name, true) . ';';
        $base = (new \ReflectionClass(\Shopware\Core\Framework\Rule\Rule::class));
        foreach ($properties as $property => $type) {
            if (!preg_match('/^[A-Za-z_][A-Za-z0-9_]*$/', (string) $property) || $base->hasProperty((string) $property)) {
                continue;
            }
            $lines[] = '';
            $lines[] = '    protected $' . $property . ';';
        }
        $rule = new \ReflectionClass(BusRule::class);
        foreach (self::interfaceMethods($interfaces) as $method => $info) {
            if (!$rule->hasMethod($method)) {
                $lines = [...$lines, ...self::method($class, $method, $info, '$this->zxCall(__FUNCTION__, \\func_get_args())')];
            }
        }
        $lines[] = '}';

        return self::save($class, $lines, $directory);
    }

    /** @return array{0: string, 1: string} */
    private static function split(string $class): array
    {
        $class = ltrim($class, '\\');
        $at = strrpos($class, '\\');
        if ($at === false || !preg_match('/^[A-Za-z_][A-Za-z0-9_\\\\]*$/', $class)) {
            throw new \InvalidArgumentException('not a class name: ' . $class);
        }

        return [substr($class, 0, $at), substr($class, $at + 1)];
    }

    /** @return list<string> */
    private static function head(string $namespace, string $what): array
    {
        return ['<?php declare(strict_types=1);', '', 'namespace ' . $namespace . ';', '', '// Generated by the ZX bus: ' . $what . '.', ''];
    }

    private static function returns(\ReflectionMethod $method): bool
    {
        $type = $method->getReturnType();

        return !($type instanceof \ReflectionNamedType && \in_array($type->getName(), ['void', 'never'], true));
    }

    /** @param list<string> $lines */
    private static function save(string $class, array $lines, string $directory): string
    {
        $file = rtrim($directory, '/') . '/standin/' . str_replace('\\', '_', ltrim($class, '\\')) . '.php';
        @mkdir(\dirname($file), 0775, true);
        file_put_contents($file, implode("\n", $lines) . "\n");

        return $file;
    }
}
