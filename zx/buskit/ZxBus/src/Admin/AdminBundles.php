<?php declare(strict_types=1);

namespace Zx\Bus\Admin;

use Shopware\Core\Framework\Api\Event\AdminInfoConfigEvent;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Zx\Bus\Registry;

/**
 * The administration of an app's plugin in the shop's own administration, as the plugin's was: its
 * built bundle (Resources/public/administration, as Shopware builds a plugin's) is loaded with the
 * administration's own, so what it adds is there natively: its module and menu entry, overrides of the
 * shop's components (an order's tab, a product's card), conditions in the rule builder, flow actions'
 * modals. The shop serves the files where it serves every app's public files (/bundles/<app>/).
 *
 * Only for an app that carries hooks for this bus (Resources/zx-bus.json) and is active. The app's
 * own entry (its iframe module, its permissions) stays as it is.
 */
final class AdminBundles implements EventSubscriberInterface
{
    public function __construct(private readonly string $projectDir, private readonly \Doctrine\DBAL\Connection $db, private readonly ?\Symfony\Component\Asset\Packages $packages = null)
    {
    }

    public static function getSubscribedEvents(): array
    {
        return [AdminInfoConfigEvent::class => ['enrich', -100]]; // after the administration lists its bundles
    }

    public function enrich(AdminInfoConfigEvent $event): void
    {
        $bundles = (array) ($event->getConfig()['bundles'] ?? []);
        $zx = array_map(static fn (string $file): string => basename(\dirname($file, 2)), Registry::appFiles($this->projectDir));
        try {
            $active = $zx === [] ? [] : array_map('strval', $this->db->fetchFirstColumn('SELECT name FROM app WHERE active = 1'));
        } catch (\Throwable) {
            $active = [];
        }
        foreach (array_intersect($zx, $active) as $name) {
            $entry = self::entry($name, $this->projectDir);
            if ($entry !== null && $this->packages !== null) {
                $url = fn (string $path): string => $this->packages->getUrl(ltrim($path, '/'));
                $entry = ['css' => array_map($url, $entry['css']), 'js' => array_map($url, $entry['js'])];
            }
            if ($entry !== null && !isset($bundles[$name . 'Plugin'])) {
                $bundles[$name . 'Plugin'] = $entry + ['baseUrl' => null, 'type' => 'plugin'];
            }
        }
        $event->addConfig('bundles', $bundles);
    }

    /** @return array{css: list<string>, js: list<string>}|null */
    public static function entry(string $app, string $projectDir): ?array
    {
        $public = '/bundles/' . strtolower($app) . '/administration';
        $file = rtrim($projectDir, '/') . '/public' . $public . '/.vite/entrypoints.json';
        if (!is_file($file)) {
            $file = rtrim($projectDir, '/') . '/custom/apps/' . $app . '/Resources/public/administration/.vite/entrypoints.json';
        }
        $data = is_file($file) ? json_decode((string) file_get_contents($file), true) : null;
        if (!\is_array($data) || !\is_array($data['entryPoints'] ?? null)) {
            return null;
        }
        $css = [];
        $js = [];
        foreach ($data['entryPoints'] as $entry) {
            if (!\is_array($entry)) {
                continue;
            }
            foreach (['css' => &$css, 'js' => &$js] as $kind => &$list) {
                foreach ((array) ($entry[$kind] ?? []) as $path) {
                    if (\is_string($path) && $path !== '') {
                        // the build names its files under its own base: they are where the shop put the app's
                        $list[] = $public . '/' . ltrim((string) preg_replace('#^.*?/administration/#', '', $path), '/');
                    }
                }
            }
            unset($list);
        }

        return $css === [] && $js === [] ? null : ['css' => array_values(array_unique($css)), 'js' => array_values(array_unique($js))];
    }
}
