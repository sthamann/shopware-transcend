<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\ScheduledTask;

use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\MessageQueue\ScheduledTask\ScheduledTaskHandler;
use Swag\ExamplePlugin\Service\ErpClient;
use Symfony\Component\Messenger\Attribute\AsMessageHandler;

#[AsMessageHandler(handles: SyncTask::class)]
class SyncTaskHandler extends ScheduledTaskHandler
{
    public function __construct(EntityRepository $scheduledTaskRepository, private readonly ErpClient $erpClient)
    {
        parent::__construct($scheduledTaskRepository);
    }

    public function run(): void
    {
        $this->erpClient->push(new \stdClass(), []);
    }
}
