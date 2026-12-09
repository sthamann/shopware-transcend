<?php declare(strict_types=1);

namespace Zx\Extensions\Routing;

use Shopware\Core\Framework\Routing\AbstractRouteScope;
use Symfony\Component\HttpFoundation\Request;

/** The route scope zx_note: paths under /zx-scope, for a request that says it is one. */
class NoteRouteScope extends AbstractRouteScope
{
    protected array $allowedPaths = ['zx-scope'];

    public function isAllowed(Request $request): bool
    {
        return $request->headers->get('x-zx-note') === 'yes';
    }

    public function getId(): string
    {
        return 'zx_note';
    }
}
