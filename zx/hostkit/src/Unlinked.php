<?php declare(strict_types=1);

namespace Zx\Host;

/**
 * Something the plugin's code asked for has no counterpart outside the shop.
 * It is raised where the code uses it, so everything else keeps working.
 */
class Unlinked extends \RuntimeException
{
    public function __construct(string $message)
    {
        parent::__construct($message);
        // Said here, not where it is caught: plugin code often catches \Exception and goes on.
        Host::log('unlinked: ' . $message);
    }
}
