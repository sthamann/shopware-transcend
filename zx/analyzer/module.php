<?php declare(strict_types=1);
// Convert declarations into a portable procedure graph. Never load the extension.
use PhpParser\{Node, NodeFinder, NodeTraverser, ParserFactory};
use PhpParser\Node\{Expr, Stmt, Scalar};
use PhpParser\NodeVisitor\NameResolver;
require __DIR__.'/vendor/autoload.php';
require __DIR__.'/flow.php';

function unknown(Node $n): never {
    throw new DomainException($n->getType().' at line '.$n->getStartLine());
}
function variable(Node $n): string {
    if (!$n instanceof Expr\Variable || !is_string($n->name)) unknown($n);
    return $n->name;
}
function argsOf(Node $n): array {
    $out=[];
    foreach ($n->args as $arg) {
        if (!$arg instanceof Node\Arg || $arg->name || $arg->unpack || $arg->byRef) unknown($n);
        $out[]=exprOf($arg->value);
    }
    return $out;
}
function exprOf(Node $n): array {
    if ($n instanceof Scalar\Int_ || $n instanceof Scalar\String_ || $n instanceof Scalar\Float_) {
        if (is_float($n->value) && !is_finite($n->value)) unknown($n);
        if (is_string($n->value) && !preg_match('//u',$n->value)) unknown($n);
        return ['literal',$n->value];
    }
    if ($n instanceof Expr\Variable) return ['local',variable($n)];
    if ($n instanceof Expr\ConstFetch) {
        $v=strtolower((string)$n->name);
        if (in_array($v,['true','false','null'],true)) return ['literal',json_decode($v)];
        return ['import','constant:'.$n->name,[]];
    }
    if ($n instanceof Expr\ClassConstFetch && $n->class instanceof Node\Name && $n->name instanceof Node\Identifier)
        return ['import','constant:'.$n->class.'::'.$n->name,[]];
    if ($n instanceof Expr\ArrayDimFetch && $n->dim) return ['index',exprOf($n->var),exprOf($n->dim)];
    if ($n instanceof Expr\PropertyFetch && $n->name instanceof Node\Identifier)
        return ['index',exprOf($n->var),['literal',(string)$n->name]];
    if ($n instanceof Expr\Array_) {
        $list=[];$map=[];
        foreach ($n->items as $item) {
            if (!$item || $item->unpack || $item->byRef) unknown($n);
            if (!$item->key) $list[]=exprOf($item->value);
            elseif ($item->key instanceof Scalar\String_ && !is_numeric($item->key)) {
                if (isset($map[$item->key->value])) unknown($item);
                $map[$item->key->value]=exprOf($item->value);
            } else unknown($item);
        }
        if ($map && $list) unknown($n);
        return $map ? ['object',array_map(null,array_keys($map),array_values($map))] : ['list',$list];
    }
    if ($n instanceof Expr\BinaryOp) {
        $op=$n->getOperatorSigil();
        if (!in_array($op,['+','-','*','/','%','<','>','<=','>=','===','!==','&&','||','??','.'],true)) unknown($n);
        return ['binary',$op,exprOf($n->left),exprOf($n->right)];
    }
    if ($n instanceof Expr\BooleanNot) return ['not',exprOf($n->expr)];
    if ($n instanceof Expr\UnaryMinus) return ['binary','-',['literal',0],exprOf($n->expr)];
    if ($n instanceof Expr\Ternary && $n->if) return ['select',exprOf($n->cond),exprOf($n->if),exprOf($n->else)];
    if ($n instanceof Expr\FuncCall && $n->name instanceof Node\Name)
        return ['import','function:'.$n->name,argsOf($n)];
    if ($n instanceof Expr\MethodCall && $n->name instanceof Node\Identifier)
        return ['import','method:'.$n->name,[exprOf($n->var),...argsOf($n)]];
    if ($n instanceof Expr\StaticCall && $n->class instanceof Node\Name && $n->name instanceof Node\Identifier)
        return ['import','static:'.$n->class.'::'.$n->name,argsOf($n)];
    if ($n instanceof Expr\New_ && $n->class instanceof Node\Name)
        return ['import','new:'.$n->class,argsOf($n)];
    unknown($n);
}
function blockOf(array $body): array {
    $out=[];
    foreach ($body as $s) {
        if ($s instanceof Stmt\Nop) continue;
        if ($s instanceof Stmt\Return_) $out[]=['return',$s->expr?exprOf($s->expr):['literal',null]];
        elseif ($s instanceof Stmt\Expression) {
            $e=$s->expr;
            if ($e instanceof Expr\Assign) {
                if ($e->var instanceof Expr\ArrayDimFetch && !$e->var->dim)
                    $out[]=['append',variable($e->var->var),exprOf($e->expr)];
                else $out[]=['set',variable($e->var),exprOf($e->expr)];
            } elseif ($e instanceof Expr\AssignOp && ($op=match(true){$e instanceof Expr\AssignOp\Plus=>'+',$e instanceof Expr\AssignOp\Minus=>'-',$e instanceof Expr\AssignOp\Mul=>'*',$e instanceof Expr\AssignOp\Concat=>'.',default=>null})) {
                $out[]=['set',variable($e->var),['binary',$op,exprOf($e->var),exprOf($e->expr)]];
            } else $out[]=['eval',exprOf($e)];
        } elseif ($s instanceof Stmt\If_) {
            $rest=blockOf($s->else->stmts ?? []);
            foreach (array_reverse($s->elseifs) as $alt) $rest=[['if',exprOf($alt->cond),blockOf($alt->stmts),$rest]];
            $out[]=['if',exprOf($s->cond),blockOf($s->stmts),$rest];
        } elseif ($s instanceof Stmt\Foreach_ && !$s->byRef && !$s->keyVar)
            $out[]=['each',variable($s->valueVar),exprOf($s->expr),blockOf($s->stmts)];
        else unknown($s);
    }
    return $out;
}
// Even a host-only procedure keeps its structure, child order and exact source spans.
function syntaxTree(mixed $v): mixed {
    if (is_array($v)) return array_map('syntaxTree',$v);
    if (!$v instanceof Node) return $v;
    $node=['type'=>$v->getType(),'range'=>[$v->getStartFilePos(),$v->getEndFilePos()+1]];
    foreach ($v->getSubNodeNames() as $key) {
        $child=$v->$key;
        if ($child!==null && $child!==[]) $node['children'][$key]=syntaxTree($child);
    }
    return $node;
}

