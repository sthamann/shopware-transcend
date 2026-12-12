<?php declare(strict_types=1);

namespace Zx\Application;

/** Only apply pre-authorized outputs. Nothing is written before the transaction returns. */
final class Client
{
    public function __construct(private readonly Dispatcher $dispatcher) {}

    public function enabled(): bool
    {
        return $this->dispatcher->owners('cart.fees') || $this->dispatcher->owners('checkout.order.before');
    }

    public function decide(array $items, ?array $checkout = null): array
    {
        $result = ['proposals'=>[], 'order_fields'=>[]];
        $gross = array_sum(array_column($items, 'gross'));
        $net = array_sum(array_column($items, 'net'));
        if ($items && $this->dispatcher->owners('cart.fees')) {
            $reply = $this->dispatcher->event('cart.fees', ['cart'=>['is_empty'=>false, 'subtotal'=>$net/100,
                'subtotal_tax'=>($gross-$net)/100, 'items'=>array_values($items)]]);
            if ($reply->status !== 'committed') throw new \RuntimeException('Incomplete cart event');
            $taken = [];
            foreach ($reply->effects as $i=>$effect) {
                $owner = $effect->owner;
                $fee = $effect->data;
                $max = $this->dispatcher->grant($owner)['maxFeeCents'] ?? 0;
                if ($effect->kind !== 'cart.fee' || !is_int($max) || !is_int($fee->cents) || $fee->cents<=0
                    || !is_string($fee->label) || strlen($fee->label)>180 || !is_bool($fee->taxable)
                    || ($taken[$owner] = ($taken[$owner] ?? 0) + $fee->cents) > $max) {
                    throw new \RuntimeException('Unapproved fee');
                }
                $result['proposals'][] = ['id'=>$owner.'.'.$effect->entry.'.'.$i, 'op'=>'fee',
                    'label'=>$fee->label,'net'=>$fee->cents,'tax'=>$fee->taxable ? 'goods' : 'none'];
            }
        }
        if ($checkout && $this->dispatcher->owners('checkout.order.before')) {
            $reply = $this->dispatcher->event('checkout.order.before',
                ['quote'=>$checkout['fields'], 'order'=>(object)[], 'items'=>array_values($items)]);
            if ($reply->status !== 'committed') throw new \RuntimeException('Incomplete checkout event');
            foreach ($reply->effects as $effect) {
                $field = $effect->data;
                $allowed = $this->dispatcher->grant($effect->owner)['dateFields'] ?? [];
                if ($effect->kind !== 'record.set' || !in_array($field->key, $allowed, true)
                    || !preg_match('/^[a-z][a-z0-9_]{0,47}$/D', $field->key)
                    || array_key_exists($field->key, $result['order_fields'])
                    || !is_string($field->value) || !preg_match('/^\d{4}-\d{2}-\d{2}$/D', $field->value)
                    || !checkdate((int)substr($field->value,5,2), (int)substr($field->value,8,2), (int)substr($field->value,0,4))) {
                    throw new \RuntimeException('Unapproved field');
                }
                $result['order_fields'][$field->key] = $field->value;
            }
        }
        return $result;
    }
}
