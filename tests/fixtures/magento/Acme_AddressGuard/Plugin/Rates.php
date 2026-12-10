<?php
namespace Acme\AddressGuard\Plugin;

use Magento\Quote\Model\Quote\Address;

/** No shipping to German postcodes from 99000 on. */
class Rates
{
    public function afterGetGroupedAllShippingRates(Address $subject, $result)
    {
        $out = [];
        foreach ((array) $result as $carrier => $rates) {
            foreach ($rates as $rate) {
                $to = $rate->getAddress();
                if ($to->getCountryId() === 'DE' && (int) $to->getPostcode() >= 99000) {
                    continue;
                }
                $out[$carrier][] = $rate;
            }
        }

        return $out;
    }
}
