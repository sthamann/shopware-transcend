<?php declare(strict_types=1);

namespace Swag\ExamplePlugin;

use Doctrine\DBAL\Connection;
use Shopware\Core\Framework\Plugin;
use Shopware\Core\Framework\Plugin\Context\InstallContext;
use Shopware\Core\Framework\Plugin\Context\UninstallContext;

class SwagExamplePlugin extends Plugin
{
    public const CONFIG_PREFIX = 'SwagExamplePlugin.config.';

    public function install(InstallContext $installContext): void
    {
        parent::install($installContext);
    }

    public function uninstall(UninstallContext $uninstallContext): void
    {
        parent::uninstall($uninstallContext);

        if ($uninstallContext->keepUserData()) {
            return;
        }

        $connection = $this->container->get(Connection::class);
        $connection->executeStatement('DROP TABLE IF EXISTS `swag_bundle_product`');
        $connection->executeStatement('DROP TABLE IF EXISTS `swag_bundle`');
    }
}
