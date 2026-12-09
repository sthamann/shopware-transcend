<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Shopware\Core\Content\Mail\Service\AbstractMailSender;
use Shopware\Core\Framework\Plugin\Exception\DecorationPatternException;
use Shopware\Core\PlatformRequest;
use Symfony\Component\Mailer\Envelope;
use Symfony\Component\Mailer\Event\FailedMessageEvent;
use Symfony\Component\Mailer\Event\SentMessageEvent;
use Symfony\Component\Mailer\SentMessage;
use Symfony\Component\Mime\Address;
use Symfony\Component\Mime\Email;
use Zx\Host\Host;
use Zx\Host\Mails;

/**
 * Shopware's mail sender. The shop has the mailer, so a mail the plugin sends is sent by the shop,
 * through its mail API. The events Symfony's mailer raises around a transport are raised here, for the
 * plugin's listeners: sent when the shop took the mail, failed when it did not.
 *
 * While a mail of the shop is replayed (see Mails), nothing is sent: the shop sent it already.
 * Inside a call of the ZX bus the shop's own sender is asked instead (see Linker, decorators).
 *
 * What the API does not carry: headers of the plugin's own, and an attachment whose content is not
 * text (the call is JSON). Such an attachment is left out and named in the log.
 */
class Mailer extends AbstractMailSender
{
    /** A key in the mail's data that says the host sent it; the shop writes it into its log. */
    public const MARK = 'zxHost';

    public function getDecorated(): AbstractMailSender
    {
        throw new DecorationPatternException(self::class);
    }

    public function send(Email $email, ?Envelope $envelope = null): void
    {
        $bus = Host::busChannel();
        if ($bus !== null) {
            // The shop is sending right now and asked the plugin's decorator through the ZX bus: what
            // that decorator wraps is the shop's own sender, which sends and dispatches as it does.
            $bus->inner(\Shopware\Core\Content\Mail\Service\MailSender::class, 'send', [$email, $envelope]);

            return;
        }
        $dispatcher = Host::linker()->get('event_dispatcher');
        if (!Mails::replaying()) {
            try {
                Host::shop()->admin('POST', '/_action/mail-template/send', self::payload($email));
            } catch (\Throwable $e) {
                $dispatcher->dispatch(new FailedMessageEvent($email, $e));

                throw $e;
            }
        }
        $dispatcher->dispatch(new SentMessageEvent(new SentMessage($email, $envelope ?? Envelope::create($email))));
    }

    /** @return array<string, mixed> */
    private static function payload(Email $email): array
    {
        $map = static function (array $addresses): array {
            $out = [];
            foreach ($addresses as $address) {
                $out[$address->getAddress()] = $address->getName() !== '' ? $address->getName() : $address->getAddress();
            }

            return $out;
        };
        $html = $email->getHtmlBody();
        $text = $email->getTextBody();
        $html = \is_string($html) && trim($html) !== '' ? $html : nl2br(htmlspecialchars((string) $text));
        $text = \is_string($text) && trim($text) !== '' ? $text : trim(strip_tags($html));
        $from = $email->getFrom()[0] ?? null;
        $request = Host::linker()->get('request_stack')->getMainRequest();
        $salesChannelId = $request?->attributes->get(PlatformRequest::ATTRIBUTE_SALES_CHANNEL_ID);
        $payload = [
            'recipients' => $map($email->getTo()),
            // the shop renders what it is given as a template; this is a finished mail
            'subject' => self::literal((string) $email->getSubject()),
            'contentHtml' => self::literal($html),
            'contentPlain' => self::literal($text),
            'salesChannelId' => \is_string($salesChannelId) ? $salesChannelId : null,
            self::MARK => bin2hex(random_bytes(8)),
        ];
        if ($from instanceof Address) {
            $payload['senderName'] = self::literal($from->getName() !== '' ? $from->getName() : $from->getAddress());
            $payload['senderMail'] = $from->getAddress();
        }
        foreach (['recipientsCc' => $email->getCc(), 'recipientsBcc' => $email->getBcc(), 'replyTo' => $email->getReplyTo()] as $key => $addresses) {
            if ($addresses !== []) {
                $payload[$key] = $map($addresses);
            }
        }
        if ($email->getReturnPath() instanceof Address) {
            $payload['returnPath'] = $email->getReturnPath()->getAddress();
        }
        foreach ($email->getAttachments() as $part) {
            $content = $part->getBody();
            if (!mb_check_encoding($content, 'UTF-8')) {
                Host::log(sprintf("The attachment '%s' was left out of a mail: the shop's mail API takes text only.", (string) $part->getFilename()));
                continue;
            }
            $payload['binAttachments'][] = ['content' => $content, 'fileName' => (string) ($part->getFilename() ?? 'attachment'),
                'mimeType' => $part->getMediaType() . '/' . $part->getMediaSubtype()];
        }

        return $payload;
    }

    /** `$text` as a Twig template that renders to exactly `$text`. */
    public static function literal(string $text): string
    {
        if (!str_contains($text, '{') && !str_contains($text, '}')) {
            return $text;
        }
        $out = '';
        foreach (preg_split('/(\{%-?\s*endverbatim\s*-?%\})/', $text, -1, \PREG_SPLIT_DELIM_CAPTURE) ?: [$text] as $i => $part) {
            if ($part === '') {
                continue;
            }
            $out .= $i % 2 ? "{{ '" . addcslashes($part, "'\\") . "'|raw }}" : '{% verbatim %}' . $part . '{% endverbatim %}';
        }

        return $out;
    }
}
