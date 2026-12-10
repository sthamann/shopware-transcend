<?php declare(strict_types=1);

/**
 * Magento's framework, the part modules call: data objects, phrases, events, configuration, messages,
 * exceptions, serializers, prices, locale, store and sessions. Each class answers from the request the
 * bridge set (Zx\Mg\Mg::$request); what writes outside the request (the database, the cache, mails) is a
 * note, not an effect.
 */

namespace Psr\Log {
    if (!interface_exists(LoggerInterface::class)) {
        interface LoggerInterface
        {
        }
        class NullLogger implements LoggerInterface
        {
            public function __call($m, $a)
            {
            }
        }
    }
}

namespace Magento\Framework {
    interface ObjectManagerInterface
    {
        public function create($type, array $arguments = []);

        public function get($type);

        public function configure(array $configuration);
    }

    interface UrlInterface
    {
        public const URL_TYPE_LINK = 'link';
        public const URL_TYPE_WEB = 'web';
        public const URL_TYPE_MEDIA = 'media';
        public const URL_TYPE_STATIC = 'static';
    }
}

namespace Magento\Framework\App {
    interface ProductMetadataInterface
    {
    }

    interface RequestInterface
    {
    }

    interface CacheInterface
    {
    }
}

namespace Magento\Framework\App\Config {
    interface ScopeConfigInterface
    {
        public const SCOPE_TYPE_DEFAULT = 'default';
    }

    interface ReinitableConfigInterface extends ScopeConfigInterface
    {
    }
}

namespace Magento\Framework\App\Config\Storage {
    interface WriterInterface
    {
    }
}

namespace Magento\Framework\Module {
    interface ModuleListInterface
    {
    }
}

namespace Magento\Framework\Event {
    interface ObserverInterface
    {
        public function execute(Observer $observer);
    }

    interface ManagerInterface
    {
        public function dispatch($eventName, array $data = []);
    }
}

namespace Magento\Framework\Message {
    interface ManagerInterface
    {
    }

    interface MessageInterface
    {
        public const TYPE_ERROR = 'error';
        public const TYPE_WARNING = 'warning';
        public const TYPE_NOTICE = 'notice';
        public const TYPE_SUCCESS = 'success';
    }
}

namespace Magento\Framework\Serialize {
    interface SerializerInterface
    {
        public function serialize($data);

        public function unserialize($string);
    }
}

namespace Magento\Framework\Pricing {
    interface PriceCurrencyInterface
    {
        public const DEFAULT_PRECISION = 2;
    }
}

namespace Magento\Framework\Locale {
    interface ResolverInterface
    {
    }

    interface FormatInterface
    {
    }
}

namespace Magento\Framework\Stdlib\DateTime {
    interface TimezoneInterface
    {
    }
}

namespace Magento\Store\Model {
    interface ScopeInterface
    {
        public const SCOPE_STORES = 'stores';
        public const SCOPE_GROUPS = 'groups';
        public const SCOPE_WEBSITES = 'websites';
        public const SCOPE_STORE = 'store';
        public const SCOPE_GROUP = 'group';
        public const SCOPE_WEBSITE = 'website';
    }

    interface StoreManagerInterface
    {
    }
}

namespace Magento\Store\Api\Data {
    interface StoreInterface
    {
    }
}

namespace Magento\Customer\Api\Data {
    interface CustomerInterface
    {
    }

    interface GroupInterface
    {
        public const NOT_LOGGED_IN_ID = 0;
        public const CUST_GROUP_ALL = 32000;
    }
}

namespace Magento\Catalog\Api\Data {
    interface ProductInterface
    {
    }
}

namespace Magento\Framework\Api {
    interface ExtensibleDataInterface
    {
    }

    interface CustomAttributesDataInterface extends ExtensibleDataInterface
    {
    }

    interface ExtensionAttributesInterface
    {
    }
}

namespace Magento\Customer\Api {
    interface CustomerRepositoryInterface
    {
    }

    interface GroupRepositoryInterface
    {
    }
}

namespace Magento\Catalog\Api {
    interface ProductRepositoryInterface
    {
    }
}

namespace Magento\Quote\Model\Quote\Address\Total {
    interface CollectorInterface
    {
    }

    interface ReaderInterface
    {
    }
}

namespace Zx\Mg {
    if (class_exists(\Psr\Log\NullLogger::class)) {
        final class Logger extends \Psr\Log\NullLogger
        {
        }
    }

    /** snake_case of a getter's name, as Magento's DataObject reads it */
    function underscore(string $name): string
    {
        static $cache = [];

        return $cache[$name] ??= strtolower(trim(preg_replace('/([A-Z]|[0-9]+)/', '_$1', $name), '_'));
    }
}

namespace {
    // PHP 8.5's array_first() and array_last(), which modules use through symfony/polyfill-php85; the host's PHP may be older
    if (!function_exists('array_first')) {
        function array_first(array $array): mixed
        {
            return $array === [] ? null : $array[array_key_first($array)];
        }
    }
    if (!function_exists('array_last')) {
        function array_last(array $array): mixed
        {
            return $array === [] ? null : $array[array_key_last($array)];
        }
    }

    if (!function_exists('__')) {
        function __(...$args)
        {
            // WordPress and Magento both name their translation __(): one process may carry both (a bundle of the port).
            // A WordPress extension's code (its callbacks, its loading) gets WordPress's, a Magento module's gets Magento's.
            $text = array_shift($args);
            $wordpress = \class_exists('Zx\\Wp\\Wp', false) && (!\class_exists('Zx\\Mg\\Mg', false) || \Zx\Wp\Wp::owner() !== null);
            if ($wordpress) {
                $domain = (string) ($args[0] ?? 'default');

                return apply_filters('gettext', (string) $text, (string) $text, $domain);
            }

            return new \Magento\Framework\Phrase((string) $text, isset($args[0]) && \is_array($args[0]) ? $args[0] : $args);
        }
    }
}

namespace Magento\Framework {
    class DataObject implements \ArrayAccess
    {
        protected $_data = [];

        public function __construct(array $data = [])
        {
            $this->_data = $data;
        }

        public function addData(array $arr)
        {
            foreach ($arr as $k => $v) {
                $this->setData($k, $v);
            }

            return $this;
        }

        public function setData($key, $value = null)
        {
            if ($key === (array) $key) {
                $this->_data = $key;
            } else {
                $this->_data[$key] = $value;
            }

            return $this;
        }

        public function unsetData($key = null)
        {
            if ($key === null) {
                $this->setData([]);
            } elseif (is_string($key)) {
                unset($this->_data[$key]);
            } elseif ($key === (array) $key) {
                foreach ($key as $k) {
                    unset($this->_data[$k]);
                }
            }

            return $this;
        }

        public function getData($key = '', $index = null)
        {
            if ($key === '') {
                return $this->_data;
            }
            $data = $this->_data[$key] ?? null;
            if ($data === null && is_string($key) && str_contains($key, '/')) {
                $data = $this->getDataByPath($key);
            }
            if ($index !== null) {
                if ($data === (array) $data) {
                    $data = $data[$index] ?? null;
                } elseif (is_string($data)) {
                    $data = explode(PHP_EOL, $data)[$index] ?? null;
                } elseif ($data instanceof DataObject) {
                    $data = $data->getData($index);
                } else {
                    $data = null;
                }
            }

            return $data;
        }

        public function getDataByPath($path)
        {
            $data = $this->_data;
            foreach (explode('/', (string) $path) as $k) {
                if (is_array($data) && isset($data[$k])) {
                    $data = $data[$k];
                } elseif ($data instanceof DataObject) {
                    $data = $data->getDataByKey($k);
                } else {
                    return null;
                }
            }

            return $data;
        }

