<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Twig\Environment;
use Twig\Loader\ArrayLoader;

/**
 * Templates are rendered in the shop, with the shop's theme. Here a render is only noted: which view,
 * with which variables. The note travels back and the shop renders it.
 */
class Twig extends Environment
{
    /** @var array<string, array{0: string, 1: array<string, mixed>}> marker -> [view, variables] */
    public array $renders = [];

    public function __construct()
    {
        parent::__construct(new ArrayLoader());
    }

    public function render($name, array $context = []): string
    {
        $marker = "\u{E000}zx-render-" . \count($this->renders) . "\u{E000}";
        $this->renders[$marker] = [(string) $name, $context];

        return $marker;
    }

    public function display($name, array $context = []): void
    {
        echo $this->render($name, $context);
    }
}
