<?php declare(strict_types=1);

namespace Zx\Host;

/**
 * Thrown inside a synchronous hook when the plugin asks the shop for something the shop has not
 * answered yet. The hook stops here; the host tells the shop what it needs, and the shop calls again
 * with the answer. Plugin code that catches it does not change that: what was asked is recorded.
 */
final class Pending extends \RuntimeException
{
}
