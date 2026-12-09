<?php declare(strict_types=1);

namespace Zx\Host;

use Psr\Log\LoggerInterface;
use Shopware\Core\Checkout\Cart\SalesChannel\CartService;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\System\SalesChannel\Entity\SalesChannelRepository;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Symfony\Component\Config\FileLocator;
use Symfony\Component\Config\Loader\DelegatingLoader;
use Symfony\Component\Config\Loader\LoaderResolver;
use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\DependencyInjection\ChildDefinition;
use Symfony\Component\DependencyInjection\Compiler\CheckArgumentsValidityPass;
use Symfony\Component\DependencyInjection\Compiler\CheckExceptionOnInvalidReferenceBehaviorPass;
use Symfony\Component\DependencyInjection\Compiler\CheckReferenceValidityPass;
use Symfony\Component\DependencyInjection\Compiler\CheckTypeDeclarationsPass;
use Symfony\Component\DependencyInjection\Compiler\DefinitionErrorExceptionPass;
use Symfony\Component\DependencyInjection\Compiler\RemoveUnusedDefinitionsPass;
use Symfony\Component\DependencyInjection\Compiler\PassConfig;
use Symfony\Component\DependencyInjection\Compiler\CompilerPassInterface;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Symfony\Component\DependencyInjection\ContainerInterface;
use Symfony\Component\DependencyInjection\Definition;
use Symfony\Component\DependencyInjection\Loader\PhpFileLoader;
use Symfony\Component\DependencyInjection\Loader\XmlFileLoader;
use Symfony\Component\DependencyInjection\Loader\YamlFileLoader;
use Symfony\Component\DependencyInjection\Reference;
use Symfony\Component\EventDispatcher\EventDispatcher;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\Messenger\Attribute\AsMessageHandler;
use Symfony\Component\Messenger\MessageBusInterface;
use Symfony\Component\Routing\Loader\AttributeClassLoader;
use Symfony\Component\Routing\Route;
use Symfony\Component\Routing\RouteCollection;
use Zx\Host\Remote\Registry;

/**
 * Links the plugin's services against the host.
 *
 * The plugin's own service files are loaded with Symfony's loaders, as Shopware does. Then every
 * service the plugin's classes ask for is answered in one of four ways:
 *
 *   plugin   one of the plugin's own services
 *   remote   a class of the host that does the same work through the shop's APIs
 *   copy     one of Shopware's own classes that needs nothing from the shop (a calculator, a builder)
 *   trap     a stand-in that raises when it is called (see Trap)
 *
 * Only a type that cannot even be stood in for (a final class) leaves a service unlinked; it then
 * fails when it is first needed, not at start.
 */
final class Linker
{
    private ContainerBuilder $container;

    private ?RouteCollection $routes = null;

    /** @var array<string, array{class: string, state: string, needs: array<string, string>, error?: string}> */
    private array $report = [];

    /** @var array<string, string> type or id -> how it was answered */
    private array $answers = [];

    /** @var list<string> */
    private array $notes = [];

    /** @var array<string, bool> the plugin's own service ids */
    private array $own = [];

    /** @var array<string, array{class: string, state: string, needs: array<string, string>, error?: string}> services whose class cannot be loaded */
    private array $broken = [];

    /** @var array<string, string> the plugin's decorators -> the service of the shop each wraps */
    private array $decorators = [];

    /** @var array<class-string, true> compiler passes of the plugin that are in the container */
    private array $passes = [];

    public function __construct()
    {
        $this->build();
    }

    public function get(string $id): object
    {
        return $this->container->get($id);
    }

    /** Calls reset() on the services built so far that keep state for one request. */
    public function resetRequestState(): void
    {
        foreach ($this->container->getServiceIds() as $id) {
            if ($this->container->initialized($id)) {
                $service = $this->container->get($id);
                if ($service instanceof \Symfony\Contracts\Service\ResetInterface) {
                    try {
                        $service->reset();
                    } catch (\Throwable $e) {
                        // one service that cannot reset does not take the worker down
                        Host::log('reset of ' . $id . ' failed: ' . $e->getMessage());
                    }
                }
            }
        }
    }

    public function has(string $id): bool
    {
        return $this->container->has($id);
    }

    /** @return array{services: array<string, mixed>, answers: array<string, string>, notes: list<string>} */
    public function report(): array
    {
        return ['services' => $this->report, 'answers' => $this->answers, 'notes' => $this->notes, 'decorators' => $this->decorators];
    }

    private static function remote(): array
    {
        return [
            // id => [class, aliases]
            'event_dispatcher' => [EventDispatcher::class, [\Symfony\Contracts\EventDispatcher\EventDispatcherInterface::class,
                \Symfony\Component\EventDispatcher\EventDispatcherInterface::class, \Psr\EventDispatcher\EventDispatcherInterface::class]],
            'request_stack' => [RequestStack::class, [RequestStack::class]],
            'router' => [Remote\Router::class, [\Symfony\Component\Routing\RouterInterface::class,
                \Symfony\Component\Routing\Generator\UrlGeneratorInterface::class, 'router.default']],
            'twig' => [Remote\Twig::class, [\Twig\Environment::class]],
            'translator' => [Remote\Translator::class, [\Symfony\Contracts\Translation\TranslatorInterface::class]],
            'logger' => [Log::class, [LoggerInterface::class]],
            'messenger.default_bus' => [Remote\Bus::class, [MessageBusInterface::class, 'messenger.bus.shopware', 'messenger.bus.default']],
            SystemConfigService::class => [Remote\SystemConfig::class, []],
            CartService::class => [Remote\Cart::class, []],
            'cache.object' => [Remote\Cache::class, [\Symfony\Contracts\Cache\CacheInterface::class, \Symfony\Contracts\Cache\TagAwareCacheInterface::class,
                \Psr\Cache\CacheItemPoolInterface::class, \Symfony\Component\Cache\Adapter\AdapterInterface::class,
                \Symfony\Component\Cache\Adapter\TagAwareAdapterInterface::class]],
            'http_client' => [\Symfony\Component\HttpClient\CurlHttpClient::class, [\Symfony\Contracts\HttpClient\HttpClientInterface::class]],
            \Shopware\Core\Framework\DataAbstractionLayer\Write\EntityWriter::class => [Remote\Writer::class, [\Shopware\Core\Framework\DataAbstractionLayer\Write\EntityWriterInterface::class]],
            \Shopware\Core\System\StateMachine\StateMachineRegistry::class => [Remote\StateMachine::class, []],
            \Shopware\Core\Content\Mail\Service\MailSender::class => [Remote\Mailer::class, [\Shopware\Core\Content\Mail\Service\AbstractMailSender::class]],
            \Shopware\Core\Framework\App\Payload\AppPayloadServiceHelper::class => [Remote\AppPayload::class, []],
            'clock' => [\Symfony\Component\Clock\NativeClock::class, [\Psr\Clock\ClockInterface::class, \Symfony\Component\Clock\ClockInterface::class]],
        ];
    }

