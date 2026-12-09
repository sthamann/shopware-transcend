<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Defaults;
use Shopware\Core\Framework\Api\Context\AdminApiSource;
use Shopware\Core\Framework\Api\ApiDefinition\Generator\EntitySchemaGenerator;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\DefinitionInstanceRegistry;
use Shopware\Core\Framework\DataAbstractionLayer\EntityDefinition;
use Shopware\Core\Framework\DataAbstractionLayer\Field\AssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\ManyToManyAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Field\OneToManyAssociationField;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\RequestCriteriaBuilder;
use Shopware\Core\PlatformRequest;
use Symfony\Component\HttpFoundation\BinaryFileResponse;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpFoundation\StreamedResponse;
use Symfony\Component\HttpKernel\Exception\HttpExceptionInterface;
use Symfony\Component\Routing\Exception\ExceptionInterface as NoRoute;
use Symfony\Component\Routing\Matcher\UrlMatcher;
use Symfony\Component\Routing\RequestContext;
use Zx\Host\Host;
use Zx\Host\Refused;
use Zx\Host\Remote\Locator;
use Zx\Host\Remote\Registry;
use Zx\Host\Remote\SchemaLink;
use Zx\Host\ShopClient;
use Zx\Host\ShopError;
use Zx\Host\Shops;
use Zx\Host\Unlinked;

/**
 * The plugin's administration module, and its Admin API routes.
 *
 * A module of a plugin is not a program of its own: it is made of Shopware's components, mixins and
 * services. So it gets them. The shop shows an iframe; in it the host serves Shopware's own
 * administration, as the shop's version built it, with the plugin's bundle loaded into it and the
 * host as its API. Of the API the host answers a few calls itself (who is logged in, which bundles
 * there are), runs the plugin's own routes, and passes everything else to the shop as the app.
 */
final class Admin
{
    private const TTL = 28800;

    private const TYPES = [
        'js' => 'text/javascript', 'mjs' => 'text/javascript', 'css' => 'text/css', 'json' => 'application/json', 'map' => 'application/json',
        'svg' => 'image/svg+xml', 'png' => 'image/png', 'jpg' => 'image/jpeg', 'jpeg' => 'image/jpeg', 'gif' => 'image/gif', 'webp' => 'image/webp',
        'ico' => 'image/x-icon', 'woff' => 'font/woff', 'woff2' => 'font/woff2', 'ttf' => 'font/ttf', 'eot' => 'application/vnd.ms-fontobject',
        'html' => 'text/html; charset=utf-8', 'txt' => 'text/plain; charset=utf-8', 'wasm' => 'application/wasm',
    ];

    /**
     * What the administration asks about the user who is logged in, and about the shop's extensions
     * and updates. The calls are made as the app, which is no user and maintains no extensions, so the
     * shop would refuse them. They get the answer of a shop where there is nothing to say.
     */
    private const QUIET = [
        'GET /consents' => [],
        // the administration reports its own errors into the shop's log; an app may not write there
        'POST /log-entry' => null,
        'GET /_action/store/updates' => ['items' => [], 'total' => 0],
        'GET /_action/extension/installed' => [],
        'GET /_action/extension/refresh' => null,
        'POST /_action/extension/refresh' => null,
        'GET /_action/store/license-violations' => ['items' => [], 'total' => 0],
        'POST /_action/store/plugin/search' => ['items' => [], 'total' => 0],
        'GET /_action/store/checklogin' => ['userInfo' => null],
        'POST /_action/store/checklogin' => ['userInfo' => null],
        'GET /notification/message' => ['notifications' => [], 'timestamp' => null],
        'GET /_info/message-stats.json' => ['enabled' => false, 'stats' => null],
        'GET /_action/user/modules-in-app-purchases' => [],
    ];

    /** Headers of an Admin API call that mean something to the shop. */
    private const PASSED = ['accept', 'content-type', 'indexing-behavior', 'single-operation', 'fail-on-error'];

    /**
     * @param array<string, string> $headers
     *
     * @return array{0: int, 1: mixed, 2: ?string, 3: array<string, string>}
     */
    public static function serve(string $method, string $path, string $query, array $headers, string $body): array
    {
        if ($method === 'GET' && str_starts_with($path, '/bundles/')) {
            return self::asset(substr($path, 9));
        }
        if ($method === 'GET' && str_starts_with($path, '/admin/')) {
            return self::page(substr($path, 7), $query);
        }
        if (str_starts_with($path, '/api/')) {
            return self::api($method, substr($path, 4), $query, $headers, $body);
        }

        throw new Refused(404, 'Nothing is served at ' . $path . '.');
    }

