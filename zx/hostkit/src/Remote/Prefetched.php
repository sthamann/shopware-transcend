<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsAnyFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\EqualsFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\Filter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\MultiFilter;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Filter\NotFilter;

/**
 * Rows the shop sent along with a synchronous hook, because the logic graph said the handler will read
 * them: per entity the ids it can know in advance (the products in the cart) and the fields the
 * handler's criteria name. A search that asks only for those ids and filters only on those fields is
 * answered from them, without a call back to the shop. Anything else goes to the shop as before.
 */
final class Prefetched
{
    /** @var array<string, array{fields: list<string>, rows: array<string, array<string, mixed>>}> */
    private static array $entities = [];

    public static int $answered = 0;

    /** @param array<string, array<string, mixed>> $entities */
    public static function seed(array $entities): void
    {
        self::$entities = [];
        foreach ($entities as $name => $data) {
            self::$entities[(string) $name] = ['fields' => array_values((array) ($data['fields'] ?? [])), 'rows' => (array) ($data['rows'] ?? [])];
        }
    }

    public static function reset(): void
    {
        self::$entities = [];
    }

    /** @return list<string>|null the matching ids in the order asked, or null if the rows cannot answer */
    public static function ids(string $entity, Criteria $criteria): ?array
    {
        $known = self::$entities[$entity] ?? null;
        $ids = $criteria->getIds();
        if ($known === null || $ids === [] || $criteria->getQueries() !== [] || $criteria->getAggregations() !== []
            || $criteria->getPostFilters() !== [] || $criteria->getTerm() !== null || $criteria->getAssociations() !== []) {
            return null;
        }
        foreach ($ids as $id) {
            if (!\is_string($id) || !isset($known['rows'][$id])) {
                return null;
            }
        }
        $filters = $criteria->getFilters();
        $out = [];
        foreach ($ids as $id) {
            $row = $known['rows'][$id];
            $match = true;
            foreach ($filters as $filter) {
                $result = self::matches($filter, $row, $known['fields'], $entity);
                if ($result === null) {
                    return null;
                }
                $match = $match && $result;
            }
            if ($match) {
                $out[] = $id;
            }
        }
        ++self::$answered;
        $offset = (int) ($criteria->getOffset() ?? 0);

        return \array_slice($out, $offset, $criteria->getLimit());
    }

    /** true / false, or null when the filter names something that was not sent */
    private static function matches(Filter $filter, array $row, array $fields, string $entity): ?bool
    {
        $field = static function (string $name) use ($entity): string {
            return str_starts_with($name, $entity . '.') ? substr($name, \strlen($entity) + 1) : $name;
        };
        if ($filter instanceof EqualsFilter) {
            $name = $field($filter->getField());
            if (!\in_array($name, $fields, true) || !\array_key_exists($name, $row)) {
                return null;
            }

            return self::same($row[$name], $filter->getValue());
        }
        if ($filter instanceof EqualsAnyFilter) {
            $name = $field($filter->getField());
            if (!\in_array($name, $fields, true) || !\array_key_exists($name, $row)) {
                return null;
            }
            foreach ($filter->getValue() as $v) {
                if (self::same($row[$name], $v)) {
                    return true;
                }
            }

            return false;
        }
        if ($filter instanceof MultiFilter) {
            $results = [];
            foreach ($filter->getQueries() as $q) {
                $r = self::matches($q, $row, $fields, $entity);
                if ($r === null) {
                    return null;
                }
                $results[] = $r;
            }
            $any = \in_array(true, $results, true);
            $all = !\in_array(false, $results, true);
            $value = $filter->getOperator() === MultiFilter::CONNECTION_OR ? $any : ($filter->getOperator() === MultiFilter::CONNECTION_XOR ? \count(array_filter($results)) === 1 : $all);

            return $filter instanceof NotFilter ? !$value : $value;
        }

        return null;
    }

    private static function same(mixed $stored, mixed $asked): bool
    {
        if (\is_bool($asked) || \is_bool($stored)) {
            return (bool) $stored === (bool) $asked;
        }
        if (is_numeric($stored) && is_numeric($asked)) {
            return (float) $stored === (float) $asked;
        }

        return $stored === $asked;
    }
}
