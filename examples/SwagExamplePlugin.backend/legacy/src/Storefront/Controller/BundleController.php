<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\Storefront\Controller;

use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Storefront\Controller\StorefrontController;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\Routing\Attribute\Route;

#[Route(defaults: ['_routeScope' => ['storefront']])]
class BundleController extends StorefrontController
{
    public function __construct(private readonly EntityRepository $bundleRepository)
    {
    }

    #[Route(path: '/bundle/{id}', name: 'frontend.swag.bundle.detail', methods: ['GET'])]
    public function detail(string $id, SalesChannelContext $context): Response
    {
        $bundle = $this->bundleRepository->search(new Criteria([$id]), $context->getContext())->first();

        return $this->renderStorefront('@SwagExamplePlugin/storefront/page/bundle/index.html.twig', ['bundle' => $bundle]);
    }

    #[Route(path: '/bundle/{id}/delete', name: 'frontend.swag.bundle.delete', methods: ['POST'], defaults: ['XmlHttpRequest' => true])]
    public function delete(string $id, Request $request, SalesChannelContext $context): JsonResponse
    {
        $this->bundleRepository->delete([['id' => $id]], $context->getContext());

        return new JsonResponse(['deleted' => $id]);
    }
}