    private function build(): void
    {
        $c = $this->container = new ContainerBuilder();
        $plugin = Host::$root . '/plugin';
        foreach (['kernel.project_dir' => Host::$root, 'kernel.environment' => 'prod', 'kernel.debug' => false,
            'kernel.cache_dir' => Host::var('cache'), 'kernel.logs_dir' => Host::var(), 'kernel.shopware_version' => \Composer\InstalledVersions::getPrettyVersion('shopware/core') ?? '',
            'kernel.plugin_dir' => $plugin, 'kernel.bundles' => [], 'kernel.charset' => 'UTF-8', 'migration.directories' => [],
            'shopware.filesystem.public' => [], 'shopware.filesystem.private' => [],
            // where the shop's public files are served from, if not from the shop itself: a setting of the shop, not known here
            'shopware.filesystem.public.url' => '', 'shopware.filesystem.theme.url' => '', 'shopware.filesystem.asset.url' => '',
            'shopware.filesystem.sitemap.url' => '',
            // settings of the shop's kernel and of its search: a plugin's services read them as parameters
            'kernel.shopware_version_revision' => '', 'kernel.build_dir' => Host::var('cache'), 'kernel.runtime_environment' => 'prod',
            'kernel.container_class' => 'ZxHostContainer', 'kernel.default_locale' => 'en-GB', 'kernel.enabled_locales' => [],
            'kernel.http_method_override' => true, 'kernel.trusted_hosts' => [], 'kernel.error_controller' => 'error_controller',
            'kernel.shopware_core_dir' => \dirname((string) (new \ReflectionClass(\Shopware\Core\Framework\Framework::class))->getFileName(), 2),
            'instance_id' => hash('sha256', 'zx-host' . Host::$root),
            'elasticsearch.enabled' => false, 'elasticsearch.indexing_enabled' => false, 'elasticsearch.index_prefix' => 'sw',
            'elasticsearch.indexing_batch_size' => 100, 'elasticsearch.hosts' => '', 'elasticsearch.throw_exception' => false,
            'elasticsearch.administration.enabled' => false, 'elasticsearch.administration.hosts' => '',
            'elasticsearch.administration.index_prefix' => 'sw-admin', 'elasticsearch.administration.refresh_indices' => false] as $name => $value) {
            $c->setParameter($name, $value);
        }
        $c->registerForAutoconfiguration(EventSubscriberInterface::class)->addTag('kernel.event_subscriber');
        $c->registerForAutoconfiguration(Command::class)->addTag('console.command');
        $c->registerForAutoconfiguration(EntityDefinition::class)->addTag('shopware.entity.definition');
        $c->registerForAutoconfiguration(\Shopware\Core\Framework\MessageQueue\ScheduledTask\ScheduledTask::class)->addTag('shopware.scheduled.task');
        $c->registerAttributeForAutoconfiguration(AsMessageHandler::class, static function (ChildDefinition $definition, AsMessageHandler $attribute, \Reflector $reflector): void {
            $tag = array_filter(['handles' => $attribute->handles, 'method' => $reflector instanceof \ReflectionMethod ? $reflector->getName() : $attribute->method]);
            $definition->addTag('messenger.message_handler', $tag);
        });
        $c->registerAttributeForAutoconfiguration(AsCommand::class, static function (ChildDefinition $definition): void {
            $definition->addTag('console.command');
        });

        $c->setParameter('kernel.secret', getenv('APP_SECRET') ?: hash('sha256', Host::$root));
        foreach (self::defaults() as $name => $value) {
            $c->setParameter($name, $value);
        }
        // A plugin may configure bundles of the shop. Each such bundle gets a stand-in that takes the
        // configuration and sets it aside; one that is not known yet is learned from the complaint.
        $bundles = ['shopware', 'framework', 'monolog', 'twig', 'doctrine', 'storefront', 'administration', 'elasticsearch', 'security'];
        for ($try = 0; $try < 12; ++$try) {
            foreach ($bundles as $alias) {
                if (!$c->hasExtension($alias)) {
                    $c->registerExtension(new NullExtension($alias));
                }
            }
            try {
                $this->load($c, $plugin, $bundles);
                break;
            } catch (\Throwable $e) {
                if (!preg_match('/configuration for "([^":]+)(?::[^"]*)?"/', $e->getMessage(), $m) || \in_array($m[1], $bundles, true)) {
                    throw $e;
                }
                $bundles[] = $m[1];
                if (preg_match('/Looked for namespace "([^"]+)"/', $e->getMessage(), $ns)) {
                    $c->registerExtension(new NullExtension($m[1], $ns[1]));       // an XML file names the bundle by its namespace
                }
            }
        }
        foreach ($c->getExtensions() as $alias => $_) {
            if ($c->getExtensionConfig($alias) !== []) {
                $this->notes[] = sprintf("The plugin configures '%s'. That is a setting of the shop; it is not applied here.", $alias);
            }
        }
        foreach ($c->getDefinitions() as $id => $definition) {
            if ($id === 'service_container') {
                continue;
            }
            // A class that cannot be loaded (a Composer package that is not installed) must not stop the rest.
            $class = $definition->getClass() ?: $id;
            try {
                $loadable = !\is_string($class) || $definition->isAbstract() || $definition->isSynthetic() || class_exists($class) || interface_exists($class) || !str_contains($class, '\\');
                $problem = $loadable ? null : "class $class does not exist";
            } catch (\Throwable $e) {
                $problem = $e->getMessage();
            }
            if ($problem !== null) {
                $this->broken[$id] = ['class' => (string) $class, 'state' => 'unlinked', 'needs' => [], 'error' => $problem . '. ' . self::whyMissing($problem)];
                $c->removeDefinition($id);
                continue;
            }
            $this->own[$id] = true;
        }

        // -- the plugin class itself, where a service asks for it: the shop's kernel makes it with these two
        $plugin = (string) (Host::$config['plugin']['class'] ?? '');
        if ($plugin !== '' && $c->hasDefinition($plugin) && $c->getDefinition($plugin)->getArguments() === []) {
            $c->getDefinition($plugin)->setAutowired(false)->setArguments([true, Host::$root . '/plugin']);
        }

        // -- the plugin's entities join Shopware's ---------------------------------
        $registry = Registry::instance();
        foreach ($c->getDefinitions() as $id => $definition) {
            $class = $definition->getClass() ?: $id;
            if (!$definition->isAbstract() && \is_string($class) && class_exists($class) && is_subclass_of($class, EntityDefinition::class)) {
                $registry->add($class);
            }
            if (\is_string($class) && class_exists($class) && $this->mine($class)
                && (new \ReflectionClass($class))->getAttributes(\Shopware\Core\Framework\DataAbstractionLayer\Attribute\Entity::class) !== []) {
                // an entity declared with attributes: its definition is made from them, and is a service by its name
                foreach ($registry->addAttribute($class) as $entity) {
                    $c->register($entity . '.definition', EntityDefinition::class)->setFactory([new Reference(DefinitionInstanceRegistry::class), 'getByEntityName'])
                        ->setArguments([$entity])->setPublic(true);
                    $this->answers[$entity . '.definition'] = 'remote';
                }
                unset($this->own[$id]);                    // the entity class itself is data, not a service
                $c->removeDefinition($id);
            }
        }

        // -- what the host answers itself --------------------------------------------
        foreach (self::remote() as $id => [$class, $aliases]) {
            if (!$c->has($id)) {
                $c->register($id, $class)->setPublic(true);
                $this->answers[$id] = 'remote';
            }
            foreach ($aliases as $alias) {
                if (!$c->has($alias)) {
                    $c->setAlias($alias, $id)->setPublic(true);
                    $this->answers[$alias] = 'remote';
                }
            }
        }
        // Symfony's cache pools a plugin asks for by id (#[Autowire(service: 'cache.app')]): kept in the host's
        // var, so that what a plugin remembers (a used captcha, a token) outlives a restart of the host
        foreach (['cache.app', 'cache.system', 'cache.app.taggable', 'cache.rate_limiter'] as $pool) {
            if (!$c->has($pool)) {
                $c->register($pool, $pool === 'cache.app.taggable' ? \Symfony\Component\Cache\Adapter\FilesystemTagAwareAdapter::class : \Symfony\Component\Cache\Adapter\FilesystemAdapter::class)
                    ->setArguments([str_replace('.', '_', $pool), 0, Host::var('pools')])->setPublic(true);
                $this->answers[$pool] = 'remote';
            }
        }
        // locks: across the processes of one host, by files in its var
        if (!$c->has('lock.factory')) {
            @mkdir(Host::var('locks'), 0700, true);
            $c->register('lock.factory', \Symfony\Component\Lock\LockFactory::class)
                ->setArguments([(new Definition(\Symfony\Component\Lock\Store\FlockStore::class))->setArguments([Host::var('locks')])])->setPublic(true);
            $this->answers['lock.factory'] = 'remote';
            foreach ([\Symfony\Component\Lock\LockFactory::class, 'lock.default.factory'] as $alias) {
                if (!$c->has($alias)) {
                    $c->setAlias($alias, 'lock.factory')->setPublic(true);
                    $this->answers[$alias] = 'remote';
                }
            }
        }
        if (Remote\Replica::configured() && !$c->has(\Doctrine\DBAL\Connection::class)) {
            // SQL of the plugin runs on the host's own database, which mirrors the tables it names
            $c->register(\Doctrine\DBAL\Connection::class, Remote\Replica::class)->setFactory([Remote\Replica::class, 'open'])->setPublic(true);
            $this->answers[\Doctrine\DBAL\Connection::class] = 'remote';
        }
        if (!$c->has('validator') && class_exists(\Symfony\Component\Validator\Validation::class)) {
            $c->register('validator', \Symfony\Component\Validator\Validator\ValidatorInterface::class)->setFactory([\Symfony\Component\Validator\Validation::class, 'createValidator'])->setPublic(true);
            $c->setAlias(\Symfony\Component\Validator\Validator\ValidatorInterface::class, 'validator')->setPublic(true);
            $this->answers['validator'] = $this->answers[\Symfony\Component\Validator\Validator\ValidatorInterface::class] = 'remote';
        }
        $c->register(DefinitionInstanceRegistry::class, Registry::class)->setFactory([Registry::class, 'instance'])->setPublic(true);
        $this->answers[DefinitionInstanceRegistry::class] = 'remote';
        $c->setAlias(ContainerInterface::class, 'service_container')->setPublic(true);
        $c->setAlias(\Psr\Container\ContainerInterface::class, 'service_container')->setPublic(true);
        $c->register('parameter_bag', \Symfony\Component\DependencyInjection\ParameterBag\ContainerBag::class)->setArguments([new Reference('service_container')])->setPublic(true);
        $c->setAlias(\Symfony\Component\DependencyInjection\ParameterBag\ParameterBagInterface::class, 'parameter_bag')->setPublic(true);
        foreach ($registry->names() as $entity) {
            $id = $entity . '.repository';
            if (!$c->has($id)) {
                $c->register($id, Remote\Repository::class)->setArguments([$entity])->setPublic(true);
                $c->registerAliasForArgument($id, EntityRepository::class);
                $this->answers[$id] = 'remote';
            }
        }
        foreach ($registry->salesChannelNames() as $entity) {
            $id = 'sales_channel.' . $entity . '.repository';
            if (!$c->has($id)) {
                $c->register($id, Remote\SalesChannelRepository::class)->setArguments([$entity])->setPublic(true);
                $c->registerAliasForArgument($id, SalesChannelRepository::class);
                $this->answers[$id] = 'remote';
            }
        }

        // -- cache pools the plugin sets up in the framework's configuration: the host keeps each (Remote\Cache)
        foreach ($c->getExtensionConfig('framework') as $config) {
            foreach (array_keys((array) ($config['cache']['pools'] ?? [])) as $pool) {
                if (\is_string($pool) && !$c->has($pool)) {
                    $c->register($pool, Remote\Cache::class)->setArguments([$pool])->setPublic(true);
                    $this->answers[$pool] = 'remote';
                }
            }
        }
        // -- an alias of the plugin for a service of the shop
        foreach ($c->getAliases() as $id => $alias) {
            if (!$c->has((string) $alias) && !$this->answer((string) $alias, 0)) {
                $c->removeAlias($id);
                $this->notes[] = sprintf("The plugin names %s by the alias %s. The host has no answer for that service; the alias is left out.", (string) $alias, $id);
            }
        }

        // -- everything else the plugin asks for: a copy where Shopware's class needs nothing, else a trap
        $roots = [];                                       // what the shop reaches from outside: public, or found by a tag
        foreach (array_keys($this->own) as $id) {
            $definition = $c->getDefinition($id);
            if ($definition->isPublic() || array_diff(array_keys($definition->getTags()), ['container.excluded']) !== []) {
                $roots[$id] = true;
            }
            foreach ($definition->getBindings() as $bound) {
                // what `bind` hands to a named argument: a service of the shop needs an answer too
                $value = $bound->getValues()[0] ?? null;
                if ($value instanceof Reference && !$c->has((string) $value)) {
                    $this->answer((string) $value, 0);
                }
            }
            $definition->setPublic(true);
            $class = $definition->getClass() ?: $id;
            $loadable = !$definition->isAbstract() && \is_string($class) && class_exists($class);
            $decorated = $definition->getDecoratedService()[0] ?? null;
            foreach ($loadable ? (new \ReflectionClass($class))->getAttributes(\Symfony\Component\DependencyInjection\Attribute\AsDecorator::class) : [] as $attribute) {
                $decorated ??= $attribute->newInstance()->decorates;
            }
            if ($decorated !== null && ($this->mine($decorated) || (isset($this->own[$decorated]) && $decorated !== $id))) {
                // a decorator of one of the plugin's own services: both are here, Symfony decorates as in the shop
                $this->notes[] = sprintf('%s decorates %s, a service of the plugin: both run in the host.', $id, $decorated);
                $decorated = null;
            }
            if ($decorated !== null) {
                // In the shop, the ZX bus puts a proxy where this decorator was and sends the calls of the
                // methods it overrides here. What it wraps is then the shop's own service: a Relay, which
                // asks the shop during such a call and is a trap outside one.
                $mail = $decorated === \Shopware\Core\Content\Mail\Service\MailSender::class && $c->has($decorated);
                $this->notes[] = $mail
                    ? sprintf('%s decorates %s. With the ZX bus in the shop it is called when the shop sends. Without, each mail the shop sent is replayed through it from the shop\'s log, after it left.', $id, $decorated)
                    : sprintf('%s decorates %s. Its inner service is the shop\'s, asked through the bus.', $id, $decorated);
                $this->decorators[$id] = $decorated;
                $inner = null;
                foreach ($loadable ? ((new \ReflectionClass($class))->getConstructor()?->getParameters() ?? []) : [] as $parameter) {
                    $type = $parameter->getType();
                    if ($type instanceof \ReflectionNamedType && !$type->isBuiltin() && (!class_exists($decorated) && !interface_exists($decorated) || is_a($decorated, $type->getName(), true)) && Trap::possible($type->getName())) {
                        $inner = $type->getName();
                        break;
                    }
                }
                if ($mail) {
                    // The host's own sender stays inside: in a bus call it hands the mail to the shop's sender,
                    // outside one (a replay, a resend from the plugin's API route) it works without the bus.
                } elseif ($inner !== null) {
                    $c->register($decorated)->setClass($inner)->setFactory([Relay::class, 'of'])->setArguments([$inner, $decorated])->setPublic(true);
                    $this->answers[$decorated] = 'relay';
                } elseif (!$c->has($decorated) && !$this->answer($decorated, 0)) {
                    $c->register($decorated, \stdClass::class)->setPublic(true);
                    $this->answers[$decorated] = 'trap';
                }
            }
            if (!$loadable || self::data($class)) {
                continue;
            }
            foreach ($definition->getArguments() as $argument) {
                if ($argument instanceof Reference && !$c->has((string) $argument)) {
                    $this->answer((string) $argument, 0);
                }
            }
            $given = $definition->getArguments();
            foreach ((new \ReflectionClass($class))->getConstructor()?->getParameters() ?? [] as $parameter) {
                if (\array_key_exists($parameter->getPosition(), $given) || \array_key_exists('$' . $parameter->getName(), $given)) {
                    continue;                              // wired by the plugin's own configuration
                }
                $wired = false;
                foreach ($parameter->getAttributes(\Symfony\Component\DependencyInjection\Attribute\Autowire::class) as $attribute) {
                    $value = $attribute->newInstance()->value;
                    $wired = true;
                    if ($value instanceof Reference && !$c->has((string) $value)) {
                        $this->answer((string) $value, 0);
                    }
                }
                if ($wired) {
                    continue;
                }
                $type = $parameter->getType();
                if ($type instanceof \ReflectionNamedType && !$type->isBuiltin() && !$c->has($type->getName())
                    && !$c->has($type->getName() . ' $' . $parameter->getName()) && !\in_array($type->getName(), [EntityRepository::class, SalesChannelRepository::class], true)) {
                    $this->answer($type->getName(), 0);
                }
            }
        }

        $this->rateLimits($c, $plugin);

        $config = $c->getCompilerPassConfig();
        $tolerant = static fn (array $passes): array => array_values(array_filter($passes, static fn (object $pass): bool => !\in_array($pass::class, [
            DefinitionErrorExceptionPass::class, CheckExceptionOnInvalidReferenceBehaviorPass::class, CheckArgumentsValidityPass::class,
            CheckReferenceValidityPass::class, CheckTypeDeclarationsPass::class, RemoveUnusedDefinitionsPass::class,
        ], true)));
        $config->setOptimizationPasses($tolerant($config->getOptimizationPasses()));
        $config->setRemovingPasses($tolerant($config->getRemovingPasses()));
        $config->setAfterRemovingPasses($tolerant($config->getAfterRemovingPasses()));
        $c->compile();

        $this->report = $this->broken;
        $uses = [];                                        // id -> the ids of the services it asks for
        foreach ($c->getDefinitions() as $from => $definition) {
            $stack = [$definition->getArguments(), $definition->getProperties(), $definition->getMethodCalls()];
            while ($stack !== []) {
                foreach ((array) array_pop($stack) as $value) {
                    if ($value instanceof Reference) {
                        $target = (string) $value;
                        while ($c->hasAlias($target)) {
                            $target = (string) $c->getAlias($target);
                        }
                        $uses[$from][$target] = true;
                    } elseif (\is_array($value)) {
                        $stack[] = $value;
                    } elseif ($value instanceof \Symfony\Component\DependencyInjection\Argument\ArgumentInterface) {
                        $stack[] = $value->getValues();
                    }
                }
            }
        }
        foreach (array_keys($this->own) as $id) {
            if (!$c->hasDefinition($id)) {
                continue;
            }
            $definition = $c->getDefinition($id);
            $class = $definition->getClass() ?: $id;
            if ($definition->isAbstract() || !\is_string($class) || !class_exists($class) || $definition->isSynthetic()) {
                continue;
            }
            if (self::data($class)) {
                continue;
            }
            $entry = ['class' => $class, 'state' => 'linked', 'needs' => []];
            $given = $definition->getArguments();
            // a service a factory makes gets what the factory gives it: its constructor is the factory's business
            foreach ($definition->getFactory() !== null ? [] : ((new \ReflectionClass($class))->getConstructor()?->getParameters() ?? []) as $parameter) {
                $type = $parameter->getType();
                $name = $type instanceof \ReflectionNamedType ? $type->getName() : (string) $type;
                $argument = $given[$parameter->getPosition()] ?? $given['$' . $parameter->getName()] ?? null;
                if ($argument instanceof Reference) {
                    // what the compiled container will really hand over
                    $target = (string) $argument;
                    while ($c->hasAlias($target)) {
                        $target = (string) $c->getAlias($target);
                    }
                    $how = $this->answers[$target] ?? $this->answers[(string) $argument] ?? (isset($this->own[$target]) || ($c->hasDefinition($target) && $this->mine((string) $c->getDefinition($target)->getClass())) ? 'plugin' : ($c->has($target) ? 'copy' : 'missing'));
                    if ($how === 'missing' && $c->has($target)) {
                        // made after it was asked for: by a compiler pass of the plugin
                        $how = $c->hasDefinition($target) && $this->mine((string) $c->getDefinition($target)->getClass()) ? 'plugin' : 'copy';
                    }
                    if (str_ends_with($target, '.inner') && isset($this->decorators[$id])) {
                        $how = $this->answers[$this->decorators[$id]] ?? $how;    // what the decorator wraps here
                    }
                    if ($how === 'shop') {
                        $entry['shop'][] = $target;                                 // the id the shop is asked to run
                    }
                } elseif ($argument instanceof Definition) {
                    $how = $this->mine((string) $argument->getClass()) ? 'plugin' : (str_starts_with((string) $argument->getClass(), __NAMESPACE__ . '\\Remote\\') ? 'remote' : 'copy');
                } elseif ($argument !== null || $parameter->isDefaultValueAvailable() || $parameter->allowsNull()
                    || ($type instanceof \ReflectionNamedType && $type->isBuiltin() && \array_key_exists($parameter->getPosition(), $given))) {
                    $how = 'value';
                } else {
                    $how = 'missing';
                }
                $entry['needs'][$name . ' $' . $parameter->getName()] = $how;
                if ($how === 'trap' && $entry['state'] === 'linked') {
                    $entry['state'] = 'trap';
                }
            }
            if ($definition->hasErrors() || \in_array('missing', $entry['needs'], true)) {
                $entry['state'] = 'unlinked';
                $entry['error'] = $definition->getErrors()[0] ?? 'an argument of the constructor has no answer';
                $failed[$id] = true;
            }
            if (!isset($roots[$id]) && (is_subclass_of($class, \Symfony\Bundle\FrameworkBundle\Controller\AbstractController::class)
                || array_diff(array_keys($definition->getTags()), ['container.excluded']) !== [])) {
                $roots[$id] = true;                        // a controller, or what autoconfiguration tagged
            }
            $this->report[$id] = $entry;
        }
        // A class swept up by a resource glob (a DTO, a message, the plugin class) is no service: nothing the
        // shop reaches asks for it. Nor is one that only such classes ask for. Symfony drops them unseen, and
        // with them the complaint that they cannot be built.
        $reached = $roots;
        for ($queue = array_keys($roots); $queue !== [];) {
            $from = array_pop($queue);
            foreach ($uses[$from] ?? [] as $target => $_) {
                if (!isset($reached[$target])) {
                    $reached[$target] = true;
                    $queue[] = $target;
                }
            }
        }
        foreach (array_keys($failed ?? []) as $id) {
            if (!isset($reached[$id])) {
                unset($this->report[$id]);
            }
        }
        $this->subscribe();
    }