        public function getDataByKey($key)
        {
            return $this->_data[$key] ?? null;
        }

        public function setDataUsingMethod($key, $args = [])
        {
            $this->{'set' . str_replace('_', '', ucwords((string) $key, '_'))}($args);

            return $this;
        }

        public function getDataUsingMethod($key, $args = null)
        {
            return $this->{'get' . str_replace('_', '', ucwords((string) $key, '_'))}($args);
        }

        public function hasData($key = '')
        {
            if (empty($key) || !is_string($key)) {
                return !empty($this->_data);
            }

            return array_key_exists($key, $this->_data);
        }

        public function toArray(array $keys = [])
        {
            if ($keys === []) {
                return $this->_data;
            }
            $out = [];
            foreach ($keys as $k) {
                $out[$k] = $this->_data[$k] ?? null;
            }

            return $out;
        }

        public function convertToArray(array $keys = [])
        {
            return $this->toArray($keys);
        }

        public function toJson(array $keys = [])
        {
            return json_encode($this->toArray($keys));
        }

        public function isEmpty()
        {
            return empty($this->_data);
        }

        public function __call($method, $args)
        {
            $k = \Zx\Mg\underscore(substr($method, 3));
            switch (substr($method, 0, 3)) {
                case 'get':
                    return $this->getData($k, $args[0] ?? null);
                case 'set':
                    return $this->setData($k, $args[0] ?? null);
                case 'uns':
                    return $this->unsetData($k);
                case 'has':
                    return isset($this->_data[$k]);
            }
            \Zx\Mg\Mg::unsupported(static::class . '::' . $method . '()');
        }

        public function offsetSet(mixed $offset, mixed $value): void
        {
            $this->_data[$offset] = $value;
        }

        public function offsetExists(mixed $offset): bool
        {
            return isset($this->_data[$offset]) || array_key_exists($offset, $this->_data);
        }

        public function offsetUnset(mixed $offset): void
        {
            unset($this->_data[$offset]);
        }

        public function offsetGet(mixed $offset): mixed
        {
            return $this->_data[$offset] ?? null;
        }
    }

    class Phrase implements \JsonSerializable, \Stringable
    {
        public function __construct(private string $text, private array $arguments = [])
        {
        }

        public function render()
        {
            $text = $this->text;
            foreach ($this->arguments as $k => $v) {
                $text = str_replace('%' . (is_int($k) ? $k + 1 : $k), (string) $v, $text);
            }

            return $text;
        }

        public function getText()
        {
            return $this->text;
        }

        public function getArguments()
        {
            return $this->arguments;
        }

        public function __toString(): string
        {
            return $this->render();
        }

        public function jsonSerialize(): mixed
        {
            return $this->render();
        }
    }

