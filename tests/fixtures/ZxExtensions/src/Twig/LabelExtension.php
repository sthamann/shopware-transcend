<?php declare(strict_types=1);

namespace Zx\Extensions\Twig;

use Twig\Extension\AbstractExtension;
use Twig\TwigFilter;
use Twig\TwigFunction;
use Twig\TwigTest;

final class LabelExtension extends AbstractExtension
{
    public function getFilters(): array
    {
        return [new TwigFilter('zx_label', [$this, 'label'], ['is_safe' => ['html']])];
    }

    public function getFunctions(): array
    {
        return [new TwigFunction('zx_badge', [$this, 'badge'])];
    }

    public function getTests(): array
    {
        return [new TwigTest('zx_heavy', [$this, 'heavy'])];
    }

    public function label(string $text): string
    {
        return '<span class="zx-label">' . htmlspecialchars($text) . '</span>';
    }

    public function badge(int $count): string
    {
        return $count > 9 ? '9+' : (string) $count;
    }

    public function heavy(float $weight): bool
    {
        return $weight > 30.0;
    }
}