    /**
     * Shopware's settings (shopware.yaml), as it ships them. A plugin's services read some as parameters.
     * They are the defaults: what a shop set differently in its own files is not known here.
     *
     * @return array<string, mixed>
     */
    private static function defaults(): array
    {
        $file = Host::var('cache/shopware-parameters.json');
        $cached = json_decode((string) @file_get_contents($file), true);
        if (\is_array($cached)) {
            return $cached;
        }
        $found = [];
        try {
            $core = \dirname((string) (new \ReflectionClass(\Shopware\Core\Framework\Framework::class))->getFileName());
            $scratch = new ContainerBuilder();
            $scratch->setParameter('kernel.project_dir', Host::$root);
            $scratch->setParameter('kernel.cache_dir', Host::var('cache'));
            $extension = new \Shopware\Core\Framework\DependencyInjection\FrameworkExtension();
            $scratch->registerExtension($extension);
            foreach (['framework', 'monolog', 'twig', 'doctrine', 'security', 'storefront', 'elasticsearch', 'administration', 'parameters'] as $alias) {
                $alias === 'parameters' || $scratch->registerExtension(new NullExtension($alias));
            }
            (new YamlFileLoader($scratch, new FileLocator($core . '/Resources/config/packages')))->load('shopware.yaml');
            // Many settings come from the environment. The merge pass lets those through the validation;
            // one whose variable is not set here stays unknown.
            (new \Symfony\Component\DependencyInjection\Compiler\MergeExtensionConfigurationPass())->process($scratch);
            foreach ($scratch->getParameterBag()->all() as $name => $value) {
                if (!str_starts_with($name, 'shopware.')) {
                    continue;
                }
                try {
                    $found[$name] = $scratch->resolveEnvPlaceholders($value, true);
                } catch (\Throwable) {
                }
            }
        } catch (\Throwable $e) {
            Host::log('Shopware\'s default parameters could not be read: ' . $e->getMessage());
        }
        @mkdir(\dirname($file), 0700, true);
        @file_put_contents($file, json_encode($found));

        return $found;
    }

