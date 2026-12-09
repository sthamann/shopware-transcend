<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** An object of a class of the plugin, built in the shop on Shopware's EntityCollection. See Foreign. */
#[\AllowDynamicProperties]
class ForeignEntityCollection extends \Shopware\Core\Framework\DataAbstractionLayer\EntityCollection implements Foreign
{
    use ForeignData;
}
