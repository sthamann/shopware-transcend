<?php declare(strict_types=1);

/*
 * ZX analyzer: a plugin's PHP as facts.
 *
 *   php analyze.php <plugin-dir>   -> JSON on stdout
 *
 * Reads every PHP file under the plugin with nikic/php-parser (names resolved), and writes per class
 * what it is (extends, implements, typed properties) and per method what it does: every call with its
 * receiver and arguments, every `new`, every call to another method of the same class. A receiver is
 * described, not guessed: `$this->config` with the property's declared type, a parameter with its type,
 * a local variable with the type of the `new` or property it was assigned from, or the call it is the
 * result of. What those calls mean (a configuration read, a repository search, a change of the cart)
 * is decided by zx/logic.py, which also knows the return types of Shopware's methods.
 *
 * Nothing is executed. A file that does not parse is reported and skipped.
 */

use PhpParser\Node;
use PhpParser\Node\Expr;
use PhpParser\Node\Stmt;
use PhpParser\NodeTraverser;
use PhpParser\NodeVisitor\NameResolver;
use PhpParser\ParserFactory;

require __DIR__ . '/vendor/autoload.php';

$root = rtrim($argv[1] ?? '', '/');
if ($root === '' || !is_dir($root)) {
    fwrite(STDERR, "usage: php analyze.php <plugin-dir>\n");
    exit(2);
}

$parser = (new ParserFactory())->createForNewestSupportedVersion();
$out = ['parser' => 'nikic/php-parser', 'classes' => new stdClass(), 'errors' => []];
$classes = [];

$files = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS));
$paths = [];
foreach ($files as $file) {
    $path = $file->getPathname();
    $rel = substr($path, strlen($root) + 1);
    if (!str_ends_with($path, '.php') || preg_match('#(^|/)(vendor|node_modules|tests?|Test)/#', $rel)) {
        continue;
    }
    $paths[] = $rel;
}
sort($paths);

foreach ($paths as $rel) {
    try {
        $ast = $parser->parse((string) file_get_contents($root . '/' . $rel)) ?? [];
    } catch (PhpParser\Error $e) {
        $out['errors'][] = ['file' => $rel, 'message' => $e->getMessage()];
        continue;
    }
    $traverser = new NodeTraverser();
    $traverser->addVisitor(new NameResolver());
    $ast = $traverser->traverse($ast);
    foreach (find_classes($ast) as $class) {
        $name = $class->namespacedName ? $class->namespacedName->toString() : null;
        if ($name === null) {
            continue;
        }
        $classes[$name] = read_class($class, $rel);
    }
}
ksort($classes);
$out['classes'] = $classes ?: new stdClass();
// A literal the plugin writes may be bytes that are not UTF-8 or a float JSON has no word for: they are
// substituted, never a reason to say nothing about the whole plugin.
$json = json_encode($out, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_PRESERVE_ZERO_FRACTION
    | JSON_INVALID_UTF8_SUBSTITUTE | JSON_PARTIAL_OUTPUT_ON_ERROR);
if (json_last_error() !== JSON_ERROR_NONE) {
    fwrite(STDERR, 'analyze.php: ' . json_last_error_msg() . " (partial output)\n");
}
echo $json, "\n";

/** @return list<Stmt\ClassLike> */
function find_classes(array $nodes): array
{
    $found = [];
    foreach ($nodes as $node) {
        if ($node instanceof Stmt\Namespace_) {
            $found = array_merge($found, find_classes($node->stmts));
        } elseif ($node instanceof Stmt\Class_ || $node instanceof Stmt\Trait_ || $node instanceof Stmt\Enum_ || $node instanceof Stmt\Interface_) {
            $found[] = $node;
        }
    }

    return $found;
}

function type_name(?Node $type): ?string
{
    if ($type === null) {
        return null;
    }
    if ($type instanceof Node\NullableType) {
        return type_name($type->type);
    }
    if ($type instanceof Node\Name) {
        return $type->toString();
    }
    if ($type instanceof Node\Identifier) {
        return $type->toString();
    }
    if ($type instanceof Node\UnionType || $type instanceof Node\IntersectionType) {
        foreach ($type->types as $t) {
            $n = type_name($t);
            if ($n !== null && $n !== 'null') {
                return $n;
            }
        }
    }

    return null;
}

