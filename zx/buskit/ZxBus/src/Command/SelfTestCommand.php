<?php declare(strict_types=1);

namespace Zx\Bus\Command;

use Shopware\Core\Checkout\Cart\SalesChannel\CartService;
use Shopware\Core\Checkout\Cart\LineItem\LineItem;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\Framework\Struct\ArrayStruct;
use Shopware\Core\Framework\Uuid\Uuid;
use Shopware\Core\System\SalesChannel\Context\AbstractSalesChannelContextFactory;
use Shopware\Core\System\SalesChannel\Entity\SalesChannelRepository;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Shopware\Storefront\Page\Product\ProductPageLoader;
use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;
use Symfony\Component\HttpFoundation\Request;
use Zx\Bus\Wire\Changes;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\Tree;
use Zx\Bus\Wire\Trusted;

/**
 * The wire against real objects of this shop: a customer's context, a calculated cart, products with
 * their associations, a product page with its request. Each goes into a tree, is built again, and must
 * give the same tree. Then copies are changed the way code changes them, and the changes, applied to
 * the original, must make it equal to the copy.
 */
#[AsCommand(name: 'zx:bus:selftest', description: 'Round-trip real objects of this shop through the bus wire format')]
final class SelfTestCommand extends Command
{
    private int $failed = 0;

    public function __construct(
        private readonly AbstractSalesChannelContextFactory $contexts,
        private readonly EntityRepository $salesChannels,
        private readonly SalesChannelRepository $products,
        private readonly CartService $carts,
        private readonly DefinitionInstanceRegistry $registry,
        private readonly ?ProductPageLoader $pages = null,
        private readonly ?\Zx\Bus\Channel $channel = null,
        string $servicesFile = ''
    ) {
        parent::__construct();
        if (is_file($servicesFile)) {
            \Zx\Bus\Wire\Opaque::services((array) require $servicesFile);
        }
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        $channel = $this->salesChannels->search((new Criteria())->addFilter(new EqualsFilter('typeId', '8a243080f92e4c719546314b577cf82b'))->setLimit(1), Context::createDefaultContext())->first();
        $context = $this->contexts->create(Uuid::randomHex(), $channel->getId());
        $products = $this->products->search((new Criteria())->setLimit(5)->addAssociation('cover.media')->addAssociation('manufacturer')->addAssociation('properties.group'), $context)->getEntities();
        $cart = $this->carts->createNew($context->getToken());
        foreach ($products as $product) {
            if ($product->getChildCount() === 0) {
                $cart = $this->carts->add($cart, new LineItem($product->getId(), LineItem::PRODUCT_LINE_ITEM_TYPE, $product->getId(), 2), $context);
            }
        }
        $objects = ['context' => $context, 'cart' => $cart, 'products' => $products];
        if ($this->pages !== null && $products->first() !== null) {
            $request = Request::create('/detail/' . $products->first()->getId());
            $request->attributes->set('productId', $products->first()->getId());
            $request->attributes->set('sw-sales-channel-context', $context);
            try {
                $objects['page'] = $this->pages->load($request, $context);
            } catch (\Throwable $e) {
                $output->writeln('  (no product page: ' . $e->getMessage() . ')');
            }
        }

        $trusted = new Trusted(fn (string $e, ?string $c = null) => $this->definition($e, $c));
        foreach ($objects as $name => $object) {
            $started = hrtime(true);
            $tree = (new Tree())->node($object, [$name]);
            $json = (string) json_encode($tree, \JSON_PRESERVE_ZERO_FRACTION);
            $back = (new Rebuild($trusted))->value(json_decode($json, true), [$name]);
            $again = self::opaqueAsNull((new Tree())->node($back, [$name]));
            $tree = self::opaqueAsNull($tree);
            $ms = (hrtime(true) - $started) / 1e6;
            $this->check($output, sprintf('%-9s round trip  %7d bytes  %6.1f ms', $name, \strlen($json), $ms), $again == $tree, $tree, $again);
        }

        // changes: made on a copy, applied to the original
        $cases = [
            'add a line item' => function (array $c): void {
                $item = new LineItem('zx-test', LineItem::DISCOUNT_LINE_ITEM, null, 1);
                $item->setLabel('test');
                $c['cart']->getLineItems()->add($item);
            },
            'remove a line item' => fn (array $c) => $c['cart']->getLineItems()->remove((string) $c['cart']->getLineItems()->first()?->getId()),
            'change a line item\'s payload' => fn (array $c) => $c['cart']->getLineItems()->first()?->setPayloadValue('zx', ['n' => 7]),
            'add an extension to an entity' => fn (array $c) => $c['products']->first()->addExtension('zxTest', new ArrayStruct(['a' => 1, 'b' => [1.5, 'x']])),
            'share an object at a second place' => fn (array $c) => $c['products']->first()->addExtension('zxManufacturer', $c['products']->first()->getManufacturer()),
            'set a custom field' => fn (array $c) => $c['products']->first()->setCustomFields(['zx' => true] + ($c['products']->first()->getCustomFields() ?? [])),
            'sort a collection' => fn (array $c) => $c['products']->sort(fn ($a, $b) => strcmp((string) $b->getId(), (string) $a->getId())),
            'change the page' => fn (array $c) => isset($c['page']) ? $c['page']->addExtension('zxPage', new ArrayStruct(['n' => 1])) : null,
        ];
        foreach ($cases as $name => $change) {
            $tree = new Tree();
            $before = json_decode((string) json_encode($tree->roots($objects), \JSON_PRESERVE_ZERO_FRACTION), true);
            $rebuild = new Rebuild($trusted);
            $copy = $rebuild->roots($before);
            $change($copy);
            $started = hrtime(true);
            $ops = Changes::diff($before, $copy, $rebuild->paths);
            $wire = json_decode((string) json_encode($ops, \JSON_PRESERVE_ZERO_FRACTION), true);
            $original = (new Rebuild($trusted))->roots($before); // a fresh original, so the cases do not add up
            Changes::apply($original, $wire, $trusted);
            $ms = (hrtime(true) - $started) / 1e6;
            $want = json_decode((string) json_encode((new Tree())->roots($copy), \JSON_PRESERVE_ZERO_FRACTION), true);
            $got = json_decode((string) json_encode((new Tree())->roots($original), \JSON_PRESERVE_ZERO_FRACTION), true);
            $this->check($output, sprintf('%-36s %2d ops %6d bytes %5.1f ms', $name, \count($ops), \strlen((string) json_encode($ops)), $ms), $want === $got, $want, $got);
            if ($output->isVerbose()) {
                foreach ($ops as $op) {
                    $output->writeln('        ' . (isset($op['u']) ? 'unset ' : 'set   ') . implode('/', $op['p']));
                }
            }
        }

        if ($this->channel !== null && ($app = $input->getOption('app'))) {
            foreach ([
                ['api' => 'admin', 'method' => 'POST', 'path' => '/search/product', 'body' => ['limit' => 2, 'includes' => ['product' => ['id', 'stock']]]],
                ['api' => 'admin', 'method' => 'GET', 'path' => '/_action/system-config?domain=core.basicInformation'],
                ['api' => 'admin', 'method' => 'POST', 'path' => '/search/user', 'body' => ['limit' => 1]],
            ] as $call) {
                $started = hrtime(true);
                $answer = $this->channel->answer((string) $app, $call, false);
                $output->writeln(sprintf('      channel %s %-45s %d  %5.1f ms  %s', $call['method'], $call['path'], $answer['status'], (hrtime(true) - $started) / 1e6, substr((string) json_encode($answer['body']), 0, 90)));
            }
        }

        return $this->failed === 0 ? 0 : 1;
    }

