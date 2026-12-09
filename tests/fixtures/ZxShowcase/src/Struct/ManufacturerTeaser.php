<?php declare(strict_types=1);

namespace Zx\Showcase\Struct;

use Shopware\Core\Framework\Struct\Struct;

/** Other manufacturers of the shop, shown on a product page. A class of the plugin: the shop does not have it. */
class ManufacturerTeaser extends Struct
{
    /** @param list<string> $names */
    public function __construct(protected array $names, protected int $total)
    {
    }

    /** @return list<string> */
    public function getNames(): array
    {
        return $this->names;
    }

    public function getTotal(): int
    {
        return $this->total;
    }

    public function getApiAlias(): string
    {
        return 'zx_manufacturer_teaser';
    }
}