    /** Why a class a service needs is not there: a package that is not installed, or a Shopware of another version. */
    private static function whyMissing(string $problem): string
    {
        if (preg_match('/(?:Class|Interface|Trait|class) "?((?:Shopware|Symfony)\\\\[A-Za-z0-9_\\\\]+)"? (?:not found|does not exist)/', $problem, $m)) {
            return sprintf('Shopware %s, which this host runs with, has no %s: the plugin is written for another version of Shopware.',
                \Composer\InstalledVersions::getPrettyVersion('shopware/core') ?? '', $m[1]);
        }

        return 'Is a package of the plugin\'s composer.json missing? Run composer install in the host.';
    }

    /**
     * A service the shop can run for the app: Shopware's own, not the database, not a repository (those
     * go through the Admin API with the app's rights), not the kernel. The shop decides again (ServicePolicy).
     */
    private static function shopService(string $type): bool
    {
        if (!str_starts_with($type, 'Shopware\\') || is_a($type, \Doctrine\DBAL\Connection::class, true)) {
            return false;
        }
        foreach (['Shopware\\Core\\Framework\\DataAbstractionLayer\\EntityRepository', 'Shopware\\Core\\Kernel'] as $no) {
            if (is_a($type, $no, true)) {
                return false;
            }
        }

        return true;
    }