function read_class(Stmt\ClassLike $class, string $file): array
{
    $info = [
        'file' => $file,
        'line' => $class->getStartLine(),
        'kind' => strtolower(substr((new ReflectionClass($class))->getShortName(), 0, -1)),
        'extends' => null,
        'implements' => [],
        'attributes' => attributes($class->attrGroups),
        'constants' => new stdClass(),
        'properties' => new stdClass(),
        'methods' => new stdClass(),
    ];
    if ($class instanceof Stmt\Class_) {
        $info['abstract'] = $class->isAbstract();
        $info['extends'] = $class->extends?->toString();
        $info['implements'] = array_map(static fn ($n) => $n->toString(), $class->implements);
    } elseif ($class instanceof Stmt\Interface_) {
        $info['implements'] = array_map(static fn ($n) => $n->toString(), $class->extends);
    }
    $constants = [];
    $properties = [];
    $defaults = [];
    foreach ($class->stmts as $stmt) {
        if ($stmt instanceof Stmt\ClassConst) {
            foreach ($stmt->consts as $c) {
                $constants[$c->name->toString()] = literal($c->value);
            }
        } elseif ($stmt instanceof Stmt\Property) {
            foreach ($stmt->props as $p) {
                $properties[$p->name->toString()] = type_name($stmt->type);
                if ($p->default !== null && !$stmt->isStatic()) {
                    $defaults[$p->name->toString()] = literal($p->default);
                }
            }
        } elseif ($stmt instanceof Stmt\ClassMethod && $stmt->name->toString() === '__construct') {
            foreach ($stmt->params as $param) {
                if ($param->flags !== 0 && $param->var instanceof Expr\Variable && is_string($param->var->name)) {
                    $properties[$param->var->name] = type_name($param->type);
                }
            }
        }
    }
    // `$this->x = $x;` in the constructor gives an untyped property the type of the parameter
    foreach ($class->stmts as $stmt) {
        if ($stmt instanceof Stmt\ClassMethod && $stmt->name->toString() === '__construct' && $stmt->stmts) {
            $params = [];
            foreach ($stmt->params as $param) {
                if ($param->var instanceof Expr\Variable && is_string($param->var->name)) {
                    $params[$param->var->name] = type_name($param->type);
                }
            }
            foreach ($stmt->stmts as $s) {
                if ($s instanceof Stmt\Expression && $s->expr instanceof Expr\Assign
                    && $s->expr->var instanceof Expr\PropertyFetch && $s->expr->var->var instanceof Expr\Variable
                    && $s->expr->var->var->name === 'this' && $s->expr->var->name instanceof Node\Identifier
                    && $s->expr->expr instanceof Expr\Variable && is_string($s->expr->expr->name)) {
                    $prop = $s->expr->var->name->toString();
                    if (($properties[$prop] ?? null) === null) {
                        $properties[$prop] = $params[$s->expr->expr->name] ?? null;
                    }
                }
            }
        }
    }
    $info['constants'] = $constants ?: new stdClass();
    $info['properties'] = $properties ?: new stdClass();
    $info['defaults'] = $defaults ?: new stdClass();
    // constructor parameters in order: services.xml passes arguments by position
    $methods = [];
    foreach ($class->stmts as $stmt) {
        if ($stmt instanceof Stmt\ClassMethod) {
            $methods[$stmt->name->toString()] = (new MethodReader($properties, $constants))->read($stmt);
        }
    }
    $info['methods'] = $methods ?: new stdClass();

    return $info;
}

function attributes(array $groups): array
{
    $found = [];
    foreach ($groups as $group) {
        foreach ($group->attrs as $attr) {
            $args = [];
            foreach ($attr->args as $i => $arg) {
                $args[$arg->name ? $arg->name->toString() : (string) $i] = literal($arg->value);
            }
            $found[] = ['name' => $attr->name->toString(), 'args' => $args ?: new stdClass()];
        }
    }

    return $found;
}

