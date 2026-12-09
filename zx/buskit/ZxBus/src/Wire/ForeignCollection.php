<?php declare(strict_types=1);

namespace Zx\Bus\Wire;

/** An object of a class of the plugin, built in the shop on Shopware's Collection. See Foreign. */
#[\AllowDynamicProperties]
class ForeignCollection extends \Shopware\Core\Framework\Struct\Collection implements Foreign
{
    use ForeignData;
}