    /** A class of the plugin itself. */
    private function mine(string $class): bool
    {
        foreach (array_keys(Host::$config['plugin']['psr4'] ?? []) as $prefix) {
            if (str_starts_with($class, $prefix)) {
                return true;
            }
        }

        return false;
    }

    /** Classes the plugin's service file sweeps up that are data, not services: events, entities, structs. */
    private static function data(string $class): bool
    {
        foreach ([\Shopware\Core\Framework\Struct\Struct::class, \Throwable::class, \Symfony\Contracts\EventDispatcher\Event::class, \Symfony\Component\HttpKernel\Bundle\Bundle::class,
            \Shopware\Core\Framework\Event\ShopwareEvent::class, \Shopware\Core\Framework\MessageQueue\ScheduledTask\ScheduledTask::class] as $base) {
            if (is_a($class, $base, true)) {
                return true;
            }
        }

        return false;
    }

    /**
     * Shopware's rate limiter, with the limits the plugin configures (Resources/config/packages/*.yaml:
     * shopware.api.rate_limiter) besides Shopware's own: what RateLimiterCompilerPass does in the shop.
     * The count is kept in this process (an array cache and an in-memory lock): one host, one count.
     */
    private function rateLimits(ContainerBuilder $c, string $plugin): void
    {
        $limiter = \Shopware\Core\Framework\RateLimiter\RateLimiter::class;
        if (!$c->hasDefinition($limiter) || !class_exists(\Symfony\Component\Yaml\Yaml::class)) {
            return;
        }
        $limits = $c->hasParameter('shopware.api.rate_limiter') ? (array) $c->getParameter('shopware.api.rate_limiter') : [];
        $resources = $plugin . '/' . trim((string) (Host::$config['plugin']['resources'] ?? 'src/Resources'), '/');
        foreach (glob($resources . '/config/packages/*.{yaml,yml}', \GLOB_BRACE) ?: [] as $file) {
            try {
                $yaml = \Symfony\Component\Yaml\Yaml::parseFile($file);
            } catch (\Throwable) {
                continue;
            }
            foreach ((array) ($yaml['shopware']['api']['rate_limiter'] ?? []) as $name => $limit) {
                $limits[$name] = (array) $limit;
            }
        }
        $definition = $c->getDefinition($limiter);
        foreach ($limits as $name => $limit) {
            $limit = (array) $limit + ['enabled' => true];
            unset($limit['cache_pool'], $limit['lock_factory']);
            $definition->addMethodCall('registerLimiterFactory', [(string) $name, (new Definition(\Shopware\Core\Framework\RateLimiter\RateLimiterFactory::class))->setArguments([
                $limit + ['id' => (string) $name],
                (new Definition(\Symfony\Component\RateLimiter\Storage\CacheStorage::class))->setArguments([new Definition(\Symfony\Component\Cache\Adapter\ArrayAdapter::class)]),
                new Reference(SystemConfigService::class),
                new Definition(\Symfony\Component\Clock\NativeClock::class),
                (new Definition(\Symfony\Component\Lock\LockFactory::class))->setArguments([new Definition(\Symfony\Component\Lock\Store\InMemoryStore::class)]),
            ])]);
        }
    }

