<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Shopware\Core\Defaults;
use Shopware\Core\Framework\Api\Context\AdminApiSource;
use Shopware\Core\Framework\Context;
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
        [$status, $type, $raw] = $shop->pass($method, $target, $body, $passed);
        if ($status >= 400 && Host::dev()) {
            Host::log(sprintf('administration: %s /api%s answered %d: %s', $method, $path, $status, substr($raw, 0, 300)));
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
        $match = self::route($method, $path) ?? throw new Refused(404, "The plugin has no Admin API route for $method /api$path.");

        return self::run($match, $method, $path, $query, ['content-type' => 'application/json'], $body);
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
        $language = preg_match('/^[0-9a-f]{32}$/', $headers['sw-language-id'] ?? '') ? $headers['sw-language-id'] : Defaults::LANGUAGE_SYSTEM;
        $source = new AdminApiSource(null);
        $source->setIsAdmin(true);
        $context = new Context($source, [], Defaults::CURRENCY, array_values(array_unique([$language, Defaults::LANGUAGE_SYSTEM])));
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
