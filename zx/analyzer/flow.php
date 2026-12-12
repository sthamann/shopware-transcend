<?php declare(strict_types=1);

use PhpParser\{Node, NodeFinder};
use PhpParser\Node\{Expr, Stmt};

// Zero is exit. Positive addresses are one-based indexes, independent of source language.
// The adapter keeps lexical scope, objects, iterators and exception unwinding on the host.
final class ControlGraph
{
    private array $blocks = [];

    private function emit(string $op, Node $n, int $next = 0, ?int $otherwise = null): int
    {
        $block = ['op'=>$op, 'span'=>[$n->getStartFilePos(), $n->getEndFilePos()+1]];
        if ($op !== 'exit') $block['next'] = $next;
        if ($otherwise !== null) $block['otherwise'] = $otherwise;
        try {
            if ($op === 'branch') $block['value'] = exprOf($n);
            elseif ($n instanceof Stmt\Return_ && $n->expr) $block['value'] = exprOf($n->expr);
            elseif ($n instanceof Stmt\Expression && $n->expr instanceof Expr\Assign
                && $n->expr->var instanceof Expr\Variable && is_string($n->expr->var->name)) {
                $block['value'] = exprOf($n->expr->expr);
                $block['store'] = $n->expr->var->name;
            }
        } catch (DomainException) { /* opaque host expression */ }
        $this->blocks[] = $block;
        return count($this->blocks);
    }

    private function sequence(array $stmts, int $tail): int
    {
        foreach (array_reverse($stmts) as $s) {
            if ($s instanceof Stmt\Nop) continue;
            if ($s instanceof Stmt\If_) {
                $no = $this->sequence($s->else->stmts ?? [], $tail);
                foreach (array_reverse($s->elseifs) as $alt) {
                    $no = $this->emit('branch', $alt->cond, $this->sequence($alt->stmts, $tail), $no);
                }
                $tail = $this->emit('branch', $s->cond, $this->sequence($s->stmts, $tail), $no);
            } elseif (($s instanceof Stmt\While_ || $s instanceof Stmt\Do_)
                && !(new NodeFinder)->findFirst($s->stmts, fn($n) => $n instanceof Stmt\Break_ || $n instanceof Stmt\Continue_)) {
                $test = $this->emit('branch', $s->cond, 0, $tail);
                $body = $this->sequence($s->stmts, $test);
                $this->blocks[$test-1]['next'] = $body;
                $tail = $s instanceof Stmt\Do_ ? $body : $test;
            } elseif ($s instanceof Stmt\Return_ || ($s instanceof Stmt\Expression && $s->expr instanceof Expr\Throw_)) {
                $tail = $this->emit('exit', $s);
            } else {
                // In particular, keep foreach by reference, switch and try/finally intact.
                $tail = $this->emit('run', $s, $tail);
            }
        }
        return $tail;
    }

    public function lower(Node $m): ?array
    {
        if (!$m->stmts || $m->byRef) return null;
        $unsafe = (new NodeFinder)->findFirst($m->stmts, static fn(Node $n) =>
            $n instanceof Stmt\Goto_ || $n instanceof Stmt\Label || $n instanceof Stmt\Static_
            || $n instanceof Stmt\Function_ || $n instanceof Stmt\ClassLike || $n instanceof Stmt\InlineHTML
            || $n instanceof Expr\Yield_ || $n instanceof Expr\YieldFrom || $n instanceof Expr\Eval_
            || $n instanceof Expr\Include_ || ($n instanceof Expr\Variable && !is_string($n->name))
            || ($n instanceof Expr\FuncCall && $n->name instanceof Node\Name
                && in_array(strtolower($n->name->getLast()), ['extract','get_defined_vars','compact'], true))
        );
        if ($unsafe) return null;
        $stmts = array_values(array_filter($m->stmts, fn($s) => !($s instanceof Stmt\Nop)));
        $entry = $this->sequence($stmts, 0);
        if (!$entry || count($this->blocks) > 4096) return null;
        return ['entry'=>$entry, 'blocks'=>$this->blocks,
            'span'=>[$stmts[0]->getStartFilePos(), $stmts[count($stmts)-1]->getEndFilePos()+1]];
    }
}
