<?php declare(strict_types=1);

namespace Zx\Bus;

/** How a hook went: applied, or why not. Absent: the app is not installed or not active, the hook does not take part. */
final class Outcome
{
    /** @param array<string, mixed> $log */
    public function __construct(
        public readonly bool $ok,
        public readonly ?string $problem = null,
        public readonly mixed $returned = null,
        public readonly array $log = [],
        public readonly bool $absent = false
    ) {
    }
}