$parser=(new ParserFactory())->createForNewestSupportedVersion();
$finder=new NodeFinder;
$out=['procedures'=>[],'errors'=>[],'bindings'=>[]];
foreach(json_decode(stream_get_contents(STDIN),true,flags:JSON_THROW_ON_ERROR) as $path=>$source){
    try {
        $nodes=(new NodeTraverser(new NameResolver))->traverse($parser->parse(base64_decode($source,true)) ?? []);
        $tree=json_encode(syntaxTree($nodes),JSON_THROW_ON_ERROR|JSON_UNESCAPED_SLASHES|JSON_INVALID_UTF8_SUBSTITUTE);
        $out['trees'][$path]=base64_encode(gzencode($tree,6));
        $decl=[];
        foreach ($finder->findInstanceOf($nodes,Stmt\ClassLike::class) as $c) {
            if (!$c->name) continue;
            foreach ($c->getMethods() as $m) {
                if ($m->stmts!==null) $decl[]=[(string)$c->namespacedName.'::'.$m->name,$m];
            }
        }
        foreach ($finder->findInstanceOf($nodes,Stmt\Function_::class) as $m) $decl[]=[(string)$m->namespacedName,$m];
        foreach ($finder->findInstanceOf($nodes,Expr\FuncCall::class) as $call) {
            if (!$call->name instanceof Node\Name || !in_array((string)$call->name,['add_filter','add_action','add_shortcode'],true)) continue;
            $name=$call->args[0]->value ?? null;
            $callback=$call->args[1]->value ?? null;
            if ($callback instanceof Expr\Array_) $callback=$callback->items[1]->value ?? null;
            $out['bindings'][]=['file'=>$path,'line'=>$call->getStartLine(),'kind'=>(string)$call->name,
                'event'=>$name instanceof Scalar\String_?$name->value:null,
                'handler'=>$callback instanceof Scalar\String_?$callback->value:null];
        }
        foreach ($decl as [$symbol,$m]) {
            $p=['file'=>$path,'line'=>$m->getStartLine(),'range'=>[$m->getStartFilePos(),$m->getEndFilePos()+1],'symbol'=>$symbol,'params'=>[],'public'=>!($m instanceof Stmt\ClassMethod) || $m->isPublic()];
            try {
                if ($m->byRef || ($m instanceof Stmt\ClassMethod && strtolower((string)$m->name)==='__construct')) unknown($m);
                foreach ($m->getParams() as $param) {
                    if ($param->byRef || $param->variadic) unknown($param);
                    $p['params'][]=variable($param->var);
                }
                $p['body']=blockOf($m->stmts);
                if ($m->stmts && !in_array(strtolower($m->getReturnType() instanceof Node\Identifier?(string)$m->getReturnType():''),['void','never'],true)
                    && !str_starts_with((string)$m->name,'__')) $p['offset']=$m->stmts[0]->getStartFilePos();
            } catch (DomainException $e) { $p['hostReason']=$e->getMessage(); }
            $flow=(new ControlGraph)->lower($m);
            if ($flow) $p['flow']=$flow;
            $out['procedures'][]=$p;
        }
    } catch (Throwable $e) {$out['errors'][]=['file'=>$path,'message'=>$e->getMessage()];}
}
echo json_encode($out, JSON_THROW_ON_ERROR|JSON_INVALID_UTF8_SUBSTITUTE|JSON_UNESCAPED_SLASHES);
