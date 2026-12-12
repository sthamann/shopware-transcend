<?php declare(strict_types=1);
// No extension code is executed here. The optional agent sees redacted, normalized AST slices.
use PhpParser\{Node, NodeVisitorAbstract, NodeTraverser, PrettyPrinter\Standard};
use PhpParser\Node\{Expr, Stmt, Scalar};

final class Projection extends NodeVisitorAbstract
{
    public array $literals = [];
    public bool $unsupported = false;

    public function enterNode(Node $node): ?Node
    {
        $node->setAttribute('comments', []);
        if ($node instanceof Scalar\String_) {
            $id = 'S' . count($this->literals);
            $this->literals[$id] = $node->value;
            return new Scalar\String_($id);
        }
        if ($node instanceof Scalar\InterpolatedString || $node instanceof Expr\ShellExec
            || $node instanceof Stmt\InlineHTML || $node instanceof Expr\Include_) {
            $this->unsupported = true;
        }
        return null;
    }
}

/** An independent tiny source interpreter. Reject any unmodelled expression or effect.
 * The accepted grammar uses one cart argument and literal amounts, calculated in EUR cents.
 */
function sourceExpression(Node $node, string $arg): array
{
    if ($node instanceof Expr\MethodCall && !$node->args && $node->var instanceof Expr\Variable
        && $node->var->name === $arg && $node->name instanceof Node\Identifier) {
        return [match ((string)$node->name) {
            'get_subtotal'=>'net', 'get_subtotal_tax'=>'tax',
            default=>throw new DomainException(),
        }];
    }
    if ($node instanceof Scalar\Int_ || $node instanceof Scalar\Float_) {
        $c = $node->value * 100;
        if ($c<0 || $c>100000000 || abs($c-round($c))>1e-8) throw new DomainException();
        return ['amount',(int)round($c)];
    }
    if ($node instanceof Expr\Variable && is_string($node->name) && $node->name !== $arg) {
        return ['var',$node->name];
    }
    if ($node instanceof Expr\BooleanNot) return ['not',sourceExpression($node->expr,$arg)];
    if ($node instanceof Expr\BinaryOp) {
        $op = $node->getOperatorSigil();
        if (in_array($op,['+','-','<','>','<=','>=','&&','||'],true)) {
            return [$op,sourceExpression($node->left,$arg),sourceExpression($node->right,$arg)];
        }
    }
    throw new DomainException();
}

function sourceBlock(array $statements, string $arg): array
{
    $ops=[];
    foreach ($statements as $s) {
        if ($s instanceof Stmt\Return_ && $s->expr === null) {
            $ops[]=['return'];
        } elseif ($s instanceof Stmt\If_ && !$s->elseifs) {
            $ops[]=['if',sourceExpression($s->cond,$arg),sourceBlock($s->stmts,$arg),sourceBlock($s->else->stmts ?? [],$arg)];
        } elseif ($s instanceof Stmt\Expression && ($e=$s->expr) instanceof Expr\Assign
            && $e->var instanceof Expr\Variable && is_string($e->var->name) && $e->var->name !== $arg) {
            $ops[]=['set',$e->var->name,sourceExpression($e->expr,$arg)];
        } elseif ($s instanceof Stmt\Expression && ($e=$s->expr) instanceof Expr\MethodCall
            && $e->var instanceof Expr\Variable && $e->var->name === $arg && $e->name instanceof Node\Identifier
            && (string)$e->name === 'add_fee' && in_array(count($e->args),[2,3],true)) {
            foreach ($e->args as $a) if (!$a instanceof Node\Arg || $a->name || $a->unpack || $a->byRef) throw new DomainException();
            $name=$e->args[0]->value;
            if (!$name instanceof Scalar\String_) throw new DomainException();
            $tax='none';
            if (isset($e->args[2])) {
                $flag=$e->args[2]->value;
                if (!$flag instanceof Expr\ConstFetch) throw new DomainException();
                $tax=match(strtolower((string)$flag->name)) {
                    'true'=>'goods', 'false'=>'none', default=>throw new DomainException(),
                };
            }
            $ops[]=['fee',$name->value,sourceExpression($e->args[1]->value,$arg),$tax];
        } else {
            throw new DomainException();
        }
    }
    return $ops;
}

function inspection(Node $method, Standard $printer): array
{
    $body=$method->stmts ?? [];
    $witness=null;
    try {
        $args=$method->getParams();
        if (count($args)===1 && !$args[0]->byRef && !$args[0]->variadic && is_string($args[0]->var->name)) {
            $witness=sourceBlock($body,$args[0]->var->name);
        }
    } catch (DomainException) {
        // Unmodelled paths require independent reference cases.
    }
    $redactor=new Projection();
    $safe=(new NodeTraverser($redactor))->traverse($body);
    return ['view'=>$redactor->unsupported ? null : $printer->prettyPrint($safe),
        'literals'=>$redactor->literals,'witness'=>$witness];
}
