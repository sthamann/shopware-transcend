<?php declare(strict_types=1);

namespace Zx\Extensions\Rule;

/** The plugin's own view of its conditions: code of the plugin asks for it by this interface. */
interface WeightCondition
{
    public function describe(string $unit): string;
}
