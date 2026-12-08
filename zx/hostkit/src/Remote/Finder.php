<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\Adapter\Twig\TemplateFinder;

/** Which bundle a template comes from is decided where it is rendered: in the shop. */
class Finder extends TemplateFinder
{
    public function __construct()
    {
    }

    public function getTemplateName(string $template): string
    {
        return $template;
    }

    public function find(string $template, $ignoreMissing = false, ?string $source = null): string
    {
        return $template;
    }

    public function reset(): void
    {
    }
}