    class Escaper
    {
        public function escapeHtml($data, $allowedTags = null)
        {
            return is_array($data) ? array_map(fn ($d) => $this->escapeHtml($d), $data) : htmlspecialchars((string) $data, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
        }

        public function escapeHtmlAttr($string, $escapeSingleQuote = true)
        {
            return htmlspecialchars((string) $string, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
        }

        public function escapeUrl($string)
        {
            return htmlspecialchars((string) $string, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
        }

        public function escapeJs($string)
        {
            return addslashes((string) $string);
        }

        public function escapeQuote($data, $addSlashes = false)
        {
            return $addSlashes ? addslashes((string) $data) : htmlspecialchars((string) $data, ENT_QUOTES);
        }
    }

    class Registry implements \Zx\Mg\RequestScoped
    {
        private array $registry = [];

        public function registry($key)
        {
            return $this->registry[$key] ?? null;
        }

        public function register($key, $value, $graceful = false)
        {
            $this->registry[$key] = $value;
        }

        public function unregister($key)
        {
            unset($this->registry[$key]);
        }
    }

    class Url implements UrlInterface
    {
        public function getUrl($routePath = null, $routeParams = null)
        {
            return rtrim((string) (\Zx\Mg\Mg::$request['store']['url'] ?? ''), '/') . '/' . ltrim((string) $routePath, '/');
        }

        public function getBaseUrl($params = [])
        {
            return rtrim((string) (\Zx\Mg\Mg::$request['store']['url'] ?? ''), '/') . '/';
        }

        public function getCurrentUrl()
        {
            return $this->getBaseUrl();
        }
    }
}

namespace Magento\Framework\Model {
    abstract class AbstractModel extends \Magento\Framework\DataObject
    {
        /**
         * Magento's models take (Context, Registry, resource, collection, array $data) and pass them on to
         * parent::__construct(); the runtime's own take the data alone. Either way the data is the array.
         */
        public function __construct(...$args)
        {
            $data = [];
            foreach ($args as $a) {
                if (\is_array($a)) {
                    $data = $a;
                }
            }
            parent::__construct($data);
            if (method_exists($this, '_construct')) {
                $this->_construct();
            }
        }

        protected $_eventPrefix = 'core_abstract';

        protected $_resourceName = null;

        /** the model's resource model (its table): kept as a name, the shop stores the data */
        protected function _init($resourceModel)
        {
            $this->_resourceName = $resourceModel;
        }

        protected $_eventObject = 'object';

        public function getId()
        {
            return $this->_data['entity_id'] ?? $this->_data['id'] ?? null;
        }

        public function setId($value)
        {
            return $this->setData('entity_id', $value);
        }

        public function save()
        {
            return $this;
        }

        public function load($modelId, $field = null)
        {
            return $this;
        }

        public function delete()
        {
            return $this;
        }

        public function getOrigData($key = null)
        {
            return $key === null ? $this->_data : ($this->_data[$key] ?? null);
        }

        public function dataHasChangedFor($field)
        {
            return false;
        }

        public function isObjectNew($flag = null)
        {
            return false;
        }

        public function getResource()
        {
            return new \Zx\Mg\StandIn();
        }
    }

    /**
     * A model with extension attributes (extension_attributes.xml of other modules): its getExtensionAttributes()
     * is the generated <Interface>Extension, a data object whose getters and setters are its attributes.
     */
    abstract class AbstractExtensibleModel extends AbstractModel implements \Magento\Framework\Api\CustomAttributesDataInterface
    {
        /** @var string|null the data interface whose Extension class Magento generates for this model */
        protected $zxDataInterface = null;

        public function getExtensionAttributes()
        {
            if (!isset($this->_data['extension_attributes'])) {
                $class = $this->zxDataInterface !== null ? preg_replace('/Interface$/', 'Extension', $this->zxDataInterface) : null;
                $this->_data['extension_attributes'] = $class !== null && class_exists($class) ? new $class() : new \Zx\Mg\Extension();
            }

            return $this->_data['extension_attributes'];
        }

        public function setExtensionAttributes($extensionAttributes)
        {
            $this->_data['extension_attributes'] = $extensionAttributes;

            return $this;
        }

        public function getCustomAttribute($attributeCode)
        {
            $v = $this->getData($attributeCode);

            return $v === null ? null : new \Magento\Framework\DataObject(['attribute_code' => $attributeCode, 'value' => $v]);
        }

        public function getCustomAttributes()
        {
            return [];
        }

        public function setCustomAttribute($attributeCode, $attributeValue)
        {
            return $this->setData($attributeCode, $attributeValue);
        }
    }
}

namespace Zx\Mg {
    /** The extension attributes of a model: what other code sets on it, read back by name. */
    class Extension extends \Magento\Framework\DataObject implements \Magento\Framework\Api\ExtensionAttributesInterface
    {
    }
}

namespace Magento\Framework\Api {
    /** Magento's data objects of service contracts: values by key, set through setData() and read with _get(). */
    abstract class AbstractSimpleObject
    {
        protected $_data;

        public function __construct(array $data = [])
        {
            $this->_data = $data;
        }

        protected function _get($key)
        {
            return $this->_data[$key] ?? null;
        }

        public function setData($key, $value)
        {
            $this->_data[$key] = $value;

            return $this;
        }

        public function __toArray()
        {
            $out = [];
            foreach ($this->_data as $k => $v) {
                $out[$k] = $v instanceof self ? $v->__toArray() : (\is_array($v) ? array_map(static fn ($x) => $x instanceof self ? $x->__toArray() : $x, $v) : $v);
            }

            return $out;
        }
    }

    abstract class AbstractExtensibleObject extends AbstractSimpleObject implements CustomAttributesDataInterface
    {
        public const EXTENSION_ATTRIBUTES_KEY = 'extension_attributes';

        public const CUSTOM_ATTRIBUTES = 'custom_attributes';

        public function getExtensionAttributes()
        {
            return $this->_data[self::EXTENSION_ATTRIBUTES_KEY] ??= new \Zx\Mg\Extension();
        }

        protected function _setExtensionAttributes($extensionAttributes)
        {
            $this->_data[self::EXTENSION_ATTRIBUTES_KEY] = $extensionAttributes;

            return $this;
        }

        public function getCustomAttribute($attributeCode)
        {
            return $this->_data[self::CUSTOM_ATTRIBUTES][$attributeCode] ?? null;
        }

        public function getCustomAttributes()
        {
            return array_values((array) ($this->_data[self::CUSTOM_ATTRIBUTES] ?? []));
        }

        public function setCustomAttribute($attributeCode, $attributeValue)
        {
            $this->_data[self::CUSTOM_ATTRIBUTES][$attributeCode] = new \Magento\Framework\DataObject(['attribute_code' => $attributeCode, 'value' => $attributeValue]);

            return $this;
        }
    }
}

namespace Magento\Framework\App {
    class ObjectManager
    {
        private static ?\Magento\Framework\ObjectManagerInterface $instance = null;

        public static function getInstance()
        {
            return self::$instance;
        }

        public static function setInstance(\Magento\Framework\ObjectManagerInterface $om)
        {
            self::$instance = $om;
        }
    }

    class Area
    {
        public const AREA_GLOBAL = 'global';
        public const AREA_FRONTEND = 'frontend';
        public const AREA_ADMINHTML = 'adminhtml';
        public const AREA_ADMIN = 'admin';
        public const AREA_CRONTAB = 'crontab';
        public const AREA_WEBAPI_REST = 'webapi_rest';
        public const AREA_WEBAPI_SOAP = 'webapi_soap';
        public const AREA_GRAPHQL = 'graphql';
    }

    class State
    {
        public const MODE_DEFAULT = 'default';
        public const MODE_DEVELOPER = 'developer';
        public const MODE_PRODUCTION = 'production';

        /** the area of the code that runs: the storefront, or Magento's REST checkout while it assigns addresses */
        public static string $area = Area::AREA_FRONTEND;

        public function getAreaCode()
        {
            return self::$area;
        }

        public function setAreaCode($code)
        {
        }

        public function getMode()
        {
            return self::MODE_PRODUCTION;
        }

        public function emulateAreaCode($areaCode, $callback, $params = [])
        {
            return $callback(...$params);
        }

        public function isAreaCodeEmulated()
        {
            return false;
        }
    }

    class ProductMetadata implements ProductMetadataInterface
    {
        public function getVersion()
        {
            return '2.4.7';
        }

        public function getEdition()
        {
            return 'Community';
        }

        public function getName()
        {
            return 'Magento';
        }
    }

    class Cache implements CacheInterface
    {
        public function load($identifier)
        {
            return false;
        }

        public function save($data, $identifier, $tags = [], $lifeTime = null)
        {
            return true;
        }

        public function remove($identifier)
        {
            return true;
        }

        public function clean($tags = [])
        {
            return true;
        }
    }

    class Config implements Config\ScopeConfigInterface, Config\ReinitableConfigInterface
    {
        public function getValue($path, $scopeType = Config\ScopeConfigInterface::SCOPE_TYPE_DEFAULT, $scopeCode = null)
        {
            return \Zx\Mg\Mg::value((string) $path);
        }

        public function isSetFlag($path, $scopeType = Config\ScopeConfigInterface::SCOPE_TYPE_DEFAULT, $scopeCode = null)
        {
            $v = \Zx\Mg\Mg::value((string) $path);

            return !empty($v) && strtolower((string) $v) !== 'false';
        }

        public function reinit()
        {
            return $this;
        }

        public function setValue($path, $value, $scope = Config\ScopeConfigInterface::SCOPE_TYPE_DEFAULT, $scopeCode = null)
        {
            \Zx\Mg\Mg::$written[$path] = $value;
        }

        public function clean()
        {
        }
    }

    class MutableScopeConfig extends Config
    {
    }
}

namespace Magento\Framework\App\Config {
    class Value extends \Magento\Framework\DataObject
    {
    }
}

namespace Magento\Framework\App\Config\Storage {
    class Writer implements WriterInterface
    {
        public function save($path, $value, $scope = 'default', $scopeId = 0)
        {
            \Zx\Mg\Mg::$written[$path] = $value;
            \Zx\Mg\Mg::note('config written in the request (not kept)', (string) $path);
        }

        public function delete($path, $scope = 'default', $scopeId = 0)
        {
            unset(\Zx\Mg\Mg::$written[$path]);
        }
    }
}

namespace Magento\Framework\App\Request {
    class Http extends \Magento\Framework\DataObject implements \Magento\Framework\App\RequestInterface
    {
        public function getParam($key, $default = null)
        {
            return \Zx\Mg\Mg::$request['params'][$key] ?? $default;
        }

        public function getParams()
        {
            return (array) (\Zx\Mg\Mg::$request['params'] ?? []);
        }

        public function getPost($key = null, $default = null)
        {
            return $key === null ? $this->getParams() : $this->getParam($key, $default);
        }

        public function isSecure()
        {
            return str_starts_with((string) (\Zx\Mg\Mg::$request['store']['url'] ?? ''), 'https');
        }

        public function getFullActionName($delimiter = '_')
        {
            return (string) (\Zx\Mg\Mg::$request['action'] ?? '');
        }

        public function getModuleName()
        {
            return explode('_', $this->getFullActionName())[0];
        }

        public function getControllerName()
        {
            return explode('_', $this->getFullActionName())[1] ?? '';
        }

        public function getActionName()
        {
            return explode('_', $this->getFullActionName())[2] ?? '';
        }

        public function isAjax()
        {
            return false;
        }

        public function getClientIp()
        {
            return (string) (\Zx\Mg\Mg::$request['ip'] ?? '');
        }

        public function getContent()
        {
            return '';
        }
    }
}

namespace Magento\Framework\App\Helper {
    class Context
    {
        public function __construct(
            protected \Magento\Framework\App\Config\ScopeConfigInterface $scopeConfig,
            protected \Magento\Framework\App\RequestInterface $httpRequest,
            protected \Magento\Framework\UrlInterface $urlBuilder,
            protected \Magento\Framework\Event\ManagerInterface $eventManager,
            protected \Magento\Framework\Module\Manager $moduleManager,
            protected \Magento\Framework\App\CacheInterface $cache
        ) {
        }

        public function getScopeConfig()
        {
            return $this->scopeConfig;
        }

        public function getRequest()
        {
            return $this->httpRequest;
        }

        public function getUrlBuilder()
        {
            return $this->urlBuilder;
        }

        public function getEventManager()
        {
            return $this->eventManager;
        }

        public function getLogger()
        {
            return \Zx\Mg\Mg::$om->get(\Psr\Log\LoggerInterface::class);
        }

        public function getModuleManager()
        {
            return $this->moduleManager;
        }

        public function getCacheConfig()
        {
            return $this->cache;
        }
    }

    abstract class AbstractHelper
    {
        protected $_moduleName;
        protected $_request;
        protected $_moduleManager;
        protected $_logger;
        protected $_urlBuilder;
        protected $_httpHeader;
        protected $_eventManager;
        protected $_remoteAddress;
        protected $_cacheConfig;
        protected $urlEncoder;
        protected $urlDecoder;
        protected $scopeConfig;

        public function __construct(Context $context)
        {
            $this->_moduleManager = $context->getModuleManager();
            $this->_logger = $context->getLogger();
            $this->_request = $context->getRequest();
            $this->_urlBuilder = $context->getUrlBuilder();
            $this->_eventManager = $context->getEventManager();
            $this->scopeConfig = $context->getScopeConfig();
            $this->_cacheConfig = $context->getCacheConfig();
        }

        protected function _getRequest()
        {
            return $this->_request;
        }

        protected function _getModuleName()
        {
            return $this->_moduleName ??= str_replace('\\', '_', substr(static::class, 0, (int) strpos(static::class, '\\Helper')));
        }

        public function isModuleOutputEnabled($moduleName = null)
        {
            return true;
        }

        protected function _getUrl($route, $params = [])
        {
            return $this->_urlBuilder->getUrl($route, $params);
        }
    }

    class Data extends AbstractHelper
    {
    }
}

namespace Magento\Framework\Module {
    class Manager
    {
        public function isEnabled($moduleName)
        {
            return isset(\Zx\Mg\Mg::$modules[(string) $moduleName]) || str_starts_with((string) $moduleName, 'Magento_');
        }

        public function isOutputEnabled($moduleName)
        {
            return $this->isEnabled($moduleName);
        }
    }

    class ModuleList implements ModuleListInterface
    {
        public function getNames()
        {
            return array_keys(\Zx\Mg\Mg::$modules);
        }

        public function has($name)
        {
            return isset(\Zx\Mg\Mg::$modules[(string) $name]);
        }

        public function getOne($name)
        {
            return $this->has($name) ? ['name' => $name, 'setup_version' => \Zx\Mg\Mg::$modules[(string) $name]['conf']['version'] ?? null] : null;
        }

        public function getAll()
        {
            $out = [];
            foreach (array_keys(\Zx\Mg\Mg::$modules) as $name) {
                $out[$name] = $this->getOne($name);
            }

            return $out;
        }
    }
}

namespace Magento\Framework\Event {
    class Event extends \Magento\Framework\DataObject
    {
        public function getName()
        {
            return $this->_data['name'] ?? null;
        }
    }

    class Observer extends \Magento\Framework\DataObject
    {
        public function getEvent()
        {
            return $this->_data['event'] ?? null;
        }

        public function getEventName()
        {
            return $this->getEvent()?->getName();
        }
    }

    /** events.xml of the module: each observer, made by the object manager, gets the event's data. */
    class Manager implements ManagerInterface
    {
        /** @var list<string> */
        public static array $fired = [];

        public function dispatch($eventName, array $data = [])
        {
            $eventName = strtolower((string) $eventName);
            $observers = (array) (\Zx\Mg\Mg::$conf['events'][$eventName] ?? []);
            if ($observers === []) {
                return;
            }
            self::$fired[] = $eventName;
            $event = new Event($data + ['name' => $eventName]);
            foreach ($observers as $o) {
                if (!empty($o['disabled']) || empty($o['instance']) || !\Zx\Mg\Mg::takesPart($o['module'] ?? null)) {
                    continue;
                }
                $instance = ($o['shared'] ?? true) ? \Zx\Mg\Mg::$om->get($o['instance']) : \Zx\Mg\Mg::$om->create($o['instance']);
                $observer = new Observer($data + ['event' => $event, 'name' => $o['name'] ?? '']);
                $method = $o['method'] ?? 'execute';
                $instance->{$method}($observer);
            }
        }
    }
}

namespace Magento\Framework\Message {
    /** What the module tells the customer: an error blocks the order, as the bridge reads it. */
    class Manager implements ManagerInterface
    {
        private function add(string $type, $text)
        {
            \Zx\Mg\Mg::$messages[] = ['type' => $type, 'text' => (string) $text];

            return $this;
        }

        public function addErrorMessage($message, $group = null)
        {
            return $this->add('error', $message);
        }

        public function addError($message, $group = null)
        {
            return $this->add('error', $message);
        }

        public function addWarningMessage($message, $group = null)
        {
            return $this->add('warning', $message);
        }

        public function addWarning($message, $group = null)
        {
            return $this->add('warning', $message);
        }

        public function addNoticeMessage($message, $group = null)
        {
            return $this->add('notice', $message);
        }

        public function addNotice($message, $group = null)
        {
            return $this->add('notice', $message);
        }

        public function addSuccessMessage($message, $group = null)
        {
            return $this->add('success', $message);
        }

        public function addSuccess($message, $group = null)
        {
            return $this->add('success', $message);
        }

        public function addExceptionMessage(\Throwable $exception, $alternativeText = null, $group = null)
        {
            return $this->add('error', $alternativeText ?? $exception->getMessage());
        }

        public function addComplexErrorMessage($identifier, array $data = [], $group = null)
        {
            return $this->add('error', $data['message'] ?? $identifier);
        }

        public function addComplexNoticeMessage($identifier, array $data = [], $group = null)
        {
            return $this->add('notice', $data['message'] ?? $identifier);
        }

        public function addComplexSuccessMessage($identifier, array $data = [], $group = null)
        {
            return $this->add('success', $data['message'] ?? $identifier);
        }

        public function getMessages($clear = false, $group = null)
        {
            return new \Magento\Framework\DataObject(['items' => \Zx\Mg\Mg::$messages]);
        }
    }
}

namespace Magento\Framework\Exception {
    class LocalizedException extends \Exception
    {
        protected $phrase;

        public function __construct($phrase = null, $cause = null, $code = 0)
        {
            $this->phrase = $phrase instanceof \Magento\Framework\Phrase ? $phrase : new \Magento\Framework\Phrase((string) $phrase);
            parent::__construct($this->phrase->render(), (int) $code, $cause instanceof \Throwable ? $cause : null);
        }

        public function getRawMessage()
        {
            return $this->phrase->getText();
        }

        public function getParameters()
        {
            return $this->phrase->getArguments();
        }

        public function getLogMessage()
        {
            return $this->getMessage();
        }
    }

    class NoSuchEntityException extends LocalizedException
    {
        public static function singleField($fieldName, $fieldValue)
        {
            return new self(new \Magento\Framework\Phrase('No such entity with %fieldName = %fieldValue', ['fieldName' => $fieldName, 'fieldValue' => $fieldValue]));
        }
    }

    class InputException extends LocalizedException
    {
        public static function requiredField($fieldName)
        {
            return new self(new \Magento\Framework\Phrase('"%fieldName" is required. Enter and try again.', ['fieldName' => $fieldName]));
        }

        public static function invalidFieldValue($fieldName, $fieldValue)
        {
            return new self(new \Magento\Framework\Phrase('Invalid value of "%value" provided for the %fieldName field.', ['fieldName' => $fieldName, 'value' => $fieldValue]));
        }
    }

    class CouldNotSaveException extends LocalizedException
    {
    }

    class CouldNotDeleteException extends LocalizedException
    {
    }

    class ValidatorException extends LocalizedException
    {
    }

    class StateException extends LocalizedException
    {
    }

    class PaymentException extends LocalizedException
    {
    }

    class NotFoundException extends LocalizedException
    {
    }

    class AuthorizationException extends LocalizedException
    {
    }

    class AuthenticationException extends LocalizedException
    {
    }

    class AlreadyExistsException extends LocalizedException
    {
    }

    class ConfigurationMismatchException extends LocalizedException
    {
    }

    class SecurityViolationException extends LocalizedException
    {
    }

    class IntegrationException extends LocalizedException
    {
    }

    class EmailNotConfirmedException extends LocalizedException
    {
    }

    class RuntimeException extends LocalizedException
    {
    }
}

namespace Magento\Framework\Serialize {
}

namespace Magento\Framework\Serialize\Serializer {
    class Json implements \Magento\Framework\Serialize\SerializerInterface
    {
        public function serialize($data)
        {
            $out = json_encode($data);
            if ($out === false) {
                throw new \InvalidArgumentException('Unable to serialize value. Error: ' . json_last_error_msg());
            }

            return $out;
        }

        public function unserialize($string)
        {
            if ($string === null || $string === '') {
                throw new \InvalidArgumentException('Unable to unserialize value.');
            }
            $out = json_decode((string) $string, true);
            if (json_last_error() !== JSON_ERROR_NONE) {
                throw new \InvalidArgumentException('Unable to unserialize value. Error: ' . json_last_error_msg());
            }

            return $out;
        }
    }

    class JsonHexTag extends Json
    {
    }

    class Base64Json extends Json
    {
        public function unserialize($string)
        {
            $d = base64_decode((string) $string, true);

            return parent::unserialize($d !== false && json_decode($d) !== null ? $d : $string);
        }
    }
}

namespace Magento\Framework\Math {
    class Random
    {
        public function getRandomString($length, $chars = null)
        {
            $chars ??= 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
            $s = '';
            for ($i = 0; $i < $length; $i++) {
                $s .= $chars[random_int(0, \strlen($chars) - 1)];
            }

            return $s;
        }

        public function getUniqueHash($prefix = '')
        {
            return $prefix . bin2hex(random_bytes(16));
        }
    }
}

namespace Magento\Framework\Pricing {
}

namespace Magento\Framework\Pricing\Helper {
    class Data
    {
        public function __construct(private \Magento\Framework\Pricing\PriceCurrencyInterface $priceCurrency)
        {
        }

        public function currency($value, $format = true, $includeContainer = true)
        {
            return $format ? $this->priceCurrency->convertAndFormat($value, $includeContainer) : $this->priceCurrency->convert($value);
        }

        public function currencyByStore($value, $store = null, $format = true, $includeContainer = true)
        {
            return $this->currency($value, $format, $includeContainer);
        }
    }
}

namespace Magento\Framework\Locale {
    class Resolver implements ResolverInterface
    {
        public function getLocale()
        {
            return (string) (\Zx\Mg\Mg::$request['store']['locale'] ?? 'en_US');
        }

        public function getDefaultLocale()
        {
            return $this->getLocale();
        }

        public function emulate($scopeId)
        {
            return $this->getLocale();
        }

        public function revert()
        {
            return $this->getLocale();
        }
    }

    class Format implements FormatInterface
    {
        public function getNumber($value)
        {
            if (is_numeric($value)) {
                return (float) $value;
            }
            $s = str_replace([' ', "\u{a0}"], '', (string) $value);
            $comma = strrpos($s, ',');
            $dot = strrpos($s, '.');
            if ($comma !== false && ($dot === false || $comma > $dot)) {
                $s = str_replace(['.', ','], ['', '.'], $s);
            } else {
                $s = str_replace(',', '', $s);
            }

            return (float) $s;
        }

        public function getPriceFormat($localeCode = null, $currencyCode = null)
        {
            $c = \Zx\Mg\Mg::$request['store'] ?? [];
            $comma = !str_starts_with((string) ($c['locale'] ?? 'en'), 'en');

            return ['pattern' => '%s', 'precision' => (int) ($c['decimals'] ?? 2), 'requiredPrecision' => (int) ($c['decimals'] ?? 2),
                'decimalSymbol' => $comma ? ',' : '.', 'groupSymbol' => $comma ? '.' : ',', 'groupLength' => 3, 'integerRequired' => false];
        }
    }
}

namespace Magento\Framework\Stdlib\DateTime {
    class Timezone implements TimezoneInterface
    {
        public function getConfigTimezone($scopeType = null, $scopeCode = null)
        {
            return (string) (\Zx\Mg\Mg::$request['store']['timezone'] ?? 'UTC');
        }

        public function date($date = null, $locale = null, $useTimezone = true, $includeTime = true)
        {
            $tz = new \DateTimeZone($useTimezone ? $this->getConfigTimezone() : 'UTC');
            if ($date instanceof \DateTimeInterface) {
                return (new \DateTime('@' . $date->getTimestamp()))->setTimezone($tz);
            }

            return is_numeric($date) ? (new \DateTime('@' . $date))->setTimezone($tz) : new \DateTime($date ?? 'now', $tz);
        }

        public function scopeDate($scope = null, $date = null, $includeTime = false)
        {
            return $this->date($date);
        }

        public function formatDate($date = null, $format = \IntlDateFormatter::SHORT, $showTime = false)
        {
            return $this->date($date)->format($showTime ? 'Y-m-d H:i' : 'Y-m-d');
        }

        public function formatDateTime($date, $dateType = null, $timeType = null, $locale = null, $timezone = null, $pattern = null)
        {
            return $this->date($date)->format('Y-m-d H:i:s');
        }

        public function getDefaultTimezone()
        {
            return 'UTC';
        }

        public function scopeTimeStamp($scope = null)
        {
            return time();
        }

        public function convertConfigTimeToUtc($date, $format = 'Y-m-d H:i:s')
        {
            return $this->date($date, null, false)->format($format);
        }
    }

    class DateTime
    {
        public function gmtDate($format = null, $input = null)
        {
            return gmdate($format ?? 'Y-m-d H:i:s', $input === null ? time() : (is_numeric($input) ? (int) $input : strtotime((string) $input)));
        }

        public function date($format = null, $input = null)
        {
            return date($format ?? 'Y-m-d H:i:s', $input === null ? time() : (is_numeric($input) ? (int) $input : strtotime((string) $input)));
        }

        public function gmtTimestamp($input = null)
        {
            return $input === null ? time() : (is_numeric($input) ? (int) $input : strtotime((string) $input));
        }

        public function timestamp($input = null)
        {
            return $this->gmtTimestamp($input);
        }
    }
}

namespace Magento\Framework\Stdlib {
    class DateTime
    {
        public const DATETIME_PHP_FORMAT = 'Y-m-d H:i:s';
        public const DATE_PHP_FORMAT = 'Y-m-d';

        public function formatDate($date, $includeTime = true)
        {
            $ts = $date instanceof \DateTimeInterface ? $date->getTimestamp() : (is_numeric($date) ? (int) $date : strtotime((string) $date));

            return date($includeTime ? self::DATETIME_PHP_FORMAT : self::DATE_PHP_FORMAT, $ts);
        }

        public function isEmptyDate($date)
        {
            return empty($date) || str_starts_with((string) $date, '0000-00-00');
        }
    }
}

namespace Magento\Store\Model {
    /** The shop's sales channel as Magento's store (and its website). */
    class Store extends \Magento\Framework\DataObject implements \Magento\Store\Api\Data\StoreInterface
    {
        public const DEFAULT_STORE_ID = 0;
        public const DISTRO_STORE_ID = 1;

        public function __construct(array $data = [])
        {
            $s = \Zx\Mg\Mg::$request['store'] ?? [];
            parent::__construct($data + ['store_id' => $s['id'] ?? 1, 'code' => $s['code'] ?? 'default', 'website_id' => 1, 'name' => $s['name'] ?? 'Default Store View']);
        }

        public function getId()
        {
            return $this->_data['store_id'];
        }

        public function getStoreId()
        {
            return $this->_data['store_id'];
        }

        public function getBaseCurrencyCode()
        {
            return (string) (\Zx\Mg\Mg::$request['store']['currency'] ?? 'EUR');
        }

        public function getCurrentCurrencyCode()
        {
            return $this->getBaseCurrencyCode();
        }

        public function getDefaultCurrencyCode()
        {
            return $this->getBaseCurrencyCode();
        }

        public function getCurrentCurrency()
        {
            return new \Magento\Directory\Model\Currency();
        }

        public function getBaseCurrency()
        {
            return new \Magento\Directory\Model\Currency();
        }

        public function getCurrentCurrencyRate()
        {
            return 1.0;
        }

        public function getBaseUrl($type = 'link', $secure = null)
        {
            return rtrim((string) (\Zx\Mg\Mg::$request['store']['url'] ?? ''), '/') . '/';
        }

        public function getConfig($path)
        {
            return \Zx\Mg\Mg::value((string) $path);
        }

        public function getWebsite()
        {
            return new \Magento\Framework\DataObject(['id' => 1, 'website_id' => 1, 'code' => 'base', 'name' => 'Main Website']);
        }

        public function getGroupId()
        {
            return 1;
        }

        public function isActive()
        {
            return true;
        }

        public function getLocaleCode()
        {
            return (string) (\Zx\Mg\Mg::$request['store']['locale'] ?? 'en_US');
        }
    }

    class StoreManager implements StoreManagerInterface, \Zx\Mg\RequestScoped
    {
        private ?Store $store = null;

        public function getStore($storeId = null)
        {
            return $this->store ??= new Store();
        }

        public function getStores($withDefault = false, $codeKey = false)
        {
            $s = $this->getStore();

            return [$codeKey ? $s->getCode() : $s->getId() => $s];
        }

        public function getWebsite($websiteId = null)
        {
            return $this->getStore()->getWebsite();
        }

        public function getWebsites($withDefault = false, $codeKey = false)
        {
            return [1 => $this->getWebsite()];
        }

        public function getGroup($groupId = null)
        {
            return new \Magento\Framework\DataObject(['id' => 1, 'group_id' => 1, 'default_store_id' => $this->getStore()->getId()]);
        }

        public function getDefaultStoreView()
        {
            return $this->getStore();
        }

        public function isSingleStoreMode()
        {
            return true;
        }

        public function hasSingleStore()
        {
            return true;
        }

        public function setCurrentStore($store)
        {
        }

        public function reinitStores()
        {
        }
    }
}

namespace Magento\Store\Api\Data {
}

namespace Magento\Directory\Model {
    /** The request's currency: the shop converts and rounds its own prices; a module's amounts are in it already. */
    class PriceCurrency implements \Magento\Framework\Pricing\PriceCurrencyInterface
    {
        public function convert($amount, $scope = null, $currency = null)
        {
            return (float) $amount * (float) (\Zx\Mg\Mg::$request['store']['rate'] ?? 1.0);
        }

        public function convertAndRound($amount, $scope = null, $currency = null, $precision = self::DEFAULT_PRECISION)
        {
            return $this->roundPrice($this->convert($amount), $precision);
        }

        public function format($amount, $includeContainer = true, $precision = self::DEFAULT_PRECISION, $scope = null, $currency = null)
        {
            return (new Currency())->format($amount, ['precision' => $precision], $includeContainer);
        }

        public function convertAndFormat($amount, $includeContainer = true, $precision = self::DEFAULT_PRECISION, $scope = null, $currency = null)
        {
            return $this->format($this->convert($amount), $includeContainer, $precision);
        }

        public function round($price)
        {
            return round((float) $price, 2);
        }

        public function roundPrice($price, $precision = self::DEFAULT_PRECISION)
        {
            return round((float) $price, (int) $precision);
        }

        public function getCurrency($scope = null, $currency = null)
        {
            return new Currency();
        }

        public function getCurrencySymbol($scope = null, $currency = null)
        {
            return (new Currency())->getCurrencySymbol();
        }
    }

    class Currency extends \Magento\Framework\DataObject
    {
        public function getCode()
        {
            return (string) (\Zx\Mg\Mg::$request['store']['currency'] ?? 'EUR');
        }

        public function getCurrencyCode()
        {
            return $this->getCode();
        }

        public function getCurrencySymbol()
        {
            return (string) (\Zx\Mg\Mg::$request['store']['symbol'] ?? '€');
        }

        public function getRate($toCurrency)
        {
            return 1.0;
        }

        public function convert($price, $toCurrency = null)
        {
            return (float) $price;
        }

        public function format($price, $options = [], $includeContainer = true, $addBrackets = false)
        {
            return $this->formatPrecision($price, $options['precision'] ?? 2, $options, $includeContainer, $addBrackets);
        }

        public function formatPrecision($price, $precision, $options = [], $includeContainer = true, $addBrackets = false)
        {
            $f = (new \Magento\Framework\Locale\Format())->getPriceFormat();
            $s = number_format((float) $price, (int) $precision, $f['decimalSymbol'], $f['groupSymbol']);
            $s = $f['decimalSymbol'] === ',' ? $s . "\u{a0}" . $this->getCurrencySymbol() : $this->getCurrencySymbol() . $s;
            $s = $addBrackets ? '[' . $s . ']' : $s;

            return $includeContainer ? '<span class="price">' . $s . '</span>' : $s;
        }

        public function formatTxt($price, $options = [])
        {
            return $this->format($price, $options, false);
        }

        public function getOutputFormat()
        {
            return '%s';
        }
    }
}

namespace Magento\Customer\Model {
    class Group
    {
        public const NOT_LOGGED_IN_ID = 0;
        public const CUST_GROUP_ALL = 32000;
        public const GROUP_CODE_MAX_LENGTH = 32;
    }

    /** The request's customer: logged in or a guest, its customer group. */
    class Session extends \Magento\Framework\DataObject implements \Zx\Mg\RequestScoped
    {
        public function isLoggedIn()
        {
            return (bool) (\Zx\Mg\Mg::$request['customer']['loggedIn'] ?? false);
        }

        public function getCustomerId()
        {
            return $this->isLoggedIn() ? (\Zx\Mg\Mg::$request['customer']['id'] ?? null) : null;
        }

        public function getId()
        {
            return $this->getCustomerId();
        }

        public function getCustomerGroupId()
        {
            return $this->isLoggedIn() ? (\Zx\Mg\Mg::$request['customer']['group'] ?? Group::NOT_LOGGED_IN_ID) : Group::NOT_LOGGED_IN_ID;
        }

        public function getCustomer()
        {
            return new Customer();
        }

        public function getCustomerData()
        {
            return new Data\Customer();
        }

        public function getCustomerDataObject()
        {
            return new Data\Customer();
        }

        public function getCustomerGroup()
        {
            return $this->getCustomerGroupId();
        }

        public function authenticate($loginUrl = null)
        {
            return $this->isLoggedIn();
        }
    }

    class Customer extends \Magento\Framework\DataObject
    {
        public function __construct(array $data = [])
        {
            $c = \Zx\Mg\Mg::$request['customer'] ?? [];
            parent::__construct($data + ['entity_id' => $c['id'] ?? null, 'id' => $c['id'] ?? null, 'email' => $c['email'] ?? null,
                'firstname' => $c['firstname'] ?? null, 'lastname' => $c['lastname'] ?? null,
                'group_id' => !empty($c['loggedIn']) ? ($c['group'] ?? 0) : 0, 'website_id' => 1, 'store_id' => \Zx\Mg\Mg::$request['store']['id'] ?? 1]);
        }

        public function getId()
        {
            return $this->_data['id'];
        }

        public function getName()
        {
            return trim(($this->_data['firstname'] ?? '') . ' ' . ($this->_data['lastname'] ?? ''));
        }

        public function getDataModel()
        {
            return new Data\Customer($this->_data);
        }
    }
}

namespace Magento\Customer\Model\Data {
    class Customer extends \Magento\Customer\Model\Customer implements \Magento\Customer\Api\Data\CustomerInterface
    {
        public function getCustomAttribute($code)
        {
            $v = \Zx\Mg\Mg::$request['customer']['attributes'][$code] ?? null;

            return $v === null ? null : new \Magento\Framework\DataObject(['attribute_code' => $code, 'value' => $v]);
        }

        public function getCustomAttributes()
        {
            $out = [];
            foreach ((array) (\Zx\Mg\Mg::$request['customer']['attributes'] ?? []) as $k => $v) {
                $out[] = new \Magento\Framework\DataObject(['attribute_code' => $k, 'value' => $v]);
            }

            return $out;
        }

        public function getAddresses()
        {
            return [];
        }

        public function getExtensionAttributes()
        {
            return new \Magento\Framework\DataObject();
        }
    }
}

namespace Magento\Customer\Api\Data {
}

namespace Magento\Customer\Model\ResourceModel {
    class CustomerRepository implements \Magento\Customer\Api\CustomerRepositoryInterface
    {
        public function getById($customerId)
        {
            if ((string) $customerId !== '' && (string) $customerId === (string) (\Zx\Mg\Mg::$request['customer']['id'] ?? '')) {
                return new \Magento\Customer\Model\Data\Customer();
            }
            throw \Magento\Framework\Exception\NoSuchEntityException::singleField('customerId', $customerId);
        }

        public function get($email, $websiteId = null)
        {
            if ((string) $email !== '' && (string) $email === (string) (\Zx\Mg\Mg::$request['customer']['email'] ?? '')) {
                return new \Magento\Customer\Model\Data\Customer();
            }
            throw \Magento\Framework\Exception\NoSuchEntityException::singleField('email', $email);
        }

        public function save($customer, $passwordHash = null)
        {
            \Zx\Mg\Mg::note('customer saved in the request (not kept)', (string) ($customer->getId() ?? ''));

            return $customer;
        }
    }

    class GroupRepository implements \Magento\Customer\Api\GroupRepositoryInterface
    {
        public function getById($id)
        {
            $groups = (array) (\Zx\Mg\Mg::$request['customerGroups'] ?? []);

            return new \Magento\Framework\DataObject(['id' => $id, 'code' => $groups[$id] ?? ((string) $id === '0' ? 'NOT LOGGED IN' : (string) $id), 'tax_class_id' => 3]);
        }
    }
}

namespace Magento\Checkout\Model {
    /** The request's checkout: its quote is the shop's cart. */
    class Session extends \Magento\Framework\DataObject implements \Zx\Mg\RequestScoped
    {
        public function getQuote()
        {
            return \Zx\Mg\Mg::quote();
        }

        public function getQuoteId()
        {
            return \Zx\Mg\Mg::quote()->getId();
        }

        public function hasQuote()
        {
            return true;
        }

        public function getLastRealOrder()
        {
            return \Zx\Mg\Mg::$order ?? new \Magento\Sales\Model\Order([]);
        }

        public function getLastOrderId()
        {
            return \Zx\Mg\Mg::$order?->getId();
        }

        public function getLastRealOrderId()
        {
            return \Zx\Mg\Mg::$order?->getIncrementId();
        }
    }

    class Cart extends \Magento\Framework\DataObject
    {
        public function getQuote()
        {
            return \Zx\Mg\Mg::quote();
        }

        public function getItems()
        {
            return \Zx\Mg\Mg::quote()->getAllItems();
        }

        public function getItemsCount()
        {
            return \Zx\Mg\Mg::quote()->getItemsCount();
        }

        public function getItemsQty()
        {
            return \Zx\Mg\Mg::quote()->getItemsQty();
        }

        public function getSummaryQty()
        {
            return \Zx\Mg\Mg::quote()->getItemsQty();
        }
    }
}

namespace Magento\Catalog\Model {
    /** A product of the cart (or of the request): its id, SKU, name, price and attributes as the shop sent them. */
    class Product extends \Magento\Framework\DataObject implements \Magento\Catalog\Api\Data\ProductInterface
    {
        /** @var array<string, \Magento\Framework\DataObject> */
        private array $customOptions = [];

        public function addCustomOption($code, $value, $product = null)
        {
            $this->customOptions[(string) $code] = new \Magento\Framework\DataObject(['code' => (string) $code, 'value' => $value, 'product' => $product ?? $this]);

            return $this;
        }

        public function getCustomOption($code)
        {
            return $this->customOptions[(string) $code] ?? null;
        }

        public function getCustomOptions()
        {
            return $this->customOptions;
        }

        public function getId()
        {
            return $this->_data['entity_id'] ?? $this->_data['id'] ?? null;
        }

        public function getFinalPrice($qty = null)
        {
            return (float) ($this->_data['final_price'] ?? $this->_data['price'] ?? 0);
        }

        public function getPrice()
        {
            return (float) ($this->_data['price'] ?? 0);
        }

        public function getTypeId()
        {
            return $this->_data['type_id'] ?? 'simple';
        }

        public function isVirtual()
        {
            return \in_array($this->getTypeId(), ['virtual', 'downloadable'], true);
        }

        public function getAttributeText($code)
        {
            return $this->_data[$code] ?? false;
        }

        public function getCustomAttribute($code)
        {
            return isset($this->_data[$code]) ? new \Magento\Framework\DataObject(['attribute_code' => $code, 'value' => $this->_data[$code]]) : null;
        }

        public function getResource()
        {
            return new \Zx\Mg\StandIn();
        }

        public function getStore()
        {
            return \Zx\Mg\Mg::$om->get(\Magento\Store\Model\StoreManagerInterface::class)->getStore();
        }

        public function getProductUrl($useSid = null)
        {
            return (string) ($this->_data['url'] ?? '');
        }

        public function isSaleable()
        {
            return true;
        }

        public function isAvailable()
        {
            return true;
        }

        public function getExtensionAttributes()
        {
            return new \Magento\Framework\DataObject();
        }

        public function getTypeInstance()
        {
            return new \Zx\Mg\StandIn();
        }
    }

    class ProductRepository implements \Magento\Catalog\Api\ProductRepositoryInterface
    {
        public function getById($productId, $editMode = false, $storeId = null, $forceReload = false)
        {
            foreach (\Zx\Mg\Mg::quote()->getAllItems() as $item) {
                if ((string) $item->getProductId() === (string) $productId) {
                    return $item->getProduct();
                }
            }
            throw \Magento\Framework\Exception\NoSuchEntityException::singleField('productId', $productId);
        }

        public function get($sku, $editMode = false, $storeId = null, $forceReload = false)
        {
            foreach (\Zx\Mg\Mg::quote()->getAllItems() as $item) {
                if ((string) $item->getSku() === (string) $sku) {
                    return new \Magento\Catalog\Model\Product($item->getProduct()->getData());
                }
            }
            if (\Zx\Mg\SalesRules::$running && trim((string) $sku) !== '') {
                // a product a sales rule adds (a gift): the shop knows it by its number; the bridge looks it up
                return new \Magento\Catalog\Model\Product(['sku' => trim((string) $sku), 'name' => trim((string) $sku), 'price' => 0.0,
                    'final_price' => 0.0, 'type_id' => 'simple', 'status' => 1, 'visibility' => 4, 'zx_by_number' => true]);
            }
            throw \Magento\Framework\Exception\NoSuchEntityException::singleField('sku', $sku);
        }
    }
}

namespace Magento\Catalog\Api\Data {
}

namespace Magento\Framework\Config {
    interface DataInterface
    {
        public function merge(array $config);

        public function get($path = null, $default = null);
    }

    interface ReaderInterface
    {
        public function read($scope = null);
    }

    interface ConverterInterface
    {
        public function convert($source);
    }

    interface SchemaLocatorInterface
    {
        public function getSchema();

        public function getPerFileSchema();
    }

    interface ValidationStateInterface
    {
        public function isValidationRequired();
    }

    interface FileResolverInterface
    {
        public function get($filename, $scope);
    }

    /**
     * Magento's configuration of a module's own XML file (etc/<name>.xml), read by its reader: the data a
     * module declares in a virtual type of Config\Data. Read once per request, as Magento reads it from cache.
     */
    class Data implements DataInterface
    {
        protected $_data = [];

        private bool $read = false;

        public function __construct(ReaderInterface $reader, $cache = null, $cacheId = null, $cacheTags = null, $serializer = null)
        {
            $this->reader = $reader;
        }

        private ReaderInterface $reader;

        public function merge(array $config)
        {
            $this->load();
            $this->_data = array_replace_recursive($this->_data, $config);
        }

        public function get($path = null, $default = null)
        {
            $this->load();
            if ($path === null || $path === '') {
                return $this->_data;
            }
            $data = $this->_data;
            foreach (explode('/', (string) $path) as $key) {
                if (!\is_array($data) || !\array_key_exists($key, $data)) {
                    return $default;
                }
                $data = $data[$key];
            }

            return $data;
        }

        public function reset()
        {
            $this->read = false;
            $this->_data = [];
        }

        private function load(): void
        {
            if (!$this->read) {
                $this->read = true;
                $this->_data = (array) $this->reader->read();
            }
        }
    }
}

namespace Magento\Framework\Config\Reader {
    /**
     * Magento's reader of a module XML file: etc/<fileName> (and etc/<scope>/<fileName>) of every module that
     * takes part, each converted by the module's converter, merged in module order. No schema validation.
     */
    class Filesystem implements \Magento\Framework\Config\ReaderInterface
    {
        protected $_fileName;

        protected $_converter;

        protected $_idAttributes = [];

        protected $_defaultScope;

        public function __construct($fileResolver = null, ?\Magento\Framework\Config\ConverterInterface $converter = null, $schemaLocator = null,
            $validationState = null, $fileName = '', $idAttributes = [], $domDocumentClass = null, $defaultScope = 'global')
        {
            $this->_converter = $converter;
            $this->_fileName = (string) $fileName;
            $this->_idAttributes = $idAttributes !== [] ? array_replace($this->_idAttributes, (array) $idAttributes) : $this->_idAttributes;
            $this->_defaultScope = (string) $defaultScope;
        }

        public function read($scope = null)
        {
            $scope = $scope ?: $this->_defaultScope;
            $out = [];
            if ($this->_fileName === '') {
                return $out;
            }
            foreach (\Zx\Mg\Mg::$modules as $m) {
                foreach ([$m['dir'] . '/etc/' . $this->_fileName, $m['dir'] . '/etc/' . $scope . '/' . $this->_fileName] as $file) {
                    if ($scope === 'global' && str_contains($file, '/etc/global/')) {
                        continue;
                    }
                    if (!is_file($file)) {
                        continue;
                    }
                    $dom = new \DOMDocument();
                    if (!@$dom->load($file, \LIBXML_NONET)) {
                        \Zx\Mg\Mg::note('config file not read', $file);
                        continue;
                    }
                    $data = $this->_converter !== null ? $this->_converter->convert($dom) : [];
                    $out = array_replace_recursive($out, (array) $data);
                }
            }

            return $out;
        }
    }
}

namespace Magento\Framework\Module {
    /** Magento's directories of a module, for the modules that take part (their own folder). */
    class Dir
    {
        public const MODULE_ETC_DIR = 'etc';
        public const MODULE_I18N_DIR = 'i18n';
        public const MODULE_VIEW_DIR = 'view';
        public const MODULE_CONTROLLER_DIR = 'Controller';
        public const MODULE_SETUP_DIR = 'Setup';

        public function getDir($moduleName, $type = '')
        {
            $dir = (string) (\Zx\Mg\Mg::$modules[(string) $moduleName]['dir'] ?? '');
            if ($dir === '') {
                throw new \InvalidArgumentException(sprintf('Module \'%s\' is not correctly registered.', $moduleName));
            }

            return $type === '' ? $dir : $dir . '/' . $type;
        }
    }
}

namespace Magento\Framework\Module\Dir {
    class Reader
    {
        public function getModuleDir($type, $moduleName)
        {
            return (new \Magento\Framework\Module\Dir())->getDir($moduleName, (string) $type);
        }
    }
}

namespace Magento\Framework\Stdlib {
    /** Magento's reading of a boolean from configuration text: true/1/yes and false/0/no. */
    class BooleanUtils
    {
        private array $true;

        private array $false;

        public function __construct(array $trueValues = [true, 1, 'true', '1'], array $falseValues = [false, 0, 'false', '0'])
        {
            $this->true = $trueValues;
            $this->false = $falseValues;
        }

        public function toBoolean($value)
        {
            if (\in_array($value, $this->true, true)) {
                return true;
            }
            if (\in_array($value, $this->false, true)) {
                return false;
            }
            throw new \InvalidArgumentException('Boolean value is expected, supported values: ' . var_export(array_merge($this->true, $this->false), true));
        }

        public function convert($value)
        {
            if (\in_array($value, ['true', '1', 1, true], true)) {
                return true;
            }
            if (\in_array($value, ['false', '0', 0, false], true)) {
                return false;
            }

            return $value;
        }
    }
}

namespace Magento\Framework\Webapi\Rest {
    /**
     * The body of Magento's REST checkout call while it runs (Zx\Mg\Address::assign): the customer's addresses,
     * e-mail and payment, as the storefront's checkout sends them to /V1/carts/mine/payment-information.
     */
    class Request extends \Magento\Framework\App\Request\Http
    {
        /** @var array<string, mixed> */
        public static array $body = [];

        public function getBodyParams()
        {
            return self::$body;
        }

        public function getRequestData()
        {
            return self::$body;
        }

        public function getHttpMethod()
        {
            return 'POST';
        }

        public function getContent()
        {
            return (string) json_encode(self::$body);
        }
    }
}
