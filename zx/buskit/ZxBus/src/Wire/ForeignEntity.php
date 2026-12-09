<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** An object of a class of the plugin, built in the shop on Shopware's Entity. See Foreign. */
#[\AllowDynamicProperties]
class ForeignEntity extends \Shopware\Core\Framework\DataAbstractionLayer\Entity implements Foreign
{
    use ForeignData;
}