    // -- the page in the iframe ------------------------------------------------------------

    /** @return array{0: int, 1: string, 2: null, 3: array<string, string>} */
    private static function page(string $module, string $query): array
    {
        $shop = Shops::iframe($query);
        parse_str($query, $given);
        if (abs(time() - (int) ($given['timestamp'] ?? 0)) > 3600) {
            throw new Refused(401, 'The signed address is older than an hour. Open the module again.');
        }
        $entry = self::entry(self::package() . '/Resources/public/administration/.vite/entrypoints.json', 'administration');
        if ($entry === null) {
            throw new Refused(501, "The host has no built administration. It comes with the Composer package shopware/administration.");
        }
        $token = bin2hex(random_bytes(24));
        $dir = Host::var('admin');
        is_dir($dir) || mkdir($dir, 0700, true);
        foreach (glob($dir . '/*.json') ?: [] as $old) {
            if (filemtime($old) < time() - self::TTL) {
                @unlink($old);
            }
        }
        file_put_contents($dir . '/' . $token . '.json', json_encode([
            'shop' => $shop->id, 'until' => time() + self::TTL,
            'locale' => (string) ($given['sw-user-language'] ?? 'en-GB'), 'language' => (string) ($given['sw-context-language'] ?? ''),
        ]));
        chmod($dir . '/' . $token . '.json', 0600);

        $shell = self::shell($shop);
        $modules = (array) (Host::$config['admin']['modules'] ?? []);
        $start = [
            'token' => $token, 'ttl' => self::TTL, 'module' => $module, 'route' => $modules[$module] ?? null,
            'shop' => preg_match('#^https?://[^/]+#', (string) ($given['shop-url'] ?? ''), $origin) ? $origin[0] : null,
            'features' => $shell['features'] ?: new \stdClass(), 'api' => $shell['api'], 'app' => $shell['app'],
        ];
        $tags = '';
        foreach ($entry['css'] as $css) {
            $tags .= '<link rel="stylesheet" href="' . htmlspecialchars($css) . '">';
        }
        foreach ($entry['js'] as $js) {
            $tags .= '<script type="module" crossorigin src="' . htmlspecialchars($js) . '"></script>';
        }
        $html = strtr((string) file_get_contents(__DIR__ . '/admin.html'), [
            '{{ title }}' => htmlspecialchars((string) Host::$config['app']),
            '{{ start }}' => json_encode($start, \JSON_HEX_TAG | \JSON_HEX_AMP | \JSON_UNESCAPED_SLASHES | \JSON_THROW_ON_ERROR),
            '{{ entry }}' => $tags,
        ]);

        return [200, $html, null, ['Content-Type' => 'text/html; charset=utf-8', 'Cache-Control' => 'no-store', 'Referrer-Policy' => 'no-referrer']];
    }

    /**
     * What the shop's own administration is started with: its feature flags, ids and settings. They
     * are in the page every visitor of /admin gets, so they are read there.
     *
     * @return array{features: array<string, bool>, api: array<string, mixed>, app: array<string, mixed>}
     */
    private static function shell(ShopClient $shop): array
    {
        $file = Host::var('cache/admin-shell-' . preg_replace('/[^A-Za-z0-9]/', '', $shop->id) . '.json');
        $cached = is_file($file) && filemtime($file) > time() - 600 ? json_decode((string) file_get_contents($file), true) : null;
        if (\is_array($cached)) {
            return $cached;
        }
        $curl = curl_init($shop->url() . '/admin');
        curl_setopt_array($curl, [\CURLOPT_RETURNTRANSFER => true, \CURLOPT_TIMEOUT => 20, \CURLOPT_CONNECTTIMEOUT => 5]);
        $page = (string) curl_exec($curl);
        curl_close($curl);
        $out = ['features' => [], 'api' => [], 'app' => []];
        if (preg_match('/window\._features_\s*=\s*(\{.*?\});/s', $page, $m)) {
            $out['features'] = array_map('boolval', (array) json_decode($m[1], true));
        }
        foreach (['api' => ['liveVersionId', 'systemLanguageId', 'apiVersion', 'refreshTokenTtl'],
            'app' => ['firstRunWizard', 'systemCurrencyId', 'systemCurrencyISOCode', 'adminEsEnable', 'storefrontEsEnable', 'productStreamIndexingEnabled', 'hideUpdateModule']] as $part => $names) {
            foreach ($names as $name) {
                if (preg_match('/\b' . $name . ":\s*(?:'([A-Za-z0-9_.-]*)'|(true|false)|(\d+))\s*,/", $page, $m)) {
                    $out[$part][$name] = ($m[3] ?? '') !== '' ? (int) $m[3] : (($m[2] ?? '') !== '' ? $m[2] === 'true' : $m[1]);
                }
            }
        }
        $out['api'] += ['liveVersionId' => Defaults::LIVE_VERSION, 'systemLanguageId' => Defaults::LANGUAGE_SYSTEM, 'apiVersion' => null, 'refreshTokenTtl' => 604800000];
        $out['app'] += ['systemCurrencyId' => Defaults::CURRENCY, 'systemCurrencyISOCode' => 'EUR'];
        $out['app']['firstRunWizard'] = false;
        $out['app']['hideUpdateModule'] = true;
        if ($out['features'] !== []) {
            is_dir(\dirname($file)) || mkdir(\dirname($file), 0700, true);
            file_put_contents($file, json_encode($out));
        }

        return $out;
    }

