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
        if (!self::shopwares($subject)) {
            return true;
        }

        return $this->asked() && parent::isAllowed($privilege);
    }

    /**
     * The privileges are kept for ten minutes; an update of the app may have granted more since. A
     * privilege of Shopware that is missing asks the shop again, at most once a minute.
     */
    private function asked(): bool
    {
        $file = self::file();
        if (!is_file($file) || filemtime($file) > time() - 60) {
            return false;
        }
        @unlink($file);
        $this->setPermissions(self::whoami()['permissions']);

        return true;
    }

    private static function file(): string
    {
        return Host::var('apps/' . preg_replace('/[^A-Za-z0-9]/', '', Host::shop()->id) . '.json');
    }

    /** @return array{integrationId: ?string, admin: bool, permissions: list<string>} */
    private static function whoami(): array
    {
        $file = self::file();
        $me = is_file($file) && filemtime($file) > time() - 600 ? json_decode((string) file_get_contents($file), true) : null;
        if (!\is_array($me)) {
            try {
                $me = (array) Host::shop()->admin('GET', '/_action/zx-bus/whoami');
                @mkdir(\dirname($file), 0700, true);
                file_put_contents($file, json_encode($me));
            } catch (\Throwable) {
                $me = [];                                                 // a shop without the bus plugin
            }
        }

        return [
            'integrationId' => \is_string($me['integrationId'] ?? null) ? $me['integrationId'] : null,
            'admin' => (bool) ($me['admin'] ?? false),
            'permissions' => array_values(array_map('strval', (array) ($me['permissions'] ?? []))),
        ];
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
            $me = self::whoami();
            $source = new self(null, $me['integrationId']);
            $source->setIsAdmin($me['admin']);
            $source->setPermissions($me['permissions']);
            $known[$shop->id] = $source;
        }

        return $known[$shop->id];
    }
}
