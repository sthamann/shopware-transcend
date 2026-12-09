<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;

/** What a receiver builds from a tree. */
interface Policy
{
    /**
     * The class to build for a class named in a tree, or a WireError.
     *
     * @param list<string> $types the parent classes and interfaces, when the sender sent them
     * @param list<int|string> $path
     */
    public function build(string $class, array $types, array $path): string;

    /** The definition the sender had: by its class where the receiver has it, else by the entity's name. */
    public function definition(string $entity, ?string $class = null): ?EntityDefinition;
}
