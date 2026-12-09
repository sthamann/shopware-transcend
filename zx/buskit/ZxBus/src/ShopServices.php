<?php declare(strict_types=1);

namespace Zx\Bus;

use Shopware\Core\Framework\Api\Context\AdminApiSource;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Symfony\Component\DependencyInjection\ServiceLocator;
use Zx\Bus\Wire\Changes;
use Zx\Bus\Wire\Rebuild;
use Zx\Bus\Wire\ShopPolicy;
use Zx\Bus\Wire\Tree;

/**
 * Runs a service of the shop for an app's host: the plugin's code called it (a document generator, a
 * number range, the mailer, a calculator), and in the shop it runs on the shop's own service. Only
 * services the app's registration names and ServicePolicy allows; the arguments are built as data
 * (ShopPolicy: structs only), every Context among them becomes the app's, and what the service changed
 * on them goes back as operations, with its return value as a tree.
 *
 * Reached two ways: from a hook's conversation (a need of kind "service", Bus::ask) and from the
 * Admin API (Api\ServiceController), for code of the plugin that runs outside a request of the shop.
 */
class ShopServices
{
    /** @param array<string, list<string>> $allowed app => service ids, as compiled (BusPass) */
    public function __construct(
        private readonly ServiceLocator $services,
        private readonly array $allowed,
        private readonly DefinitionInstanceRegistry $registry
    ) {
    }

    /**
     * @param array<string, mixed> $args the arguments as a tree ({"l": [...]})
     *
     * @return array{ops: list<mixed>, ret: mixed}
     */
    public function run(string $app, string $service, string $method, array $args, Context $appContext): array
    {
        if (!\in_array($service, $this->allowed[$app] ?? [], true) || !$this->services->has($service)) {
            throw new \DomainException(sprintf('the app %s may not run the shop\'s service %s (not named in its registration, or refused)', $app, $service));
        }
        $object = $this->services->get($service);
        if (($privilege = ServicePolicy::privilege($object::class)) !== null && !$appContext->isAllowed($privilege)) {
            throw new \DomainException(sprintf('%s needs the privilege %s, which the app %s does not have', $service, $privilege, $app));
        }
        $narrow = ServicePolicy::methods($object::class);
        if (!method_exists($object, $method) || ($narrow !== null && !\in_array($method, $narrow, true))) {
            throw new \DomainException(sprintf('%s::%s is not a method that can be called for an app', $service, $method));
        }
        $r = new \ReflectionMethod($object, $method);
        if (!$r->isPublic() || $r->isStatic() || str_starts_with($method, '__')) {
            throw new \DomainException(sprintf('%s::%s is not a method that can be called', $service, $method));
        }
        $policy = new ShopPolicy(fn (string $e, ?string $c = null) => $this->registry->has($e) ? $this->registry->getByEntityName($e) : null);
        $live = ['args' => (array) (new Rebuild($policy))->value($args, ['args'])];
        foreach ($live['args'] as $i => $argument) {
            if ($argument instanceof Context) {
                $live['args'][$i] = self::asApp($argument, $appContext);
            }
        }
        $snapshot = new Tree();
        $before = ['args' => json_decode((string) json_encode($snapshot->node($live['args'], ['args']), \JSON_PRESERVE_ZERO_FRACTION), true)];
        $returned = $object->$method(...array_values($live['args']));
        $ops = Changes::diff($before, $live, $snapshot->paths);

        return ['ops' => $ops, 'ret' => $returned === null ? null : (new Tree(null, $snapshot->paths))->node($returned, ['return'])];
    }

    /** The app's context with what the plugin's context says about language, currency, version, rules. */
    private static function asApp(Context $given, Context $app): Context
    {
        $source = $app->getSource();
        if (!$source instanceof AdminApiSource) {
            return $given;
        }

        return new Context($source, $given->getRuleIds(), $given->getCurrencyId(), $given->getLanguageIdChain(), $given->getVersionId(),
            $given->getCurrencyFactor(), $given->considerInheritance(), $given->getTaxState(), $given->getRounding());
    }
}
