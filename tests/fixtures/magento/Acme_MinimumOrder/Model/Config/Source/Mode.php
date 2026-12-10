<?php
namespace Acme\MinimumOrder\Model\Config\Source;

class Mode implements \Magento\Framework\Data\OptionSourceInterface
{
    public function toOptionArray()
    {
        return [['value' => 'block', 'label' => __('Block the checkout')], ['value' => 'surcharge', 'label' => __('Add a surcharge')]];
    }
}