    /** @param list<string> $bundles aliases of the shop's bundles that have a stand-in */
    private function load(ContainerBuilder $c, string $plugin, array $bundles = []): void
    {
        $resources = $plugin . '/' . trim((string) (Host::$config['plugin']['resources'] ?? 'src/Resources'), '/');
        $locator = new FileLocator($resources . '/config');
        $loader = new DelegatingLoader(new LoaderResolver([
            new XmlFileLoader($c, $locator), new YamlFileLoader($c, $locator), new PhpFileLoader($c, $locator),
        ]));
        foreach (glob($resources . '/config/services.*') ?: [] as $file) {
            if (preg_match('/\.(xml|ya?ml|php)$/', $file)) {
                $loader->load($file);
            }
        }
        // What the plugin class adds in build(): more service files, compiler passes.
        $class = Host::$config['plugin']['class'] ?? null;
        if (\is_string($class) && class_exists($class)) {
            try {
                // its own configuration tree, with its defaults: parameters the services read
                $extension = (new $class(true, $plugin))->getContainerExtension();
                if ($extension !== null && !$c->hasExtension($extension->getAlias())) {
                    $c->registerExtension($extension);
                    $c->loadFromExtension($extension->getAlias(), []);
                }
            } catch (\Throwable $e) {
                $this->notes[] = sprintf("%s's own configuration could not be read (%s).", $class, $e->getMessage());
            }
            $method = new \ReflectionMethod($class, 'build');
            if ($method->getDeclaringClass()->getName() === $class) {
                $scratch = new ContainerBuilder();
                $scratch->getParameterBag()->add($c->getParameterBag()->all());
                foreach ($bundles as $alias) {
                    $scratch->registerExtension(new NullExtension($alias));
                }
                try {
                    (new $class(true, $plugin))->build($scratch);
                    foreach ($scratch->getDefinitions() as $id => $definition) {
                        if (!$c->hasDefinition($id) && $id !== 'service_container') {
                            $c->setDefinition($id, $definition);
                        }
                    }
                    foreach ($scratch->getAliases() as $id => $alias) {
                        if (!$c->has($id)) {
                            $c->setAlias($id, $alias);
                        }
                    }
                    foreach ($scratch->getParameterBag()->all() as $name => $value) {
                        if (!$c->hasParameter($name)) {
                            $c->setParameter($name, $value);
                        }
                    }
                    foreach ($scratch->getExtensions() as $alias => $_) {
                        foreach ($scratch->getExtensionConfig($alias) as $config) {
                            $c->prependExtensionConfig($alias, $config);
                        }
                    }
                    // Its compiler passes run on the real container, where the services are: one that builds
                    // services from tags (a chain per payment method) makes them here as in the shop. A pass
                    // that reaches for a service only the shop has fails alone and is noted.
                    $passes = $scratch->getCompilerPassConfig();
                    foreach ([PassConfig::TYPE_BEFORE_OPTIMIZATION => $passes->getBeforeOptimizationPasses(), PassConfig::TYPE_OPTIMIZE => $passes->getOptimizationPasses(),
                        PassConfig::TYPE_BEFORE_REMOVING => $passes->getBeforeRemovingPasses(), PassConfig::TYPE_REMOVE => $passes->getRemovingPasses(),
                        PassConfig::TYPE_AFTER_REMOVING => $passes->getAfterRemovingPasses()] as $when => $list) {
                        foreach ($list as $pass) {
                            if (str_starts_with($pass::class, 'Symfony\\') || isset($this->passes[$pass::class])) {
                                continue;
                            }
                            $this->passes[$pass::class] = true;
                            $notes = &$this->notes;
                            $c->addCompilerPass(new class($pass, $notes) implements CompilerPassInterface {
                                /** @param list<string> $notes */
                                public function __construct(private readonly CompilerPassInterface $pass, private array &$notes)
                                {
                                }

                                public function process(ContainerBuilder $container): void
                                {
                                    try {
                                        $this->pass->process($container);
                                    } catch (\Throwable $e) {
                                        $this->notes[] = sprintf('The compiler pass %s could not run outside the shop (%s).', $this->pass::class, $e->getMessage());
                                    }
                                }
                            }, $when);
                        }
                    }
                } catch (\Throwable $e) {
                    if (preg_match('/configuration for "([^":]+)(?::[^"]*)?"/', $e->getMessage(), $m) && !\in_array($m[1], $bundles, true)) {
                        throw $e;                       // a bundle without a stand-in yet: build() learns it and loads again
                    }
                    $this->notes[] = sprintf('%s::build() could not run outside the shop (%s); only Resources/config/services.* was loaded.', $class, $e->getMessage());
                }
            }
        }
    }

