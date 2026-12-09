<?php declare(strict_types=1);

namespace Zx\Extensions\Cms;

use Shopware\Core\Content\Cms\Aggregate\CmsSlot\CmsSlotEntity;
use Shopware\Core\Content\Cms\DataResolver\CriteriaCollection;
use Shopware\Core\Content\Cms\DataResolver\Element\AbstractCmsElementResolver;
use Shopware\Core\Content\Cms\DataResolver\Element\ElementDataCollection;
use Shopware\Core\Content\Cms\DataResolver\ResolverContext\ResolverContext;
use Shopware\Core\Framework\Struct\ArrayStruct;

/** The CMS element zx-note: its configured text, in capitals. */
class NoteCmsResolver extends AbstractCmsElementResolver
{
    public function getType(): string
    {
        return 'zx-note';
    }

    public function collect(CmsSlotEntity $slot, ResolverContext $resolverContext): ?CriteriaCollection
    {
        return null;
    }

    public function enrich(CmsSlotEntity $slot, ResolverContext $resolverContext, ElementDataCollection $result): void
    {
        $text = (string) ($slot->getFieldConfig()->get('text')?->getValue() ?? '');
        $slot->setData(new ArrayStruct(['note' => mb_strtoupper($text)]));
    }
}
