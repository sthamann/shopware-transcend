<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Psr\Container\ContainerInterface;
use Shopware\Core\Content\Media\MediaUrlPlaceholderHandlerInterface;
use Shopware\Core\Content\Seo\SeoUrlPlaceholderHandlerInterface;
use Shopware\Core\Framework\Adapter\Twig\TemplateFinder;
use Shopware\Core\Framework\Routing\RequestTransformerInterface;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Symfony\Component\HttpFoundation\Request;
use Zx\Host\Host;

/**
 * What a controller reaches through its base class: the handful of services AbstractController and
 * StorefrontController look up by name.
 */
class Locator implements ContainerInterface
{
    /** @var array<string, object> */
    private array $made = [];

    public function has(string $id): bool
    {
        return \in_array($id, ['router', 'request_stack', 'http_kernel', 'twig', 'event_dispatcher', 'translator', 'parameter_bag',
            SystemConfigService::class, TemplateFinder::class, SeoUrlPlaceholderHandlerInterface::class,
            MediaUrlPlaceholderHandlerInterface::class, RequestTransformerInterface::class], true);
    }

    public function get(string $id): mixed
    {
        return $this->made[$id] ??= match ($id) {
            'http_kernel' => new Forwarder(),
            TemplateFinder::class => new Finder(),
            SeoUrlPlaceholderHandlerInterface::class => new class implements SeoUrlPlaceholderHandlerInterface {
                public function generate($name, array $parameters = []): string
                {
                    return Host::linker()->get('router')->generate($name, $parameters);
                }

                public function replace(string $content, string $host, SalesChannelContext $context): string
                {
                    return $content;
                }
            },
            MediaUrlPlaceholderHandlerInterface::class => new class implements MediaUrlPlaceholderHandlerInterface {
                public function replace(string $content): string
                {
                    return $content;
                }
            },
            RequestTransformerInterface::class => new class implements RequestTransformerInterface {
                public function transform(Request $request): Request
                {
                    return $request;
                }

                public function extractInheritableAttributes(Request $sourceRequest): array
                {
                    return [];
                }
            },
            default => Host::linker()->get($id),
        };
    }
}