    // -- files -------------------------------------------------------------------------------

    private static function package(): string
    {
        foreach (['shopware/administration' => '', 'shopware/platform' => '/src/Administration'] as $name => $inside) {
            if (\Composer\InstalledVersions::isInstalled($name)) {
                return rtrim((string) realpath((string) \Composer\InstalledVersions::getInstallPath($name)), '/') . $inside;
            }
        }

        throw new Refused(501, 'The host has no Shopware administration. Require shopware/administration in composer.json.');
    }

    /** The folder Shopware serves a bundle's public files under: its name, lower case. */
    public static function folder(): string
    {
        $class = (string) (Host::$config['plugin']['class'] ?? '');
        $name = $class !== '' ? substr($class, (int) strrpos('\\' . $class, '\\')) : (string) Host::$config['app'];

        return strtolower((string) preg_replace('/[^A-Za-z0-9]/', '', $name));
    }

    private static function pluginPublic(): string
    {
        return Host::$root . '/plugin/' . trim((string) (Host::$config['plugin']['resources'] ?? 'src/Resources'), '/') . '/public';
    }

    /** @return array{js: list<string>, css: list<string>}|null */
    private static function entry(string $file, ?string $name = null): ?array
    {
        $data = json_decode((string) @file_get_contents($file), true);
        $points = (array) ($data['entryPoints'] ?? []);
        $point = $name !== null ? ($points[$name] ?? null) : (reset($points) ?: null);

        return \is_array($point) ? ['js' => array_values((array) ($point['js'] ?? [])), 'css' => array_values((array) ($point['css'] ?? []))] : null;
    }

    /** @return array{0: int, 1: string, 2: null, 3: array<string, string>} */
    private static function asset(string $rest): array
    {
        [$bundle, $file] = explode('/', $rest, 2) + [1 => ''];
        $base = $bundle === 'administration' ? self::package() . '/Resources/public' : ($bundle === self::folder() ? self::pluginPublic() : null);
        $full = $base === null || $file === '' ? false : realpath($base . '/' . $file);
        if ($full === false || !str_starts_with($full, (string) realpath((string) $base) . '/') || !is_file($full)) {
            throw new Refused(404, 'No such file.');
        }
        $type = self::TYPES[strtolower(pathinfo($full, \PATHINFO_EXTENSION))] ?? 'application/octet-stream';

        return [200, (string) file_get_contents($full), null, [
            'Content-Type' => $type,
            'Cache-Control' => str_contains($file, '/assets/') ? 'public, max-age=31536000, immutable' : 'public, max-age=3600',
        ]];
    }

    // -- the API of the administration in the iframe -----------------------------------------

