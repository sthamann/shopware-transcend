<?php
namespace Acme\AddressGuard\Plugin;

use Magento\Framework\App\Area;
use Magento\Framework\App\State;
use Magento\Framework\Exception\InputException;
use Magento\Framework\Webapi\Rest\Request;
use Magento\Quote\Api\Data\AddressInterface;
use Magento\Quote\Model\ShippingAddressManagementInterface;

/** The checkout's REST call may not carry template code in its addresses. */
class Guard
{
    public function __construct(private State $state, private Request $request)
    {
    }

    public function beforeAssign(ShippingAddressManagementInterface $subject, $cartId, AddressInterface $address): array
    {
        if ($this->state->getAreaCode() === Area::AREA_WEBAPI_REST
            && str_contains(strtolower((string) json_encode($this->request->getBodyParams())), '{{var')) {
            throw new InputException(__('This address is not permitted.'));
        }

        return [$cartId, $address];
    }
}
