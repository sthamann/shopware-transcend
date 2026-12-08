<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Zx\Host\Refused;

/** Admin modules of the plugin. Not served yet. */
final class Admin
{
    public static function serve(string $method, string $path, string $query, array $headers, string $body): array
    {
        throw new Refused(501, 'The administration module of the plugin is not served by the host yet.');
    }
}