/** A value as far as it is known without running anything; null otherwise. */
function literal(Node $e): mixed
{
    if ($e instanceof Node\Scalar\String_) {
        return $e->value;
    }
    if ($e instanceof Node\Scalar\Int_ || $e instanceof Node\Scalar\Float_) {
        return $e->value;
    }
    if ($e instanceof Expr\UnaryMinus) {
        $v = literal($e->expr);

        return is_int($v) || is_float($v) ? -$v : null;
    }
    if ($e instanceof Expr\ConstFetch) {
        $n = strtolower($e->name->toString());

        return ['true' => true, 'false' => false, 'null' => null][$n] ?? ['const' => $e->name->toString()];
    }
    if ($e instanceof Expr\ClassConstFetch && $e->class instanceof Node\Name && $e->name instanceof Node\Identifier) {
        if ($e->name->toString() === 'class') {
            return ['class' => $e->class->toString()];
        }

        return ['const' => $e->class->toString() . '::' . $e->name->toString()];
    }
    if ($e instanceof Expr\Array_) {
        $items = [];
        $keys = [];
        foreach ($e->items as $item) {
            if ($item === null) {
                continue;
            }
            $items[] = literal($item->value);
            $keys[] = $item->key === null ? null : literal($item->key);
        }
        // a map keeps its keys alongside (options of a Twig filter, a rule's constraints by field)
        if (array_filter($keys, static fn ($k) => $k !== null) !== []) {
            return ['array' => $items, 'keys' => $keys];
        }

        return ['array' => $items];
    }
    // a callable of the object itself, written as [$this, 'm'] (the array above), $this->m(...), or
    // fn ($a, $b) => $this->m($a, $b) / function ($a) { return $this->m($a); }: the same [this, 'm']
    if ($e instanceof Expr\MethodCall && $e->var instanceof Expr\Variable && $e->var->name === 'this'
        && $e->name instanceof Node\Identifier && $e->isFirstClassCallable()) {
        return ['array' => [null, $e->name->toString()]];
    }
    if ($e instanceof Expr\ArrowFunction || $e instanceof Expr\Closure) {
        $body = $e instanceof Expr\ArrowFunction ? $e->expr
            : (count($e->stmts) === 1 && $e->stmts[0] instanceof Stmt\Return_ ? $e->stmts[0]->expr : null);
        if ($body instanceof Expr\MethodCall && $body->var instanceof Expr\Variable && $body->var->name === 'this'
            && $body->name instanceof Node\Identifier && !$body->isFirstClassCallable()) {
            $params = array_map(static fn ($p) => $p->var instanceof Expr\Variable ? $p->var->name : null, $e->params);
            $args = array_map(static fn ($a) => $a instanceof Node\Arg && !$a->unpack && $a->name === null
                && $a->value instanceof Expr\Variable ? $a->value->name : false, $body->args);
            if ($args === $params) {
                return ['array' => [null, $body->name->toString()]];
            }
        }

        return null;
    }
    if ($e instanceof Expr\StaticCall && $e->class instanceof Node\Name && strtolower(ltrim($e->class->toString(), '\\')) === 'closure'
        && $e->name instanceof Node\Identifier && $e->name->toString() === 'fromCallable' && isset($e->args[0]) && $e->args[0] instanceof Node\Arg) {
        return literal($e->args[0]->value);
    }
    if ($e instanceof Expr\BinaryOp\Concat) {
        $l = literal($e->left);
        $r = literal($e->right);
        if (is_string($l) && is_string($r)) {
            return $l . $r;
        }

        return ['concat' => [$l, $r]];
    }

    return null;
}

final class MethodReader
{
    /** @var array<string, ?string> variable -> type */
    private array $vars = [];

    /** @var array<string, string> variable -> what it was assigned from, for criteria and the like */
    private array $origins = [];

    private array $calls = [];

    private array $news = [];

    private array $internal = [];

    private array $returns = [];

    public function __construct(private readonly array $properties, private readonly array $constants)
    {
    }

    public function read(Stmt\ClassMethod $method): array
    {
        $params = [];
        foreach ($method->params as $param) {
            if ($param->var instanceof Expr\Variable && is_string($param->var->name)) {
                $params[$param->var->name] = type_name($param->type);
                $this->vars[$param->var->name] = type_name($param->type);
            }
        }
        $this->walk($method->stmts ?? []);

        return [
            'first' => self::first($method),
            'guards' => self::guards($method),
            'line' => $method->getStartLine(),
            'end' => $method->getEndLine(),
            'visibility' => $method->isPublic() ? 'public' : ($method->isProtected() ? 'protected' : 'private'),
            'static' => $method->isStatic(),
            'params' => $params ?: new stdClass(),
            'returns' => type_name($method->returnType),
            'attributes' => attributes($method->attrGroups),
            'calls' => $this->calls,
            'new' => $this->news,
            'internal' => array_values(array_unique($this->internal)),
            'returnValues' => $this->returns,
        ];
    }

