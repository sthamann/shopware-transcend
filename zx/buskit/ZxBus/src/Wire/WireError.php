<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** Something that cannot cross the wire, or a change that cannot be applied. Names the place. */
final class WireError extends \RuntimeException
{
    /** @param list<int|string> $path */
    public static function at(array $path, string $message): self
    {
        return new self(Path::show($path) . ': ' . $message);
    }
}
