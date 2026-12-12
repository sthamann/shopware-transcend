<?php declare(strict_types=1);

namespace Zx\Portable;

use Shopware\Core\Framework\Plugin;
use Shopware\Core\Framework\Plugin\Context\InstallContext;
use Shopware\Core\Framework\Plugin\Context\UpdateContext;

class ZxPortable extends Plugin
{
    public function install(InstallContext $installContext): void
    {
        $this->fields($installContext);
    }

    public function update(UpdateContext $updateContext): void
    {
        $this->fields($updateContext);
    }

    private function fields(InstallContext|UpdateContext $context): void
    {
        require_once __DIR__ . '/Fields.php';
        $fields = json_decode(file_get_contents(__DIR__ . '/Resources/fields.json'), true, flags: JSON_THROW_ON_ERROR);
        \Zx\Port\Fields::install($this->container->get('custom_field_set.repository'),
            $this->container->get('custom_field.repository'), $fields, $context->getContext());
    }
}
