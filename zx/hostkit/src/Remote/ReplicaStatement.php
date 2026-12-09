<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Doctrine\DBAL\Driver\Statement as DriverStatement;
use Doctrine\DBAL\Result;
use Doctrine\DBAL\Statement;

/**
 * A prepared statement of the plugin that writes to the table of one of its entities. It runs on the
 * host's copy; what it changed there is carried to the shop, as with a statement run at once.
 */
final class ReplicaStatement extends Statement
{
    public function __construct(private readonly Replica $replica, DriverStatement $statement, string $sql, private readonly string $table)
    {
        parent::__construct($replica, $statement, $sql);
    }

    public function executeQuery(): Result
    {
        return $this->replica->carry($this->table, fn (): Result => parent::executeQuery());
    }

    public function executeStatement(): int|string
    {
        return $this->replica->carry($this->table, fn (): int|string => parent::executeStatement());
    }
}
