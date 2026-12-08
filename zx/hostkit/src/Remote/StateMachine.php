<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\System\StateMachine\Aggregation\StateMachineState\StateMachineStateCollection;
use Shopware\Core\System\StateMachine\Aggregation\StateMachineState\StateMachineStateEntity;
use Shopware\Core\System\StateMachine\Aggregation\StateMachineTransition\StateMachineTransitionEntity;
use Shopware\Core\System\StateMachine\StateMachineEntity;
use Shopware\Core\System\StateMachine\StateMachineRegistry;
use Shopware\Core\System\StateMachine\Transition;
use Zx\Host\Host;
use Zx\Host\Revive;
use Zx\Host\Unlinked;

/**
 * The states of orders, deliveries and payments. A transition is made by the shop, through the Admin API,
 * so that its flows, mails and stock run as they do for a transition made in the administration.
 * With this class present, Shopware's own handlers on top of it (OrderTransactionStateHandler) work as they are.
 */
class StateMachine extends StateMachineRegistry
{
    public function __construct()
    {
    }

    public function getStateMachine(string $name, Context $context): StateMachineEntity
    {
        $criteria = (new Criteria())->addFilter(new EqualsFilter('technicalName', $name))->addAssociation('transitions')->addAssociation('states');
        $found = Registry::instance()->getRepository('state_machine')->search($criteria, $context)->first();
        if (!$found instanceof StateMachineEntity) {
            throw new Unlinked("The shop has no state machine '$name'.");
        }

        return $found;
    }

    /** @return array<int, StateMachineTransitionEntity> */
    public function getAvailableTransitions(string $entityName, string $entityId, string $stateFieldName, Context $context): array
    {
        $out = [];
        foreach (self::state($entityName, $entityId, $stateFieldName, $context)['transitions'] ?? [] as $row) {
            $out[] = Revive::object(StateMachineTransitionEntity::class, $row);
        }

        return $out;
    }

    public function transition(Transition $transition, Context $context): StateMachineStateCollection
    {
        $from = self::state($transition->getEntityName(), $transition->getEntityId(), $transition->getStateFieldName(), $context)['currentState'] ?? null;
        $to = Host::shop()->admin('POST', sprintf('/_action/state-machine/%s/%s/state/%s?stateFieldName=%s', $transition->getEntityName(),
            $transition->getEntityId(), rawurlencode($transition->getTransitionName()), rawurlencode($transition->getStateFieldName())),
            array_filter(['internalComment' => $transition->getInternalComment()]), Repository::headers($context));
        $states = new StateMachineStateCollection();
        foreach (['fromPlace' => $from, 'toPlace' => $to] as $key => $row) {
            if (\is_array($row) && isset($row['id'])) {
                $states->set($key, Revive::object(StateMachineStateEntity::class, $row));
            }
        }

        return $states;
    }

    public function reset(): void
    {
    }

    /** @return array<string, mixed> */
    private static function state(string $entityName, string $entityId, string $stateFieldName, Context $context): array
    {
        return (array) Host::shop()->admin('GET', sprintf('/_action/state-machine/%s/%s/state?stateFieldName=%s', $entityName, $entityId, rawurlencode($stateFieldName)),
            null, Repository::headers($context));
    }
}
