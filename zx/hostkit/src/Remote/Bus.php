<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Component\Messenger\Envelope;
use Symfony\Component\Messenger\MessageBusInterface;
use Symfony\Component\Messenger\Stamp\HandledStamp;
use Zx\Host\Host;
use Zx\Host\Unlinked;

/**
 * The message bus. A message of the plugin is handled at once by the plugin's own handler; the host has
 * no queue. A message meant for Shopware's own handlers has nobody to receive it here.
 */
class Bus implements MessageBusInterface
{
    public function dispatch(object $message, array $stamps = []): Envelope
    {
        $envelope = Envelope::wrap($message, $stamps);
        $message = $envelope->getMessage();
        $handled = false;
        foreach (Host::linker()->handlers($message) as [$service, $method]) {
            $result = Host::linker()->get($service)->$method($message);
            $envelope = $envelope->with(new HandledStamp($result, $service . '::' . $method));
            $handled = true;
        }
        if (!$handled) {
            throw new Unlinked(sprintf('A message of class %s was dispatched; no handler of the plugin takes it, and the shop\'s queue is not reachable from an app.', $message::class));
        }

        return $envelope;
    }
}