    /**
     * The method's first statement, when it hands on to a service it holds: `$this->x->m($a, $b)`,
     * `return $this->x->m(...)` or `$this->getDecorated()->m(...)`. A decorator that does this calls
     * its inner service first, with the arguments it got (when they are the same variables).
     */
    private static function first(Stmt\ClassMethod $method): ?array
    {
        $stmt = ($method->stmts ?? [])[0] ?? null;
        $expr = $stmt instanceof Stmt\Expression || $stmt instanceof Stmt\Return_ ? $stmt->expr : null;
        if (!$expr instanceof Expr\MethodCall || !$expr->name instanceof Node\Identifier) {
            return null;
        }
        $on = $expr->var;
        if ($on instanceof Expr\PropertyFetch && $on->var instanceof Expr\Variable && $on->var->name === 'this' && $on->name instanceof Node\Identifier) {
            $holder = $on->name->toString();
        } elseif ($on instanceof Expr\MethodCall && $on->var instanceof Expr\Variable && $on->var->name === 'this'
            && $on->name instanceof Node\Identifier && $on->name->toString() === 'getDecorated' && $on->args === []) {
            $holder = '@getDecorated';
        } else {
            return null;
        }
        $args = [];
        foreach ($expr->args as $arg) {
            $args[] = $arg instanceof Node\Arg && !$arg->unpack && !$arg->byRef && $arg->name === null
                && $arg->value instanceof Expr\Variable && is_string($arg->value->name) ? $arg->value->name : null;
        }

        return ['holder' => $holder, 'method' => $expr->name->toString(), 'args' => $args, 'returns' => $stmt instanceof Stmt\Return_];
    }

    /**
     * What must hold for the method to do anything: the leading `if (...) return;` statements, read as
     * requirements. `if (!$event->isMainRequest() || $request->attributes->get('_route') !== 'api.clone') return;`
     * gives [{kind: main}, {kind: route, value: api.clone}]. A condition that is not understood is left
     * out: the requirements found are each necessary, never sufficient.
     *
     * @return list<array{kind: string, value?: string}>
     */
    private static function guards(Stmt\ClassMethod $method): array
    {
        $out = [];
        self::$assigned = [];
        foreach ($method->stmts ?? [] as $stmt) {
            if ($stmt instanceof Stmt\Expression && $stmt->expr instanceof Expr\Assign) {
                // $request = $event->getRequest(); before or between the guards: read through it
                if ($stmt->expr->var instanceof Expr\Variable && \is_string($stmt->expr->var->name)) {
                    self::$assigned[$stmt->expr->var->name] = $stmt->expr->expr;
                }
                continue;
            }
            if (!$stmt instanceof Stmt\If_ || $stmt->elseifs !== [] || $stmt->else !== null || !self::leaves($stmt->stmts)) {
                break;
            }
            foreach (self::disjuncts($stmt->cond) as $term) {
                $need = self::requirement($term, true);
                if ($need !== null) {
                    $out[] = $need;
                }
            }
        }

        return array_values(array_unique($out, SORT_REGULAR));
    }

    /** @var array<string, Expr> the variables assigned before a guard, by name */
    private static array $assigned = [];

    /** A variable assigned before the guard, as what was assigned to it. */
    private static function through(?Node $e): ?Node
    {
        $seen = 0;
        while ($e instanceof Expr\Variable && \is_string($e->name) && isset(self::$assigned[$e->name]) && $seen++ < 8) {
            $e = self::$assigned[$e->name];
        }

        return $e;
    }

    /** @param list<Node\Stmt> $stmts */
    private static function leaves(array $stmts): bool
    {
        return count($stmts) === 1 && ($stmts[0] instanceof Stmt\Return_
            || ($stmts[0] instanceof Stmt\Expression && $stmts[0]->expr instanceof Expr\Throw_));
    }

