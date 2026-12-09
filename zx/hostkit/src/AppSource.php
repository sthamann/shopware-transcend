<?php declare(strict_types=1);

namespace Zx\Host;

use Shopware\Core\Framework\Api\Context\AdminApiSource;
use Zx\Host\Remote\Registry;

/**
 * The source of the host's contexts: the app, as the shop knows it (its integration, the privileges
 * of its role, from GET /api/_action/zx-bus/whoami). A privilege of Shopware is allowed where the app's
 * role has it; a privilege of the plugin's own (one no entity or feature of Shopware has, such as
 * commerce_operations:read) is the plugin's to give, and the plugin runs here for the merchant who
 * installed it: allowed.
 */
final class AppSource extends AdminApiSource
{
    public function isAllowed(string $privilege): bool
    {
        if (parent::isAllowed($privilege)) {
            return true;
        }
        $subject = explode(':', $privilege, 2)[0];

        return !self::shopwares($subject);
    }

    /** Is this the subject of one of Shopware's privileges: an entity of Shopware, or one of its additional rights? */
    private static function shopwares(string $subject): bool
    {
        if (Registry::instance()->has($subject)) {
            return str_starts_with(Registry::instance()->getByEntityName($subject)::class, 'Shopware\\');
        }

        return str_starts_with($subject, 'api_') || str_starts_with($subject, 'system') || \in_array($subject, ['app', 'user', 'integration', 'acl_role'], true);
    }

    /** The app's own source for the current shop, asked once per shop and kept. */
    public static function current(): self
    {
        static $known = [];
        $shop = Host::shop();
        if (!isset($known[$shop->id])) {
            $file = Host::var('apps/' . preg_replace('/[^A-Za-z0-9]/', '', $shop->id) . '.json');
            $me = is_file($file) && filemtime($file) > time() - 600 ? json_decode((string) file_get_contents($file), true) : null;
            if (!\is_array($me)) {
                try {
                    $me = (array) $shop->admin('GET', '/_action/zx-bus/whoami');
                    @mkdir(\dirname($file), 0700, true);
                    file_put_contents($file, json_encode($me));
                } catch (\Throwable) {
                    $me = ['integrationId' => null, 'admin' => false, 'permissions' => []]; // a shop without the bus plugin
                }
            }
            $source = new self(null, \is_string($me['integrationId'] ?? null) ? $me['integrationId'] : null);
            $source->setIsAdmin((bool) ($me['admin'] ?? false));
            $source->setPermissions(array_values(array_map('strval', (array) ($me['permissions'] ?? []))));
            $known[$shop->id] = $source;
        }

        return $known[$shop->id];
    }
}
