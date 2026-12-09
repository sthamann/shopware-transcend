<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/**
 * An object of a class the receiver does not have: a class of the plugin, which runs in the host and is
 * not installed in the shop. The shop builds the nearest class it has (a struct, an entity, a
 * collection) and keeps the rest:
 *
 *   - the properties its class does not declare, readable as `$o->name`, `$o->getName()`, `$o['name']`
 *     (Twig's `o.name` takes the last);
 *   - the plugin class's own jsonSerialize() output, so the Store API and the storefront's JSON give
 *     what the plugin's class gives;
 *   - the class name, so the object goes back to the host as what it was.
 */
interface Foreign extends \ArrayAccess, \JsonSerializable
{
    /** properties of the built class that the foreign object keeps for itself */
    public const KEPT = [];

    public function zxClass(): string;

    /** @return array<string, mixed> every property, the built class's and the kept ones */
    public function zxProperties(): array;

    public function zxSet(string $key, mixed $value): void;

    public function zxDescribe(string $class, mixed $json): void;
}