    /** @return list<Expr> */
    private static function disjuncts(Expr $e): array
    {
        if ($e instanceof Expr\BinaryOp\BooleanOr || $e instanceof Expr\BinaryOp\LogicalOr) {
            return [...self::disjuncts($e->left), ...self::disjuncts($e->right)];
        }

        return [$e];
    }

    /**
     * The requirement a term of the leaving condition stands for. $negated is true where the method
     * leaves when the term holds (the term as written), false under a `!`.
     */
    private static function requirement(Expr $term, bool $negated): ?array
    {
        if ($term instanceof Expr\BooleanNot) {
            return self::requirement($term->expr, !$negated);
        }
        $equal = null;
        if ($term instanceof Expr\BinaryOp\NotIdentical || $term instanceof Expr\BinaryOp\NotEqual) {
            $equal = $negated;          // leaves when they differ: requires them equal
        } elseif ($term instanceof Expr\BinaryOp\Identical || $term instanceof Expr\BinaryOp\Equal) {
            $equal = !$negated;
        }
        if ($equal !== null) {
            if (!$equal) {
                return null;
            }
            [$value, $other] = $term->right instanceof Node\Scalar\String_ ? [$term->right->value, $term->left]
                : ($term->left instanceof Node\Scalar\String_ ? [$term->left->value, $term->right] : [null, null]);
            if ($value === null) {
                return null;
            }
            $other = self::through($other);
            if (self::reads($other, 'getPathInfo')) {
                return ['kind' => 'path', 'value' => $value];
            }
            if ($other instanceof Expr\MethodCall && $other->name instanceof Node\Identifier && $other->name->toString() === 'get'
                && isset($other->args[0]) && $other->args[0] instanceof Node\Arg && $other->args[0]->value instanceof Node\Scalar\String_
                && $other->args[0]->value->value === '_route') {
                return ['kind' => 'route', 'value' => $value];
            }

            return null;
        }
        if ($negated) {
            return null;                // leaves when something holds: says nothing about what must hold
        }
        if ($term instanceof Expr\MethodCall && $term->name instanceof Node\Identifier && $term->name->toString() === 'isMainRequest') {
            return ['kind' => 'main'];
        }
        // str_contains($response->headers->get('Content-Type'), 'text/html'): responses of that type only
        if ($term instanceof Expr\FuncCall && $term->name instanceof Node\Name && \in_array($term->name->toString(), ['str_contains', 'str_starts_with'], true)
            && isset($term->args[0], $term->args[1]) && $term->args[0] instanceof Node\Arg && $term->args[1] instanceof Node\Arg
            && $term->args[1]->value instanceof Node\Scalar\String_) {
            $subject = self::through($term->args[0]->value);
            if ($subject instanceof Expr\MethodCall && $subject->name instanceof Node\Identifier && $subject->name->toString() === 'get'
                && isset($subject->args[0]) && $subject->args[0] instanceof Node\Arg && $subject->args[0]->value instanceof Node\Scalar\String_
                && strtolower($subject->args[0]->value->value) === 'content-type') {
                return ['kind' => 'contentType', 'value' => $term->args[1]->value->value];
            }
        }
        if ($term instanceof Expr\FuncCall && $term->name instanceof Node\Name && in_array($term->name->toString(), ['str_starts_with', 'strpos'], true)
            && isset($term->args[0], $term->args[1]) && $term->args[1] instanceof Node\Arg && $term->args[1]->value instanceof Node\Scalar\String_
            && $term->args[0] instanceof Node\Arg && self::reads($term->args[0]->value, 'getPathInfo') && $term->name->toString() === 'str_starts_with') {
            return ['kind' => 'pathPrefix', 'value' => $term->args[1]->value->value];
        }

        return null;
    }

    private static function reads(?Node $e, string $method): bool
    {
        $e = self::through($e);
        while ($e instanceof Expr\MethodCall || $e instanceof Expr\NullsafeMethodCall || $e instanceof Expr\FuncCall) {
            if (!$e instanceof Expr\FuncCall && $e->name instanceof Node\Identifier && $e->name->toString() === $method) {
                return true;
            }
            if ($e instanceof Expr\FuncCall) {
                $e = isset($e->args[0]) && $e->args[0] instanceof Node\Arg ? $e->args[0]->value : null;
            } else {
                $e = $e->var;
            }
            $e = self::through($e);
        }

        return false;
    }

