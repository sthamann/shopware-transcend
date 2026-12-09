<?php declare(strict_types=1);

namespace Zx\Extensions\Migration;

use Doctrine\DBAL\Connection;
use Shopware\Core\Framework\Migration\MigrationStep;

/** A column and an index of the plugin on a table of Shopware, and its payment method. */
class Migration1700000001NoteColumn extends MigrationStep
{
    public function getCreationTimestamp(): int
    {
        return 1700000001;
    }

    public function update(Connection $connection): void
    {
        $connection->executeStatement('ALTER TABLE `product` ADD COLUMN `zx_note` VARCHAR(255) NULL DEFAULT NULL, ADD INDEX `idx.zx_note` (`zx_note`)');
        $connection->executeStatement(
            'INSERT IGNORE INTO payment_method (id, handler_identifier, technical_name, active, after_order_enabled, position, created_at) VALUES (UNHEX(?), ?, ?, 1, 0, 99, NOW(3))',
            ['aa0000000000000000000000000000a1', 'Zx\\Extensions\\Payment\\NotePaymentHandler', 'payment_zx_note']
        );
        $connection->executeStatement(
            'INSERT IGNORE INTO payment_method_translation (payment_method_id, language_id, name, created_at) VALUES (UNHEX(?), UNHEX(?), ?, NOW(3))',
            ['aa0000000000000000000000000000a1', '2fbb5fe2e29a4d70aa5854ce7ce3e20b', 'Pay by note']
        );
    }
}
