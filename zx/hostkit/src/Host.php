<?php declare(strict_types=1);

namespace Zx\Host;

/**
 * The host itself: where things are, what was generated for this plugin, and which shop the current
 * request is for. One PHP process serves one request, so "current" is a static.
 */
final class Host
{
    public static string $root;

    /** @var array<string, mixed> host.json, written by `zx host` */
    public static array $config = [];

    private static ?ShopClient $shop = null;

    private static ?Linker $linker = null;

    /** @var list<callable(): void> work put off until the caller has its answer */
    public static array $later = [];

    public static function boot(string $root): void
    {
        self::$root = $root;
        self::$config = json_decode((string) file_get_contents($root . '/host.json'), true, 64, \JSON_THROW_ON_ERROR);
        foreach (['var', 'var/sessions', 'var/cache'] as $dir) {
            if (!is_dir($root . '/' . $dir)) {
                @mkdir($root . '/' . $dir, 0700, true);
            }
        }
        $plugin = $root . '/plugin';
        if (is_file($plugin . '/vendor/autoload.php')) {
            require $plugin . '/vendor/autoload.php';
        }
        $loader = new \Composer\Autoload\ClassLoader();
        foreach (self::$config['plugin']['psr4'] ?? [] as $prefix => $dir) {
            $loader->addPsr4($prefix, $plugin . '/' . trim((string) $dir, '/'));
        }
        $loader->register();
    }

    public static function var(string $path = ''): string
    {
        return (getenv('ZX_VAR') ?: self::$root . '/var') . ($path === '' ? '' : '/' . $path);
    }

    public static function dev(): bool
    {
        return getenv('ZX_DEV') === '1';
    }

    public static function secret(): string
    {
        $secret = getenv('APP_SECRET');
        if (!\is_string($secret) || $secret === '') {
            throw new \RuntimeException('APP_SECRET is not set.');
        }

        return $secret;
    }

    public static function url(): string
    {
        return rtrim(getenv('APP_URL') ?: (string) (self::$config['url'] ?? ''), '/');
    }

    public static function enter(ShopClient $shop): void
    {
        self::$shop = $shop;
    }

    /**
     * End of a request in a process that serves more than one (Worker): forget the shop, and let every
     * service that keeps what one request read (configuration, carts) start empty.
     */
    public static function leave(): void
    {
        self::$shop = null;
        self::$bus = null;
        self::$linker?->resetRequestState();
    }

    private static ?BusChannel $bus = null;

    /** Inside a call of the shop's bus (any hook, a route's too): the shop has the bus and serves the plugin's paths. */
    public static bool $byBus = false;

    /** The shop as a synchronous hook sees it, while one runs. */
    public static function busChannel(): ?BusChannel
    {
        return self::$bus;
    }

    public static function useBus(?BusChannel $bus): void
    {
        self::$bus = $bus;
    }

    /** The shop this request is for, if it is for one. */
    public static function shopId(): ?string
    {
        return self::$shop?->id;
    }

    public static function shop(): ShopClient
    {
        if (self::$shop === null) {
            throw new Unlinked('No shop is selected: this code ran outside a request of a registered shop.');
        }

        return self::$shop;
    }

    public static function linker(): Linker
    {
        return self::$linker ??= new Linker();
    }

    /**
     * Do this after the answer went out. A shop that calls with a webhook waits for the answer, and
     * some of what a webhook reports can only be read from the shop once its request is over.
     */
    public static function later(callable $work): void
    {
        self::$later[] = $work;
    }

    public static function log(string $message): void
    {
        // its own file: where PHP's error log goes is the server's choice, and often not where one looks
        @file_put_contents(self::var('host.log'), gmdate('c') . ' ' . $message . "\n", \FILE_APPEND | \LOCK_EX);
        if (\PHP_SAPI === 'cli') {
            fwrite(\STDERR, $message . "\n");
        }
    }
}