    /**
     * @param array<string, string> $headers
     *
     * @return array{0: int, 1: mixed, 2: null, 3: array<string, string>}
     */
    private static function api(string $method, string $path, string $query, array $headers, string $body): array
    {
        if ($method === 'POST' && $path === '/oauth/token') {
            $token = (string) (json_decode($body, true)['refresh_token'] ?? '');
            self::session($token);

            return [200, ['token_type' => 'Bearer', 'expires_in' => 600, 'access_token' => $token, 'refresh_token' => $token], null, []];
        }
        $token = preg_match('/^Bearer\s+([0-9a-f]{48})$/', $headers['authorization'] ?? '', $m) ? $m[1] : '';
        $session = self::session($token);
        $shop = Shops::get((string) $session['shop']);
        if ($shop === null) {
            throw new Refused(401, 'The shop of this session is not registered any more.');
        }
        Host::enter($shop);
        $passed = [];
        foreach ($headers as $name => $value) {
            if (\in_array($name, self::PASSED, true) || str_starts_with($name, 'sw-')) {
                $passed[$name] = $value;
            }
        }
        $target = $path . ($query !== '' ? '?' . $query : '');

        if ($method === 'GET' && $path === '/_info/me') {
            return [200, ['data' => self::user($shop, $session, $token)], null, []];
        }
        if ($path === '/_info/config-me') {
            return $method === 'GET' ? [200, ['data' => []], null, []] : [204, null, null, []];
        }
        if ($method === 'GET' && $path === '/_info/config') {
            return [200, self::config($shop, $headers), null, []];
        }
        if ($method === 'GET' && $path === '/_admin/snippets') {
            parse_str($query, $q);
            $all = (array) $shop->admin('GET', $target);
            foreach (self::snippets() as $locale => $own) {
                if (isset($all[$locale]) || $locale === ($q['locale'] ?? null)) {
                    $all[$locale] = array_replace_recursive((array) ($all[$locale] ?? []), $own);
                }
            }

            return [200, $all, null, []];
        }
        if (\array_key_exists("$method $path", self::QUIET)) {
            return self::QUIET["$method $path"] === null ? [204, null, null, []] : [200, self::QUIET["$method $path"], null, []];
        }
        $own = self::route($method, $path);
        if ($own !== null) {
            return self::run($own, $method, $path, $query, $headers, $body);
        }
        $entity = self::entities($shop, $method, $path, $target, $headers, $body, $passed);
        if ($entity !== null) {
            return $entity;
        }
        [$status, $type, $raw] = $shop->pass($method, $target, $body, $passed);
        if ($status >= 400 && Host::dev()) {
            Host::log(sprintf('administration: %s /api%s %s answered %d: %s', $method, $path, substr($body, 0, 400), $status, substr($raw, 0, 300)));
        }

        return [$status, $raw, null, ['Content-Type' => $type !== '' ? $type : 'application/json']];
    }

    /** @return array<string, mixed> */
    private static function session(string $token): array
    {
        $file = Host::var('admin/' . $token . '.json');
        $session = preg_match('/^[0-9a-f]{48}$/', $token) && is_file($file) ? json_decode((string) file_get_contents($file), true) : null;
        if (!\is_array($session) || ($session['until'] ?? 0) < time()) {
            throw new Refused(401, 'No session. Open the module from the administration of the shop.');
        }

        return $session;
    }

    /**
     * Who is logged in. Nobody is: the calls are made as the app. The administration wants a user to
     * start, so it gets one that stands for the app and may see everything; what the app may not do,
     * the shop refuses.
     *
     * @param array<string, mixed> $session
     *
     * @return array<string, mixed>
     */
    private static function user(ShopClient $shop, array $session, string $token): array
    {
        if (empty($session['localeId'])) {
            try {
                $found = $shop->admin('POST', '/search/locale', [
                    'limit' => 1, 'filter' => [['type' => 'equals', 'field' => 'code', 'value' => $session['locale']]], 'includes' => ['locale' => ['id']],
                ]);
                $session['localeId'] = $found['data'][0]['id'] ?? null;
                file_put_contents(Host::var('admin/' . $token . '.json'), json_encode($session));
            } catch (ShopError) {
                $session['localeId'] = null;
            }
        }
        $id = md5('zx-host-user|' . $shop->id);

        return [
            'id' => $id, 'localeId' => $session['localeId'], 'username' => 'app', 'firstName' => (string) Host::$config['app'], 'lastName' => '',
            'title' => null, 'email' => 'app@host.invalid', 'active' => true, 'admin' => true, 'timeZone' => 'UTC', 'avatarId' => null,
            'aclRoles' => [], 'customFields' => null, 'createdAt' => gmdate('Y-m-d\TH:i:s.000+00:00'), 'updatedAt' => null, 'apiAlias' => 'user',
        ];
    }