    private function walk(mixed $nodes): void
    {
        if (!$nodes instanceof Node && !is_array($nodes)) {
            return;
        }
        if ($nodes instanceof Node) {
            $nodes = [$nodes];
        }
        foreach ($nodes as $node) {
            if (!$node instanceof Node) {
                continue;
            }
            $this->visit($node);
        }
    }

    private function visit(Node $node): void
    {
        if ($node instanceof Expr\Assign && $node->var instanceof Expr\Variable && is_string($node->var->name)) {
            $this->walk($node->expr);
            $this->vars[$node->var->name] = $this->typeOf($node->expr);
            $this->origins[$node->var->name] = $this->describe($node->expr);

            return;
        }
        if ($node instanceof Stmt\Foreach_ && $node->valueVar instanceof Expr\Variable && is_string($node->valueVar->name)) {
            $this->walk($node->expr);
            $this->vars[$node->valueVar->name] = null;
            $this->origins[$node->valueVar->name] = ['kind' => 'element', 'of' => $this->describe($node->expr)];
            $this->walk($node->stmts);

            return;
        }
        if ($node instanceof Expr\Closure || $node instanceof Expr\ArrowFunction) {
            foreach ($node->params as $param) {
                if ($param->var instanceof Expr\Variable && is_string($param->var->name)) {
                    $this->vars[$param->var->name] = type_name($param->type);
                }
            }
            $this->walk($node instanceof Expr\Closure ? $node->stmts : $node->expr);

            return;
        }
        if ($node instanceof Stmt\Return_ && $node->expr !== null) {
            $this->returns[] = $this->describe($node->expr);
        }
        if ($node instanceof Expr\MethodCall || $node instanceof Expr\NullsafeMethodCall) {
            $this->walk($node->var);
            foreach ($node->args as $arg) {
                if ($arg instanceof Node\Arg) {
                    $this->walk($arg->value);
                }
            }
            $name = $node->name instanceof Node\Identifier ? $node->name->toString() : null;
            if ($node->var instanceof Expr\Variable && $node->var->name === 'this' && $name !== null) {
                $this->internal[] = $name;
            }
            $this->calls[] = [
                'line' => $node->getStartLine(),
                'method' => $name,
                'on' => $this->describe($node->var),
                'args' => $this->args($node->args),
            ];

            return;
        }
        if ($node instanceof Expr\StaticCall) {
            foreach ($node->args as $arg) {
                if ($arg instanceof Node\Arg) {
                    $this->walk($arg->value);
                }
            }
            $class = $node->class instanceof Node\Name ? $node->class->toString() : null;
            $name = $node->name instanceof Node\Identifier ? $node->name->toString() : null;
            if (in_array(strtolower((string) $class), ['self', 'static'], true) && $name !== null) {
                $this->internal[] = $name;
            }
            $this->calls[] = [
                'line' => $node->getStartLine(),
                'method' => $name,
                'on' => ['kind' => 'class', 'type' => $class],
                'args' => $this->args($node->args),
            ];

            return;
        }
        if ($node instanceof Expr\New_) {
            foreach ($node->args as $arg) {
                if ($arg instanceof Node\Arg) {
                    $this->walk($arg->value);
                }
            }
            if ($node->class instanceof Node\Name) {
                $this->news[] = ['line' => $node->getStartLine(), 'class' => $node->class->toString(), 'args' => $this->args($node->args)];
            }

            return;
        }
        if ($node instanceof Expr\FuncCall && $node->name instanceof Node\Name) {
            foreach ($node->args as $arg) {
                if ($arg instanceof Node\Arg) {
                    $this->walk($arg->value);
                }
            }
            $this->calls[] = [
                'line' => $node->getStartLine(),
                'method' => $node->name->toString(),
                'on' => ['kind' => 'function'],
                'args' => $this->args($node->args),
            ];

            return;
        }
        foreach ($node->getSubNodeNames() as $sub) {
            $this->walk($node->$sub);
        }
    }

    private function args(array $args): array
    {
        $out = [];
        foreach ($args as $arg) {
            if ($arg instanceof Node\Arg) {
                $out[] = $this->describe($arg->value);
            }
        }

        return $out;
    }

