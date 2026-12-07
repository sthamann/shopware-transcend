<?php declare(strict_types=1);

namespace Swag\ExamplePlugin\Core\Content\Bundle;

use Shopware\Core\Framework\DataAbstractionLayer\Entity;
use Shopware\Core\Framework\DataAbstractionLayer\EntityIdTrait;

class BundleEntity extends Entity
{
    use EntityIdTrait;

    protected string $name;

    protected ?float $discount = null;

    public function getName(): string
    {
        return $this->name;
    }
}