    /** Answers a type the plugin asks for and nobody has defined. */
    private function answer(string $type, int $depth): bool
    {
        $c = $this->container;
        if ($c->has($type)) {
            return true;
        }
        $plugin = (string) (Host::$config['plugin']['class'] ?? '');
        if ($plugin !== '' && \in_array($type, [$plugin, \Shopware\Core\Framework\Plugin::class], true) && class_exists($plugin)) {
            // the plugin class: what the shop's kernel would hand out, active and at its path
            $c->register($type, $plugin)->setArguments([true, Host::$root . '/plugin'])->setPublic(true);
            $this->answers[$type] = 'plugin';

            return true;
        }
        $local = match (true) {
            // handing a request on: the plugin's own routes here, the rest to the shop's Admin API
            \in_array($type, ['http_kernel', 'kernel', \Symfony\Component\HttpKernel\HttpKernelInterface::class, \Symfony\Component\HttpKernel\KernelInterface::class], true)
                => (new Definition(Remote\Kernel::class)),
            $type === 'services_resetter' || $type === \Symfony\Contracts\Service\ResetInterface::class
                => (new Definition(Remote\Resetter::class)),
            // the plugin's own HTTP calls to other services: a client of its own, in the host
            (str_contains($type, 'guzzle') || $type === \GuzzleHttp\Client::class || $type === \GuzzleHttp\ClientInterface::class) && class_exists(\GuzzleHttp\Client::class)
                => (new Definition(\GuzzleHttp\Client::class))->setArguments([['timeout' => 30]]),
            // the plugin's files: a folder of the host per file system (its own files live with its code)
            (str_starts_with($type, 'shopware.filesystem.') || $type === \League\Flysystem\FilesystemOperator::class) && class_exists(\League\Flysystem\Filesystem::class)
                => (new Definition(\League\Flysystem\Filesystem::class))->setArguments([
                    (new Definition(\League\Flysystem\Local\LocalFilesystemAdapter::class))->setArguments([Host::var('files/' . (str_starts_with($type, 'shopware.filesystem.') ? substr($type, 20) : 'private'))]),
                ]),
            default => null,
        };
        if ($local !== null) {
            $c->setDefinition($type, $local->setPublic(true));
            $this->answers[$type] = 'remote';

            return true;
        }
        if (str_starts_with($type, 'cache.') || \in_array($type, [\Symfony\Contracts\Cache\TagAwareCacheInterface::class, \Symfony\Component\Cache\Adapter\TagAwareAdapterInterface::class], true)) {
            // a pool of the shop's cache: the host keeps one of that name, on disk, per shop (Remote\Cache)
            $c->register($type, Remote\Cache::class)->setArguments([str_starts_with($type, 'cache.') ? substr($type, 6) : 'object'])->setPublic(true);
            $this->answers[$type] = 'remote';

            return true;
        }
        if (($type === 'lock.factory' || str_ends_with($type, '.lock.factory') || $type === \Symfony\Component\Lock\LockFactory::class) && class_exists(\Symfony\Component\Lock\LockFactory::class)) {
            // locks hold between the processes of this host, not between the host and the shop
            $c->register($type, \Symfony\Component\Lock\LockFactory::class)->setArguments([
                (new Definition(\Symfony\Component\Lock\Store\FlockStore::class))->setArguments([Host::var('locks')]),
            ])->setPublic(true);
            $this->answers[$type] = 'remote';

            return true;
        }
        if (str_starts_with($type, 'monolog.logger')) {
            $c->setAlias($type, 'logger')->setPublic(true);          // a channel of the shop's log: here there is one log
            $this->answers[$type] = 'remote';

            return true;
        }
        if (preg_match('/^([a-z0-9_]+)\.filesystem\.(private|temp)$/', $type, $m)) {
            // files the shop does not serve: the host keeps them, per shop (Remote\Files)
            $c->register($type, Remote\Files::class)->setArguments([$m[2], $m[1] === 'shopware' ? '' : 'plugins/' . $m[1]])->setPublic(true);
            $this->answers[$type] = 'remote';

            return true;
        }
        if (is_subclass_of($type, EntityDefinition::class) && !(new \ReflectionClass($type))->isAbstract()) {
            // an entity definition of Shopware: the registry has it, compiled
            $c->register($type, $type)->setFactory([new Reference(DefinitionInstanceRegistry::class), 'get'])->setArguments([$type])->setPublic(true);
            $this->answers[$type] = 'remote';

            return true;
        }
        $added = [];
        if (Shopware::copy($type, $c, fn (string $id): bool => ($this->answers[$id] ?? '') === 'trap', $added)) {
            foreach ($added as $id => $what) {
                if ($c->has($id)) {
                    continue;
                }
                \is_string($what) ? $c->setAlias($id, $what)->setPublic(true) : $c->setDefinition($id, $what->setPublic(true));
                $this->answers[$id] = 'copy';
            }

            return true;
        }
        if (class_exists($type) && !Shopware::definitions()->has($type) && $this->pure($type, $depth)) {
            $c->register($type, $type)->setAutowired(true)->setPublic(true);
            $this->answers[$type] = 'copy';

            return true;
        }
        if (!class_exists($type) && !interface_exists($type) && Shopware::definitions()->has($type)) {
            // asked for by its id ('shopware.api.authorization_server'): Shopware's own service files say what it is
            try {
                $class = (string) Shopware::definitions()->findDefinition($type)->getClass();
            } catch (\Throwable) {
                $class = '';
            }
            if ($class !== '' && (class_exists($class) || interface_exists($class)) && Trap::possible($class)) {
                $shop = self::shopService($class);
                $c->register($type)->setClass($class)->setFactory([$shop ? Relay::class : Trap::class, 'of'])->setArguments($shop ? [$class, $type, 'service'] : [$class])->setPublic(true);
                $this->answers[$type] = $shop ? 'shop' : 'trap';

                return true;
            }
        }
        if (Trap::possible($type) && self::shopService($type)) {
            // a service of the shop without a counterpart here: the shop runs it, as the app (ShopServices)
            $c->register($type)->setClass($type)->setFactory([Relay::class, 'of'])->setArguments([$type, $type, 'service'])->setPublic(true);
            $this->answers[$type] = 'shop';

            return true;
        }
        if (Trap::possible($type)) {
            $c->register($type)->setClass($type)->setFactory([Trap::class, 'of'])->setArguments([$type])->setPublic(true);
            $this->answers[$type] = 'trap';

            return true;
        }
        if (!class_exists($type) && !interface_exists($type)) {
            // a service id without a class: e.g. 'shopware.filesystem.public'
            $this->answers[$type] = 'missing';
        } else {
            $this->answers[$type] = 'final';
        }

        return false;
    }

