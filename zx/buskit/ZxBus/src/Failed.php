<?php declare(strict_types=1);

namespace Zx\Bus;

/** The host could not be asked, or did not answer in a way the bus takes. */
final class Failed extends \RuntimeException
{
}
