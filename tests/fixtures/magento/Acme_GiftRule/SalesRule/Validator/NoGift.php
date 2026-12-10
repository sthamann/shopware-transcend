<?php
namespace Acme\GiftRule\SalesRule\Validator;

use Acme\GiftRule\SalesRule\Action\Gift;

/** A gift gets no other discount. */
class NoGift implements \Laminas\Validator\ValidatorInterface
{
    public function isValid($item)
    {
        return $item->getOptionByCode(Gift::OPTION) === null;
    }

    public function getMessages()
    {
        return [];
    }
}
