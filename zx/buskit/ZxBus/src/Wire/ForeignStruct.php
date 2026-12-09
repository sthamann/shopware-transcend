<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** An object of a class of the plugin, built in the shop on Shopware's Struct. See Foreign. */
#[\AllowDynamicProperties]
class ForeignStruct extends \Shopware\Core\Framework\Struct\Struct implements Foreign
{
    use ForeignData;
}
