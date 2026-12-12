<?php declare(strict_types=1);
// Only the parser runs. Never require extension files, instantiate their classes or resolve autoloaders.
use PhpParser\{Node,NodeFinder,NodeTraverser,ParserFactory,PrettyPrinter\Standard};
use PhpParser\NodeVisitor\NameResolver;
require __DIR__.'/vendor/autoload.php';
$inspect=in_array('--inspect',$argv,true);
if ($inspect) require __DIR__.'/inspection.php';
$parser=(new ParserFactory())->createForNewestSupportedVersion();
$finder=new NodeFinder;
$printer=new Standard;
$out=['methods'=>[], 'hooks'=>[], 'errors'=>[]];
foreach(json_decode(stream_get_contents(STDIN),true,flags:JSON_THROW_ON_ERROR) as $path=>$source){
    try {
        $nodes=(new NodeTraverser(new NameResolver))->traverse($parser->parse(base64_decode($source,true)) ?? []);
        $direct=[];
        if ($inspect) foreach ($nodes as $node) {
            if ($node instanceof Node\Stmt\Expression) $direct[]=$node->expr;
        }
        foreach($finder->findInstanceOf($nodes,Node\Expr\FuncCall::class) as $call){
            if(!($call->name instanceof Node\Name) || (string)$call->name!=='add_action' || count($call->args)<2)continue;
            $event=$call->args[0]->value;
            $fn=$call->args[1]->value;
            if($fn instanceof Node\Expr\Array_ && count($fn->items)===2)$fn=$fn->items[1]->value;
            if($event instanceof Node\Scalar\String_ && $fn instanceof Node\Scalar\String_){
                $out['hooks'][]=['name'=>$event->value,'callback'=>$fn->value,'file'=>$path,'line'=>$call->getStartLine()]
                    + ($inspect ? ['direct'=>in_array($call,$direct,true) && count($call->args)===2
                        && $call->args[1]->value === $fn && !$call->args[0]->name && !$call->args[1]->name
                        && !$call->args[0]->unpack && !$call->args[1]->unpack] : []);
            }
        }
        foreach($finder->findInstanceOf($nodes,Node\Stmt\Class_::class) as $class){
            if(!$class->name) continue;
            foreach($class->getMethods() as $method){
                $body=$method->stmts ?? [];
                $calls=[];
                foreach($finder->find($body,fn($n)=>$n instanceof Node\Expr\CallLike) as $call){
                    if(!($call instanceof Node\Expr\MethodCall || $call instanceof Node\Expr\FuncCall))continue;
                    // A first-class callable creates a reference without invoking the service.
                    if($call->isFirstClassCallable())continue;
                    $args=[];
                    foreach($call->getArgs() as $arg){
                        $a=$arg->value;
                        $args[]=$a instanceof Node\Scalar\String_ || $a instanceof Node\Scalar\Int_ || $a instanceof Node\Scalar\Float_ ? $a->value : null;
                    }
                    $calls[]=['name'=>$call->name instanceof Node\Identifier || $call->name instanceof Node\Name ? (string)$call->name : null,
                        'args'=>$args,'expr'=>$printer->prettyPrintExpr($call)];
                }
                $out['methods'][]=['file'=>$path,'class'=>(string)$class->namespacedName,'name'=>(string)$method->name,
                    'line'=>$method->getStartLine(),'body'=>$printer->prettyPrint($body),'calls'=>$calls] + ($inspect ? inspection($method,$printer) : []);
            }
        }
        foreach($finder->findInstanceOf($nodes,Node\Stmt\Function_::class) as $func){
            $out['methods'][]=['file'=>$path,'class'=>'','name'=>(string)$func->name,'line'=>$func->getStartLine(),
                'body'=>$printer->prettyPrint($func->stmts),'calls'=>[]] + ($inspect ? inspection($func,$printer) + ['global'=>in_array($func,$nodes,true)] : []);
        }
    } catch(Throwable $e){$out['errors'][$path]=$e->getMessage();}
}
echo json_encode($out, JSON_INVALID_UTF8_SUBSTITUTE|JSON_THROW_ON_ERROR);
