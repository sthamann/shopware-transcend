<?php declare(strict_types=1);

namespace Zx\Extensions\Rule;

use Shopware\Core\Checkout\Cart\Rule\CartRuleScope;
use Shopware\Core\Framework\Rule\Rule;
use Shopware\Core\Framework\Rule\RuleComparison;
use Shopware\Core\Framework\Rule\RuleConfig;
use Shopware\Core\Framework\Rule\RuleScope;
use Symfony\Component\Validator\Constraints\Type;

final class WeightRule extends Rule implements WeightCondition
{
    public const RULE_NAME = 'zxCartWeight';

    protected float $weight = 0.0;

    protected string $operator = '>=';

    public function match(RuleScope $scope): bool
    {
        if (!$scope instanceof CartRuleScope) {
            return false;
        }
        $weight = 0.0;
        foreach ($scope->getCart()->getLineItems() as $item) {
            $weight += ($item->getDeliveryInformation()?->getWeight() ?? 0.0) * $item->getQuantity();
        }

        return RuleComparison::numeric($weight, $this->weight, $this->operator);
    }

    public function describe(string $unit): string
    {
        return 'cart weight ' . $this->operator . ' ' . $this->weight . ' ' . $unit;
    }

    public function getConstraints(): array
    {
        return ['weight' => [new Type('numeric')], 'operator' => [new Type('string')]];
    }

    public function getConfig(): RuleConfig
    {
        return (new RuleConfig())->operatorSet(RuleConfig::OPERATOR_SET_NUMBER)->numberField('weight');
    }
}