    /**
     * The shop's configuration for an administration, with the bundles replaced: Shopware's own and
     * the plugin's, both from this host. The shop's apps are left out, and the workers are off: the
     * shop's own administration runs them.
     *
     * @param array<string, string> $headers
     *
     * @return array<string, mixed>
     */
    private static function config(ShopClient $shop, array $headers): array
    {
        $config = (array) $shop->admin('GET', '/_info/config');
        $origin = (($headers['x-forwarded-proto'] ?? '') === 'https' || ($_SERVER['HTTPS'] ?? '') === 'on' ? 'https' : 'http') . '://' . ($headers['host'] ?? 'localhost');
        $bundles = [];
        foreach ((array) ($config['bundles'] ?? []) as $name => $bundle) {
            if ($name === 'Administration') {
                $bundles[$name] = ['css' => [], 'js' => [], 'baseUrl' => null, 'type' => 'plugin'];
            }
        }
        $entry = self::entry(self::pluginPublic() . '/administration/.vite/entrypoints.json');
        if ($entry !== null) {
            $absolute = static fn (string $path): string => preg_match('#^https?://#', $path) ? $path : $origin . $path;
            $bundles[(string) Host::$config['app']] = [
                'css' => array_map($absolute, $entry['css']), 'js' => array_map($absolute, $entry['js']), 'baseUrl' => null, 'type' => 'plugin',
            ];
        }
        $config['bundles'] = $bundles;
        $config['adminWorker'] = ['enableAdminWorker' => false, 'enableQueueStatsWorker' => false, 'enableNotificationWorker' => false, 'transports' => []];

        return $config;
    }

    /**
     * The texts of the plugin's administration, as Shopware collects them: every snippet/<locale>.json
     * under the plugin's administration sources.
     *
     * @return array<string, array<string, mixed>>
     */
    private static function snippets(): array
    {
        $root = Host::$root . '/plugin/' . trim((string) (Host::$config['plugin']['resources'] ?? 'src/Resources'), '/') . '/app/administration';
        $out = [];
        if (!is_dir($root)) {
            return $out;
        }
        foreach (new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($root, \FilesystemIterator::SKIP_DOTS)) as $file) {
            if ($file->getExtension() === 'json' && basename($file->getPath()) === 'snippet' && preg_match('/^[a-z]{2,3}(-[A-Za-z]{2,4})?$/', $file->getBasename('.json'))) {
                $data = json_decode((string) file_get_contents($file->getPathname()), true);
                if (\is_array($data)) {
                    $out[$file->getBasename('.json')] = array_replace_recursive($out[$file->getBasename('.json')] ?? [], $data);
                }
            }
        }

