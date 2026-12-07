<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\ScheduledTask;

use Shopware\Core\Framework\MessageQueue\ScheduledTask\ScheduledTask;

class SyncTask extends ScheduledTask
{
    public static function getTaskName(): string
    {
        return 'swag_example.sync';
    }

    public static function getDefaultInterval(): int
    {
        return 3600;
    }
}