    private function typeOf(Expr $e): ?string
    {
        if ($e instanceof Expr\New_ && $e->class instanceof Node\Name) {
            return $e->class->toString();
        }
        if ($e instanceof Expr\Variable && is_string($e->name)) {
            return $this->vars[$e->name] ?? null;
        }
        if ($e instanceof Expr\PropertyFetch && $e->var instanceof Expr\Variable && $e->var->name === 'this' && $e->name instanceof Node\Identifier) {
            return $this->properties[$e->name->toString()] ?? null;
        }

        return null;
    }

    /** What an expression is, as far as it can be said without running it. */
    private function describe(Node $e): array
    {
        $value = literal($e);
        if ($value !== null || ($e instanceof Expr\ConstFetch && strtolower($e->name->toString()) === 'null')) {
            if (is_array($value) && isset($value['const']) && str_starts_with($value['const'], 'self::')) {
                $value = $this->constants[substr($value['const'], 6)] ?? $value;
            }

            return ['kind' => 'value', 'value' => $value];
        }
        if ($e instanceof Expr\Variable && is_string($e->name)) {
            if ($e->name === 'this') {
                return ['kind' => 'this'];
            }

            return ['kind' => 'var', 'name' => $e->name, 'type' => $this->vars[$e->name] ?? null] + (isset($this->origins[$e->name]) ? ['from' => $this->origins[$e->name]] : []);
        }
        if ($e instanceof Expr\PropertyFetch || $e instanceof Expr\NullsafePropertyFetch) {
            $name = $e->name instanceof Node\Identifier ? $e->name->toString() : null;
            if ($e->var instanceof Expr\Variable && $e->var->name === 'this') {
                return ['kind' => 'property', 'name' => $name, 'type' => $name !== null ? ($this->properties[$name] ?? null) : null];
            }

            return ['kind' => 'field', 'name' => $name, 'of' => $this->describe($e->var)];
        }
        if ($e instanceof Expr\MethodCall || $e instanceof Expr\NullsafeMethodCall) {
            return ['kind' => 'call', 'method' => $e->name instanceof Node\Identifier ? $e->name->toString() : null, 'on' => $this->describe($e->var), 'args' => $this->args($e->args)];
        }
        if ($e instanceof Expr\StaticCall) {
            return ['kind' => 'call', 'method' => $e->name instanceof Node\Identifier ? $e->name->toString() : null,
                'on' => ['kind' => 'class', 'type' => $e->class instanceof Node\Name ? $e->class->toString() : null], 'args' => $this->args($e->args)];
        }
        if ($e instanceof Expr\New_) {
            return ['kind' => 'new', 'type' => $e->class instanceof Node\Name ? $e->class->toString() : null, 'args' => $this->args($e->args)];
        }
        if ($e instanceof Expr\ArrayDimFetch) {
            return ['kind' => 'element', 'of' => $this->describe($e->var), 'key' => $e->dim ? $this->describe($e->dim) : null];
        }
        if ($e instanceof Expr\Cast) {
            return $this->describe($e->expr);
        }
        if ($e instanceof Expr\UnaryMinus) {
            return ['kind' => 'negate', 'of' => $this->describe($e->expr)];
        }
        if ($e instanceof Expr\BinaryOp\Coalesce || $e instanceof Expr\BinaryOp\LogicalOr || $e instanceof Expr\BinaryOp\BooleanOr) {
            return ['kind' => 'either', 'of' => [$this->describe($e->left), $this->describe($e->right)]];
        }
        if ($e instanceof Expr\Ternary) {
            return ['kind' => 'either', 'of' => [$this->describe($e->if ?? $e->cond), $this->describe($e->else)]];
        }
        if ($e instanceof Expr\FuncCall && $e->name instanceof Node\Name) {
            return ['kind' => 'call', 'method' => $e->name->toString(), 'on' => ['kind' => 'function'], 'args' => $this->args($e->args)];
        }
        if ($e instanceof Expr\Closure || $e instanceof Expr\ArrowFunction) {
            return ['kind' => 'closure'];
        }

        return ['kind' => 'expr', 'node' => (new ReflectionClass($e))->getShortName()];
    }
}
