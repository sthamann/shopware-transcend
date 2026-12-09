<?php declare(strict_types=1);

namespace Zx\Extensions\Payment;

use Shopware\Core\Checkout\Payment\Cart\PaymentHandler\AbstractPaymentHandler;
use Shopware\Core\Checkout\Payment\Cart\PaymentHandler\PaymentHandlerType;
use Shopware\Core\Checkout\Payment\Cart\PaymentTransactionStruct;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\Struct\Struct;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Request;

/** Pays at once: notes on the transaction that it was paid by note. */
class NotePaymentHandler extends AbstractPaymentHandler
{
    public function __construct(private readonly EntityRepository $orderTransactionRepository)
    {
    }

    public function supports(PaymentHandlerType $type, string $paymentMethodId, Context $context): bool
    {
        return false;
    }

    public function pay(Request $request, PaymentTransactionStruct $transaction, Context $context, ?Struct $validateStruct): ?RedirectResponse
    {
        $this->orderTransactionRepository->update([[
            'id' => $transaction->getOrderTransactionId(),
            'customFields' => ['zxPaidBy' => 'note'],
        ]], $context);

        return null;
    }
}
