<?php declare(strict_types=1);

namespace Zx\Extensions\Migration;

use Doctrine\DBAL\Connection;
use Shopware\Core\Framework\Migration\MigrationStep;

class Migration1700000000NoteDocument extends MigrationStep
{
    public function getCreationTimestamp(): int
    {
        return 1700000000;
    }

    public function update(Connection $connection): void
    {
        $connection->executeStatement('CREATE TABLE IF NOT EXISTS zx_note (id BINARY(16) NOT NULL PRIMARY KEY, text LONGTEXT NULL)');
        $connection->executeStatement('INSERT IGNORE INTO document_type (id, technical_name, created_at) VALUES (UNHEX(?), ?, NOW(3))', ['aa000000000000000000000000000099', 'zx_note']);
        $connection->executeStatement('INSERT IGNORE INTO document_type_translation (document_type_id, language_id, name, created_at) VALUES (UNHEX(?), UNHEX(?), ?, NOW(3))', ['aa000000000000000000000000000099', '2fbb5fe2e29a4d70aa5854ce7ce3e20b', 'Note']);
    }
}