        return $out;
    }

    // -- the plugin's own entities ------------------------------------------------------------------

    /**
     * The plugin's entities, for the administration. The shop keeps them as custom entities under
     * other names, so a module that asks for `frosh_share_basket` would be told there is no such
     * entity. Here the host is the Admin API for them: the schema comes from the plugin's own
     * definitions, a search runs through the same repository the plugin's PHP uses (which knows the
     * names on both sides), and the answer is written the way the administration reads it.
     *
     * @param array<string, string> $headers
     * @param array<string, string> $passed
     *
     * @return array{0: int, 1: mixed, 2: null, 3: array<string, string>}|null null: not about an entity of the plugin
     */
    private static function entities(ShopClient $shop, string $method, string $path, string $target, array $headers, string $body, array $passed): ?array
    {
        Host::linker();
        $own = [];
        foreach (array_keys((array) (Host::$config['entities'] ?? [])) as $name) {
            if (Registry::instance()->has((string) $name)) {
                $own[str_replace('_', '-', (string) $name)] = Registry::instance()->getByEntityName((string) $name);
            }
        }
        if ($own === []) {
            return null;
        }
        $context = self::context($headers);
        try {
            if ($method === 'GET' && $path === '/_info/entity-schema.json') {
                return [200, self::make(EntitySchemaGenerator::class)->getSchema(array_values($own)) + (array) $shop->admin('GET', $target), null, []];
            }
            if ($method === 'POST' && preg_match('#^/(search|search-ids)/([a-z0-9-]+)$#', $path, $m) && isset($own[$m[2]])) {
                return self::search($own[$m[2]], $m[1] === 'search-ids', (array) json_decode($body, true), $headers, $context);
            }
            if ($method === 'POST' && $path === '/_action/sync') {
                $mine = $rest = [];
                foreach ((array) json_decode($body, true) as $key => $operation) {
                    $name = str_replace('_', '-', (string) ($operation['entity'] ?? ''));
                    isset($own[$name]) ? $mine[$key] = [$own[$name], $operation] : $rest[$key] = $operation;
                }
                if ($mine === []) {
                    return null;
                }
                foreach ($mine as [$definition, $operation]) {
                    $repository = Registry::instance()->getRepository($definition->getEntityName());
                    // the scope Shopware's API writes in: the plugin's listeners may tell it from their own writes
                    $context->scope(Context::CRUD_API_SCOPE, static fn (Context $scoped) => ($operation['action'] ?? '') === 'delete'
                        ? $repository->delete(array_values((array) ($operation['payload'] ?? [])), $scoped)
                        : $repository->upsert(array_values((array) ($operation['payload'] ?? [])), $scoped));
                }
                if ($rest !== []) {
                    [$status, $type, $raw] = $shop->pass('POST', $target, (string) json_encode($rest), $passed);
                    if ($status >= 400) {
                        return [$status, $raw, null, ['Content-Type' => $type !== '' ? $type : 'application/json']];
                    }
                }

                return [200, ['data' => [], 'notFound' => [], 'deleted' => []], null, []];
            }
            if (preg_match('#^/([a-z0-9-]+)(?:/([0-9a-f]{32}))?$#', $path, $m) && isset($own[$m[1]])) {
                $definition = $own[$m[1]];
                $repository = Registry::instance()->getRepository($definition->getEntityName());
                $id = $m[2] ?? null;
                if ($method === 'GET') {
                    return self::search($definition, false, $id !== null ? ['ids' => [$id]] : [], $headers, $context, $id !== null);
                }
                if ($method === 'DELETE' && $id !== null) {
                    $context->scope(Context::CRUD_API_SCOPE, static fn (Context $scoped) => $repository->delete([['id' => $id]], $scoped));

                    return [204, null, null, []];
                }
                if ($method === 'POST' || ($method === 'PATCH' && $id !== null)) {
                    $row = (array) json_decode($body, true) + ($id !== null ? ['id' => $id] : []);
                    $context->scope(Context::CRUD_API_SCOPE, static fn (Context $scoped) => $repository->upsert([$row], $scoped));

                    return [204, null, null, []];
                }
            }
        } catch (ShopError $e) {
            return [$e->status >= 400 ? $e->status : 502, ['errors' => [['status' => (string) $e->status, 'code' => 'ZX_HOST__SHOP', 'title' => 'The shop refused', 'detail' => $e->getMessage()]]], null, []];
        } catch (Unlinked $e) {
            return [501, ['errors' => [['status' => '501', 'code' => 'ZX_HOST__UNLINKED', 'title' => 'Not Implemented', 'detail' => $e->getMessage()]]], null, []];
        } catch (HttpExceptionInterface $e) {
            // a listener of the plugin refused the write
            $status = $e->getStatusCode();

            return [$status, ['errors' => [['status' => (string) $status, 'code' => $e instanceof \Shopware\Core\Framework\ShopwareHttpException ? $e->getErrorCode() : 'ZX_HOST__' . strtoupper((new \ReflectionClass($e))->getShortName()),
                'title' => Response::$statusTexts[$status] ?? 'Error', 'detail' => $e->getMessage()]]], null, []];
        }

        return null;
    }

    /**
     * @param array<string, mixed> $payload
     * @param array<string, string> $headers
     *
     * @return array{0: int, 1: mixed, 2: null, 3: array<string, string>}
     */
    private static function search(EntityDefinition $definition, bool $idsOnly, array $payload, array $headers, Context $context, bool $single = false): array
    {
        $criteria = self::make(RequestCriteriaBuilder::class)->fromArray($payload, new Criteria(), $definition, $context);
        $repository = Registry::instance()->getRepository($definition->getEntityName());
        if ($idsOnly) {
            $found = $repository->searchIds($criteria, $context);

            return [200, ['total' => $found->getTotal(), 'data' => array_values($found->getIds())], null, []];
        }
        $result = $repository->search($criteria, $context);
        $data = $single ? $result->first() : $result->getEntities();
        if ($single && $data === null) {
            throw new Refused(404, 'No such ' . $definition->getEntityName() . '.');
        }
        $aggregations = json_decode((string) json_encode($result->getAggregations()), true) ?: [];
        if (!str_contains($headers['accept'] ?? '', 'vnd.api+json')) {
            return [200, $single ? ['data' => $data] : ['total' => $result->getTotal(), 'data' => array_values($data->getElements()), 'aggregations' => $aggregations], null, []];
        }
        $base = (($headers['x-forwarded-proto'] ?? '') === 'https' ? 'https' : 'http') . '://' . ($headers['host'] ?? 'localhost') . '/api';
        $rows = json_decode((string) json_encode($single ? [$data] : array_values($data->getElements()), \JSON_PARTIAL_OUTPUT_ON_ERROR | \JSON_PRESERVE_ZERO_FRACTION), true) ?: [];
        $included = $resources = [];
        foreach ($rows as $row) {
            $resources[] = self::resource($definition, $row, $base, $included);
        }
        $document = [
            'data' => $single ? $resources[0] : $resources, 'included' => array_values($included),
            'links' => ['self' => $base . '/' . str_replace('_', '-', $definition->getEntityName())],
            'meta' => ['total' => $result->getTotal()], 'aggregations' => $aggregations,
        ];

        return [200, json_encode($document, \JSON_UNESCAPED_SLASHES | \JSON_PRESERVE_ZERO_FRACTION), null, ['Content-Type' => 'application/vnd.api+json']];
    }

    /**
     * One entity as the administration reads it (JSON:API): fields as attributes, associations as
     * relationships, what was loaded with it in `included`. Shopware has an encoder for this; it reads
     * every association from the entity object, and a plugin's entity class that declares one without
     * a default cannot be asked for it when it was not loaded.
     *
     * @param array<string, mixed> $row
     * @param array<string, array<string, mixed>> $included
     *
     * @return array<string, mixed>
     */
    private static function resource(EntityDefinition $definition, array $row, string $base, array &$included): array
    {
        $self = $base . '/' . str_replace('_', '-', $definition->getEntityName()) . '/' . ($row['id'] ?? '');
        $attributes = ['translated' => $row['translated'] ?? []];
        $relationships = [];
        foreach ($definition->getFields() as $field) {
            $name = $field->getPropertyName();
            if (!$field instanceof AssociationField) {
                if ($name !== 'id' && \array_key_exists($name, $row)) {
                    $attributes[$name] = $row[$name];
                }
                continue;
            }
            $target = SchemaLink::target($field);
            $many = $field instanceof OneToManyAssociationField || $field instanceof ManyToManyAssociationField;
            $value = $row[$name] ?? null;
            $linked = $many ? [] : null;
            foreach (\is_array($value) ? ($many ? $value : [$value]) : [] as $child) {
                if (!\is_array($child) || !isset($child['id'])) {
                    continue;
                }
                $pointer = ['type' => $target->getEntityName(), 'id' => $child['id']];
                $many ? $linked[] = $pointer : $linked = $pointer;
                $included[$pointer['type'] . '-' . $pointer['id']] ??= self::resource($target, $child, $base, $included);
            }
            $relationships[$name] = ['data' => $linked, 'links' => ['related' => $self . '/' . strtolower((string) preg_replace('/(?<!^)[A-Z]/', '-$0', $name))]];
        }

        return ['id' => $row['id'] ?? null, 'type' => $definition->getEntityName(), 'attributes' => $attributes,
            'links' => ['self' => $self], 'relationships' => $relationships, 'meta' => null];
    }

    /** A service of Shopware that needs nothing but its like and the registry of definitions. */
    private static function make(string $class): object
    {
        $arguments = [];
        foreach ((new \ReflectionClass($class))->getConstructor()?->getParameters() ?? [] as $parameter) {
            $type = $parameter->getType();
            $name = $type instanceof \ReflectionNamedType && !$type->isBuiltin() ? $type->getName() : null;
            $arguments[] = match (true) {
                $name === DefinitionInstanceRegistry::class => Registry::instance(),
                $name !== null && class_exists($name) => self::make($name),
                $parameter->isDefaultValueAvailable() => $parameter->getDefaultValue(),
                default => null,
            };
        }

        return new $class(...$arguments);
    }

    /** @param array<string, string> $headers */
    private static function context(array $headers): Context
    {
        $language = preg_match('/^[0-9a-f]{32}$/', $headers['sw-language-id'] ?? '') ? $headers['sw-language-id'] : Defaults::LANGUAGE_SYSTEM;
        // the app, with the privileges of its role in the shop (and the plugin's own privileges)
        $source = \Zx\Host\AppSource::current();

        return new Context($source, [], Defaults::CURRENCY, array_values(array_unique([$language, Defaults::LANGUAGE_SYSTEM])));
    }

    // -- the plugin's own Admin API routes -------------------------------------------------------

    /**
     * One call of an Admin API route of the plugin, without the administration around it.
     *
     * @return array{0: int, 1: mixed, 2: null, 3: array<string, string>}
     */
    public static function call(string $method, string $path, string $body): array
    {
        $path = '/' . ltrim((string) preg_replace('#^/api(?=/)#', '', $path), '/');
        [$path, $query] = explode('?', $path, 2) + [1 => ''];
        $headers = ['content-type' => 'application/json', 'accept' => getenv('ZX_ACCEPT') ?: 'application/json'];
        $match = self::route($method, $path);
        if ($match !== null) {
            return self::run($match, $method, $path, $query, $headers, $body);
        }

        return self::entities(Host::shop(), $method, $path, $path . ($query !== '' ? '?' . $query : ''), $headers, $body, $headers)
            ?? throw new Refused(404, "The plugin has no Admin API route and no entity for $method /api$path.");
    }

    /** @return array<string, mixed>|null the matched route of the plugin, if it has one of scope api here */
    private static function route(string $method, string $path): ?array
    {
        $routes = Host::linker()->get('router')->plugin();
        try {
            $match = (new UrlMatcher($routes, new RequestContext('', $method)))->match('/api' . $path);
        } catch (NoRoute) {
            return null;
        }

        return \in_array('api', (array) ($match['_routeScope'] ?? []), true) ? $match : null;
    }

    /**
     * @param array<string, mixed> $match
     * @param array<string, string> $headers
     *
     * @return array{0: int, 1: mixed, 2: null, 3: array<string, string>}
     */
    private static function run(array $match, string $method, string $path, string $query, array $headers, string $body): array
    {
        $linker = Host::linker();
        $request = Request::create('/api' . $path . ($query !== '' ? '?' . $query : ''), $method, [], [], [], [], $body);
        foreach ($headers as $name => $value) {
            $request->headers->set($name, $value);
        }
        $json = str_contains($headers['content-type'] ?? 'json', 'json') ? json_decode($body, true) : null;
        if (\is_array($json)) {
            $request->request->replace($json);
        } elseif ($body !== '') {
            parse_str($body, $form);
            $request->request->replace($form);
        }
        $context = self::context($headers);
        $request->attributes->replace($match + [PlatformRequest::ATTRIBUTE_CONTEXT_OBJECT => $context]);
        $linker->get('request_stack')->push($request);
        try {
            [, $action] = explode('::', (string) $match['_controller']);
            $controller = $linker->get((string) $match['_service']);
            if (method_exists($controller, 'setContainer')) {
                $controller->setContainer(new Locator());
            }
            $response = $controller->$action(...Call::arguments(new \ReflectionMethod($controller, $action), $request, null, $context));
        } catch (\Throwable $e) {
            Host::log(sprintf('%s failed: %s: %s at %s:%d', $match['_route'] ?? $path, $e::class, $e->getMessage(), $e->getFile(), $e->getLine()));
            $status = $e instanceof HttpExceptionInterface ? $e->getStatusCode() : ($e instanceof Unlinked ? 501 : ($e instanceof ShopError ? 502 : 500));
            $detail = Host::dev() || $e instanceof Unlinked || $e instanceof HttpExceptionInterface ? $e->getMessage() : 'The request could not be completed.';

            return [$status, ['errors' => [['status' => (string) $status, 'code' => 'ZX_HOST__' . strtoupper((new \ReflectionClass($e))->getShortName()),
                'title' => Response::$statusTexts[$status] ?? 'Error', 'detail' => $detail]]], null, []];
        }
        if (!$response instanceof Response) {
            throw new Unlinked('The controller returned ' . get_debug_type($response) . ' instead of a response.');
        }
        $extra = ['Content-Type' => (string) ($response->headers->get('Content-Type') ?: 'application/json')];
        foreach (['Content-Disposition', 'Cache-Control'] as $name) {
            if ($response->headers->has($name)) {
                $extra[$name] = (string) $response->headers->get($name);
            }
        }
        if ($response instanceof BinaryFileResponse) {
            $content = (string) file_get_contents($response->getFile()->getPathname());
        } elseif ($response instanceof StreamedResponse) {
            ob_start();
            $response->sendContent();
            $content = (string) ob_get_clean();
        } else {
            $content = (string) $response->getContent();
        }

        return [$response->getStatusCode(), $content, null, $extra];
    }
}