    protected function configure(): void
    {
        $this->addOption('app', null, \Symfony\Component\Console\Input\InputOption::VALUE_REQUIRED, 'also answer Admin API calls as this app');
    }

    /** A service does not cross: the other side has null in its place. */
    private static function opaqueAsNull(mixed $node): mixed
    {
        if (!\is_array($node)) {
            return $node;
        }
        if (isset($node['x'])) {
            return null;
        }
        if (isset($node['r'])) {
            return ['r' => true]; // numbering shifts where a service took a number on one side only
        }
        unset($node['id']);
        $out = array_map([self::class, 'opaqueAsNull'], $node);

        return isset($out['p']) && \is_array($out['p']) ? ['p' => array_filter($out['p'], static fn ($v) => $v !== null)] + $out : $out;
    }

    private function check(OutputInterface $output, string $label, bool $ok, mixed $want, mixed $got): void
    {
        $output->writeln(($ok ? 'ok    ' : 'FAIL  ') . $label);
        if (!$ok) {
            ++$this->failed;
            $output->writeln('      first difference: ' . self::difference($want, $got, ''));
        }
    }

    private static function difference(mixed $a, mixed $b, string $path): string
    {
        if (\is_array($a) && \is_array($b)) {
            foreach (array_unique(array_merge(array_keys($a), array_keys($b))) as $k) {
                if (!\array_key_exists($k, $a) || !\array_key_exists($k, $b)) {
                    return $path . '/' . $k . ' only on one side';
                }
                if ($a[$k] !== $b[$k]) {
                    return self::difference($a[$k], $b[$k], $path . '/' . $k);
                }
            }

            return $path . ' (order)';
        }

        return $path . ': ' . substr((string) json_encode($a), 0, 120) . ' <> ' . substr((string) json_encode($b), 0, 120);
    }

    private function definition(string $entity, ?string $class): ?\Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition
    {
        try {
            return $class !== null && $this->registry->has($entity) ? $this->registry->get($class) : ($this->registry->has($entity) ? $this->registry->getByEntityName($entity) : null);
        } catch (\Throwable) {
            return $this->registry->has($entity) ? $this->registry->getByEntityName($entity) : null;
        }
    }
}
