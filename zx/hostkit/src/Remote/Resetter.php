<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Contracts\Service\ResetInterface;
use Zx\Host\Host;

/** services_resetter: what one request or message read is forgotten, as between two requests of the host. */
final class Resetter implements ResetInterface
{
    public function reset(): void
    {
        Host::linker()->resetRequestState();
    }
}
