<?php declare(strict_types=1);

namespace Zx\Port;

use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsAnyFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\Framework\Uuid\Uuid;

if (\class_exists(Fields::class, false)) {
    return;
}

/**
 * The checkout's fields of the carried extensions (a delivery date, a reference): the shop has no field of
 * its own for them, so each is a custom field of the order, zx_checkout_<plugin>__<key> in the set
 * zx_checkout_<plugin> (port/ports.json says which; zx/port.py names them). Zx\Port\Shop gives their values to every runtime as checkout.fields; a comment field is the
 * shop's customer comment and needs none.
 */
final class Fields
{
    public const SET = 'zx_checkout';

    /** @param list<array{name: string, set: string, key: string, type: string, ports: list<string>}> $fields */
    public static function install(EntityRepository $sets, EntityRepository $customFields, array $fields, Context $context): void
    {
        if ($fields === []) {
            return;
        }
        $set = $fields[0]['set'];
        $criteria = (new Criteria())->addFilter(new EqualsFilter('name', $set))->addAssociation('relations');
        $existing = $sets->search($criteria, $context)->first();
        $id = $existing?->getId() ?? Uuid::randomHex();
        $relation = ['entityName' => 'order'];
        foreach ($existing?->getRelations() ?? [] as $item) {
            if ($item->getEntityName() === 'order') {
                $relation['id'] = $item->getId();
                break;
            }
        }
        $known = [];
        foreach ($customFields->search((new Criteria())->addFilter(new EqualsAnyFilter('name', array_column($fields, 'name'))), $context) as $field) {
            $known[$field->getName()] = $field->getId();
        }
        $rows = [];
        foreach (array_values($fields) as $i => $f) {
            $type = ['date' => 'datetime', 'datetime' => 'datetime', 'timestamp' => 'datetime'][$f['type']] ?? 'text';
            $label = ucfirst(str_replace('_', ' ', $f['key'])) . ' (' . implode(', ', $f['ports']) . ')';
            $config = $type === 'datetime' ? ['type' => 'date', 'dateType' => 'date', 'customFieldType' => 'date'] : ['type' => 'text', 'customFieldType' => 'text'];
            $rows[] = ['id' => $known[$f['name']] ?? Uuid::randomHex(), 'name' => $f['name'], 'type' => $type,
                'config' => $config + ['label' => ['en-GB' => $label], 'customFieldPosition' => $i + 1, 'componentName' => 'sw-field']];
        }
        $sets->upsert([['id' => $id, 'name' => $set, 'config' => ['label' => ['en-GB' => 'Checkout', 'de-DE' => 'Checkout']],
            'relations' => [$relation], 'customFields' => $rows]], $context);
    }

    /** checkout.fields of an order: its custom fields zx_checkout_<plugin>__<key> (and an object zx_checkout). */
    public static function of(array $customFields): array
    {
        $out = \is_array($customFields[self::SET] ?? null) ? $customFields[self::SET] : [];
        foreach ($customFields as $name => $value) {
            if (\is_string($name) && str_starts_with($name, self::SET . '_') && str_contains($name, '__') && $value !== null && $value !== '') {
                $out[substr($name, strrpos($name, '__') + 2)] = \is_string($value) && preg_match('/^\d{4}-\d\d-\d\dT/', $value) ? substr($value, 0, 10) : $value;
            }
        }

        return $out;
    }
}
