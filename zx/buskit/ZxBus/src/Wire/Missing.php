<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** Stands for a service or handle that did not cross (see Opaque) while a tree is being built. */
final class Missing
{
    public function __construct(public readonly string $what)
    {
    }
}
