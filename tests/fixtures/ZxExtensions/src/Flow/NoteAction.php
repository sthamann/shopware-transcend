<?php declare(strict_types=1);

namespace Zx\Extensions\Flow;

use Shopware\Core\Content\Flow\Dispatching\Action\FlowAction;
use Shopware\Core\Content\Flow\Dispatching\StorableFlow;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\Event\OrderAware;

final class NoteAction extends FlowAction
{
    public function __construct(private readonly EntityRepository $orders)
    {
    }

    public static function getName(): string
    {
        return 'action.zx.note';
    }

    public function requirements(): array
    {
        return [OrderAware::class];
    }

    public function handleFlow(StorableFlow $flow): void
    {
        $this->orders->update([['id' => $flow->getData(OrderAware::ORDER_ID), 'customFields' => ['zx_note' => (string) ($flow->getConfig()['note'] ?? '')]]], $flow->getContext());
    }
}