    /** One of Shopware's or Symfony's classes that can be built from classes that need nothing from the shop. */
    private function pure(string $type, int $depth): bool
    {
        $r = new \ReflectionClass($type);
        if (!$r->isInstantiable() || !preg_match('/^(Shopware|Symfony|GuzzleHttp|Psr|League)\\\\/', $type)) {
            return false;
        }
        $pending = [];
        foreach ($r->getConstructor()?->getParameters() ?? [] as $parameter) {
            $t = $parameter->getType();
            if ($parameter->isDefaultValueAvailable() || ($t !== null && $t->allowsNull())) {
                continue;
            }
            if (!$t instanceof \ReflectionNamedType || $t->isBuiltin()) {
                return false;
            }
            $name = $t->getName();
            if ($this->container->has($name)) {
                if (($this->answers[$name] ?? '') === 'trap') {
                    return false;
                }
                continue;
            }
            if (!class_exists($name) || $depth >= 3 || !$this->pure($name, $depth + 1)) {
                return false;
            }
            $pending[] = $name;
        }
        foreach ($pending as $name) {
            if (!$this->container->has($name)) {
                $this->container->register($name, $name)->setAutowired(true)->setPublic(true);
                $this->answers[$name] = 'copy';
            }
        }

        return true;
    }

    /** The plugin's event subscribers listen on the host's dispatcher; they are built when an event arrives. */
    private function subscribe(): void
    {
        $dispatcher = $this->container->get('event_dispatcher');
        foreach ($this->container->findTaggedServiceIds('kernel.event_subscriber') as $id => $_) {
            $class = $this->container->getDefinition($id)->getClass() ?: $id;
            if (!is_subclass_of($class, EventSubscriberInterface::class)) {
                continue;
            }
            foreach ($class::getSubscribedEvents() as $event => $listeners) {
                $listeners = \is_string($listeners) ? [[$listeners]] : (\is_string($listeners[0] ?? null) ? [$listeners] : $listeners);
                foreach ($listeners as $listener) {
                    $method = $listener[0];
                    $dispatcher->addListener($event, fn (...$arguments) => $this->container->get($id)->$method(...$arguments), (int) ($listener[1] ?? 0));
                }
            }
        }
        foreach ($this->container->findTaggedServiceIds('kernel.event_listener') as $id => $tags) {
            foreach ($tags as $tag) {
                if (isset($tag['event'])) {
                    $method = $tag['method'] ?? '__invoke';
                    $dispatcher->addListener($tag['event'], fn (...$arguments) => $this->container->get($id)->$method(...$arguments), (int) ($tag['priority'] ?? 0));
                }
            }
        }
    }

    /** @return list<array{0: string, 1: string}> service id and method of each handler for a message */
    public function handlers(object $message): array
    {
        $found = [];
        foreach ($this->container->findTaggedServiceIds('messenger.message_handler') as $id => $tags) {
            $class = $this->container->getDefinition($id)->getClass() ?: $id;
            foreach ($tags as $tag) {
                $method = $tag['method'] ?? '__invoke';
                $handles = $tag['handles'] ?? null;
                if ($handles === null && method_exists($class, $method)) {
                    $type = (new \ReflectionMethod($class, $method))->getParameters()[0]?->getType();
                    $handles = $type instanceof \ReflectionNamedType ? $type->getName() : null;
                }
                if ($handles !== null && $message instanceof $handles) {
                    $found[] = [$id, $method];
                }
            }
        }

        return $found;
    }

    /** @return array<string, string> tag -> service ids */
    public function tagged(string $tag): array
    {
        return array_keys($this->container->findTaggedServiceIds($tag));
    }

    public function classOf(string $id): string
    {
        return $this->container->getDefinition($id)->getClass() ?: $id;
    }

    /** The plugin's routes, read from the attributes on its controllers as Shopware reads them. */
    public function routes(): RouteCollection
    {
        if ($this->routes === null) {
            $this->routes = new RouteCollection();
            $loader = new class extends AttributeClassLoader {
                protected function configureRoute(Route $route, \ReflectionClass $class, \ReflectionMethod $method, object $attr): void
                {
                    $route->setDefault('_controller', $class->getName() . '::' . $method->getName());
                }
            };
            foreach (array_keys($this->own) as $id) {
                if (!$this->container->hasDefinition($id)) {
                    continue;
                }
                $class = $this->container->getDefinition($id)->getClass() ?: $id;
                if (\is_string($class) && class_exists($class) && !(new \ReflectionClass($class))->isAbstract()) {
                    try {
                        $found = $loader->load($class);
                    } catch (\Throwable) {
                        continue;
                    }
                    foreach ($found as $name => $route) {
                        $route->setDefault('_service', $id);
                        $this->routes->add($name, $route);
                    }
                }
            }
        }

        return $this->routes;
    }
}
