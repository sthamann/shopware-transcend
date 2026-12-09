<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;

/** For trees from one's own side: build every class that exists. */
final class Trusted implements Policy
{
    /** @param \Closure(string, ?string): ?EntityDefinition|null $definitions */
    public function __construct(private readonly ?\Closure $definitions = null)
    {
    }

    public function build(string $class, array $types, array $path): string
    {
        if (!class_exists($class)) {
            throw WireError::at($path, 'unknown class ' . $class);
        }

        return $class;
    }

    public function definition(string $entity, ?string $class = null): ?EntityDefinition
    {
        return $this->definitions !== null ? ($this->definitions)($entity, $class) : null;
    }
}
