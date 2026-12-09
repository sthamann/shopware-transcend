<?php declare(strict_types=1);

namespace Zx\Host;

use Shopware\Core\Content\Flow\Dispatching\FlowState;
use Shopware\Core\Content\Flow\Dispatching\StorableFlow;
use Shopware\Core\Content\Flow\Events\FlowSendMailActionEvent;
use Shopware\Core\Content\Mail\Service\Mail;
use Shopware\Core\Content\Mail\Service\MailSender;
use Shopware\Core\Content\MailTemplate\MailTemplateEntity;
use Shopware\Core\Content\MailTemplate\Service\Event\MailBeforeSentEvent;
use Shopware\Core\Content\MailTemplate\Service\Event\MailSentEvent;
use Shopware\Core\Defaults;
use Shopware\Core\Framework\Api\Context\SystemSource;
use Shopware\Core\Framework\Context;
use Shopware\Core\Framework\Validation\DataBag\DataBag;
use Shopware\Core\PlatformRequest;
use Shopware\Core\System\SystemConfig\SystemConfigService;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\Mailer\Event\FailedMessageEvent;
use Symfony\Component\Mailer\Event\MessageEvent;
use Symfony\Component\Mailer\Event\SentMessageEvent;
use Symfony\Component\Mime\Address;
use Symfony\Component\Mime\Email;

/**
 * The shop's mails, replayed for a plugin that takes part in sending them.
 *
 * A plugin that wraps Shopware's mail sender, or listens to the events around a mail, is never called
 * by the shop once it is an app. But the shop writes down every mail it sends: three entries in its
 * log (log_entry), with the data the mail was made from, the data its template got, and the rendered
 * subject and contents. From those the mail is made again here, and what Shopware's mail service does
 * with it is done again in the same order, with the plugin's classes in their places:
 *
 *   FlowSendMailActionEvent    if a flow sent it
 *   MailBeforeSentEvent
 *   MailSender::send()         the plugin's decorators, around a sender that sends nothing
 *   SentMessageEvent
 *   MailSentEvent
 *
 * The webhook mail.sent says that there is something to read; `zx tasks` reads too.
 *
 * What a replay cannot have: the bytes the shop sent (the message is built again, so its id, date and
 * boundaries differ), attachments (the log has none), and a mail the shop keeps out of its log (the
 * password recovery mails, see shopware.logger.exclude_events). It runs after the mail left: a
 * listener that changes or stops the mail changes nothing in the shop.
 */
final class Mails
{
    private const MESSAGES = ['mail.before.send', 'mail.after.create.message', 'mail.sent'];
    private const OVERLAP = 15;

    /** Seconds a bus call around a mail counts as "the shop delivers mails itself". */
    private const LIVE = 600;

    private static bool $replaying = false;

    /** @var array<string, ?string> */
    private static array $flows = [];

    public static function replaying(): bool
    {
        return self::$replaying;
    }

    /**
     * The shop called the plugin's mail code itself, through the ZX bus, while it sent a mail. Then
     * the plugin saw that mail as it left, and a replay from the log would show it a second time.
     */
    public static function live(ShopClient $shop): void
    {
        $file = Host::var('mails/' . preg_replace('/[^A-Za-z0-9_-]/', '_', $shop->id) . '.live');
        @mkdir(\dirname($file), 0700, true);
        @touch($file);
    }

    /** Is the event one around a mail (a bus hook on it means the shop delivers these itself)? */
    public static function event(string $name): bool
    {
        return \in_array($name, [MailBeforeSentEvent::class, MailBeforeSentEvent::EVENT_NAME, MailSentEvent::class, MailSentEvent::EVENT_NAME,
            SentMessageEvent::class, FailedMessageEvent::class, MessageEvent::class, FlowSendMailActionEvent::class], true);
    }

    /** Does the plugin take part in the sending of mails? */
    public static function wanted(): bool
    {
        $linker = Host::linker();
        if (\in_array(MailSender::class, $linker->report()['decorators'], true)) {
            return true;
        }
        $dispatcher = $linker->get('event_dispatcher');
        foreach ([MailBeforeSentEvent::class, MailBeforeSentEvent::EVENT_NAME, MailSentEvent::class, MailSentEvent::EVENT_NAME,
            SentMessageEvent::class, FailedMessageEvent::class, MessageEvent::class] as $event) {
            if ($dispatcher->hasListeners($event)) {
                return true;
            }
        }

        return false;
    }

    /**
     * Replays the mails the shop sent since the last call. -> how many.
     *
     * @param int $wait seconds to wait for the shop's log: the webhook may be faster than the log entry
     */
    public static function replay(ShopClient $shop, int $wait = 0): int
    {
        if (!self::wanted()) {
            return 0;
        }
        $file = Host::var('mails/' . preg_replace('/[^A-Za-z0-9_-]/', '_', $shop->id) . '.json');
        @mkdir(\dirname($file), 0700, true);
        $lock = fopen($file . '.lock', 'c');
        flock($lock, \LOCK_EX);
        try {
            $state = json_decode((string) @file_get_contents($file), true);
            if (!\is_array($state)) {
                // nothing from before the app came into this shop
                $state = ['since' => (float) ($shop->registered() ?? time()), 'done' => []];
            }
            // With the ZX bus in the shop the plugin sees each mail as it leaves. Its mails are only noted here.
            $live = (int) @filemtime(Host::var('mails/' . preg_replace('/[^A-Za-z0-9_-]/', '_', $shop->id) . '.live')) > time() - self::LIVE;
            $wait = $live ? 0 : $wait;
            $count = 0;
            for ($try = 0; ; ++$try) {
                $entries = self::entries($shop, $state['since'] - self::OVERLAP);
                $used = [];
                foreach ($entries as $entry) {
                    if ($entry['message'] !== 'mail.sent' || isset($state['done'][$entry['id']]) || $entry['at'] < $state['since'] - self::OVERLAP) {
                        continue;
                    }
                    $created = self::partner($entries, $entry, 'mail.after.create.message', $used);
                    $before = self::partner($entries, $entry, 'mail.before.send', $used);
                    $state['done'][$entry['id']] = $entry['at'];
                    $state['since'] = max($state['since'], $entry['at']);
                    if ($live || isset($created['data']['data'][Remote\Mailer::MARK])) {
                        continue;                         // the plugin saw this one when it left: through the bus, or because the host sent it
                    }
                    try {
                        self::one($entry['data'], (array) ($created['data']['data'] ?? []), (array) ($before['data']['templateData'] ?? []));
                        ++$count;
                    } catch (\Throwable $e) {
                        Host::log(sprintf("The mail '%s' of %s could not be replayed: %s: %s", (string) ($entry['data']['subject'] ?? ''), gmdate('c', (int) $entry['at']), $e::class, $e->getMessage()));
                    }
                }
                if ($count > 0 || $try >= $wait) {
                    break;
                }
                sleep(1);
            }
            $state['done'] = array_filter($state['done'], static fn ($at): bool => $at >= $state['since'] - 2 * self::OVERLAP);
            file_put_contents($file, json_encode($state));

            return $count;
        } finally {
            flock($lock, \LOCK_UN);
            fclose($lock);
        }
    }

    /**
     * The shop's log entries about mails, oldest first.
     *
     * @return list<array{id: string, message: string, at: float, data: array<string, mixed>}>
     */
    private static function entries(ShopClient $shop, float $from): array
    {
        $out = [];
        for ($page = 1; $page <= 50; ++$page) {
            $reply = $shop->admin('POST', '/search/log-entry', [
                'filter' => [
                    ['type' => 'equalsAny', 'field' => 'message', 'value' => self::MESSAGES],
                    ['type' => 'range', 'field' => 'createdAt', 'parameters' => ['gte' => gmdate('Y-m-d\TH:i:s', (int) floor($from)) . '+00:00']],
                ],
                'sort' => [['field' => 'createdAt', 'order' => 'ASC']],
                'includes' => ['log_entry' => ['id', 'message', 'context', 'createdAt']],
                'page' => $page, 'limit' => 100, 'total-count-mode' => 0,
            ]);
            $rows = $reply['data'] ?? [];
            foreach ($rows as $row) {
                $at = \DateTimeImmutable::createFromFormat(\DATE_RFC3339_EXTENDED, (string) ($row['createdAt'] ?? ''));
                $out[] = ['id' => (string) $row['id'], 'message' => (string) $row['message'], 'at' => $at ? (float) $at->format('U.v') : 0.0,
                    'data' => (array) ($row['context']['additionalData'] ?? [])];
            }
            if (\count($rows) < 100) {
                break;
            }
        }
        usort($out, static fn (array $a, array $b): int => $a['at'] <=> $b['at']);

        return $out;
    }

    /**
     * The entry Shopware wrote for the same mail at an earlier step: same event, same recipients, just before.
     *
     * @param list<array{id: string, message: string, at: float, data: array<string, mixed>}> $entries
     * @param array<string, bool> $used
     *
     * @return array{id: string, message: string, at: float, data: array<string, mixed>}|null
     */
    private static function partner(array $entries, array $sent, string $message, array &$used): ?array
    {
        $found = null;
        $to = array_keys((array) ($sent['data']['recipients'] ?? []));
        sort($to);
        foreach ($entries as $entry) {
            if ($entry['message'] !== $message || isset($used[$entry['id']]) || $entry['at'] > $sent['at'] + 0.002 || $entry['at'] < $sent['at'] - 10) {
                continue;
            }
            $theirs = array_keys((array) ($entry['data']['data']['recipients'] ?? []));
            sort($theirs);
            if ($theirs === $to && ($entry['data']['eventName'] ?? null) === ($sent['data']['eventName'] ?? null)) {
                $found = $entry;                          // the latest that fits
            }
        }
        if ($found !== null) {
            $used[$found['id']] = true;
        }

        return $found;
    }

    /**
     * @param array<string, mixed> $sent what mail.sent logged: subject, contents, recipients, eventName
     * @param array<string, mixed> $data the data the mail was made from
     * @param array<string, mixed> $templateData what its template got
     */
    private static function one(array $sent, array $data, array $templateData): void
    {
        $linker = Host::linker();
        $dispatcher = $linker->get('event_dispatcher');
        $eventName = \is_string($sent['eventName'] ?? null) ? $sent['eventName'] : null;
        $salesChannelId = \is_string($data['salesChannelId'] ?? null) ? $data['salesChannelId'] : null;
        $language = \is_string($data['languageId'] ?? null) && $data['languageId'] !== Defaults::LANGUAGE_SYSTEM ? [$data['languageId'], Defaults::LANGUAGE_SYSTEM] : [Defaults::LANGUAGE_SYSTEM];
        $context = new Context(new SystemSource(), [], Defaults::CURRENCY, $language);
        $data += ['subject' => $sent['subject'] ?? '', 'recipients' => $sent['recipients'] ?? []];

        if ($eventName !== null && \is_string($data['templateId'] ?? null) && $dispatcher->hasListeners(FlowSendMailActionEvent::class)) {
            $data = self::flow($eventName, $data, $templateData, $context);
        }

        $addresses = static function (mixed $map): array {
            $out = [];
            foreach (\is_array($map) ? $map : (\is_string($map) && $map !== '' ? [$map => $map] : []) as $address => $name) {
                $out[] = new Address((string) $address, \is_string($name) && $name !== $address ? $name : '');
            }

            return $out;
        };
        $config = $linker->get(SystemConfigService::class);
        $sender = $data['senderMail'] ?? $data['senderEmail'] ?? null;
        $sender = \is_string($sender) && trim($sender) !== '' ? trim($sender)
            : (trim($config->getString('core.basicInformation.email', $salesChannelId)) ?: trim($config->getString('core.mailerSettings.senderAddress', $salesChannelId)));
        if ($sender === '') {
            throw new Unlinked('The shop has no sender address (core.basicInformation.email).');
        }
        $mail = class_exists(Mail::class) ? new Mail() : new Email();
        $mail->subject((string) ($sent['subject'] ?? ''))
            ->from(new Address($sender, \is_string($data['senderName'] ?? null) ? $data['senderName'] : ''))
            ->to(...$addresses($sent['recipients'] ?? []));
        $contents = (array) ($sent['contents'] ?? []);
        if (\is_string($contents['text/html'] ?? null)) {
            $mail->html($contents['text/html']);
        }
        if (\is_string($contents['text/plain'] ?? null)) {
            $mail->text($contents['text/plain']);
        }
        foreach (['recipientsCc' => 'addCc', 'recipientsBcc' => 'addBcc', 'replyTo' => 'addReplyTo'] as $key => $method) {
            if ($addresses($data[$key] ?? null) !== []) {
                $mail->$method(...$addresses($data[$key]));
            }
        }
        if ($addresses($data['returnPath'] ?? null) !== []) {
            $mail->returnPath($addresses($data['returnPath'])[0]);
        }

        $stack = $linker->get('request_stack');
        $request = new Request();
        if ($salesChannelId !== null) {
            $request->attributes->set(PlatformRequest::ATTRIBUTE_SALES_CHANNEL_ID, $salesChannelId);
        }
        $stack->push($request);
        self::$replaying = true;
        try {
            $dispatcher->dispatch(new MailBeforeSentEvent($data, $mail, $context, $eventName));
            $linker->get(MailSender::class)->send($mail);
            $dispatcher->dispatch(new MailSentEvent((string) ($sent['subject'] ?? ''), (array) ($sent['recipients'] ?? []), $contents, $context, $eventName, $data, $templateData, $mail));
        } finally {
            self::$replaying = false;
            $stack->pop();
        }
    }

    /**
     * What a flow's mail action does before it hands the mail over: it shows the mail's data to listeners,
     * who may add to it.
     *
     * @param array<string, mixed> $data
     * @param array<string, mixed> $templateData
     *
     * @return array<string, mixed>
     */
    private static function flow(string $eventName, array $data, array $templateData, Context $context): array
    {
        $flowId = self::flowId($eventName, (string) $data['templateId']);
        if ($flowId === null) {
            return $data;
        }
        $ids = array_filter([
            'orderId' => $templateData['order']['id'] ?? null,
            'customerId' => $templateData['customer']['id'] ?? $templateData['order']['orderCustomer']['customerId'] ?? null,
            'salesChannelId' => $data['salesChannelId'] ?? null,
            'languageId' => $data['languageId'] ?? null,
        ], '\is_string');
        $flow = new StorableFlow($eventName, $context, $ids, $ids);
        $state = new FlowState();
        $state->flowId = $flowId;
        $flow->setFlowState($state);
        $template = new MailTemplateEntity();
        $template->setId((string) $data['templateId']);
        $bag = new DataBag($data);
        Host::linker()->get('event_dispatcher')->dispatch(new FlowSendMailActionEvent($bag, $template, $flow));

        return $bag->all();
    }

    /** The active flow of that event that sends that template. The log does not name the flow. */
    private static function flowId(string $eventName, string $templateId): ?string
    {
        $key = Host::shop()->id . '|' . $eventName . '|' . $templateId;
        if (\array_key_exists($key, self::$flows)) {
            return self::$flows[$key];
        }
        $found = null;
        try {
            $reply = Host::shop()->admin('POST', '/search/flow-sequence', [
                'filter' => [
                    ['type' => 'equals', 'field' => 'actionName', 'value' => 'action.mail.send'],
                    ['type' => 'equals', 'field' => 'flow.eventName', 'value' => $eventName],
                    ['type' => 'equals', 'field' => 'flow.active', 'value' => true],
                ],
                'includes' => ['flow_sequence' => ['id', 'flowId', 'config']], 'limit' => 100, 'total-count-mode' => 0,
            ]);
            foreach ($reply['data'] ?? [] as $row) {
                if (($row['config']['mailTemplateId'] ?? null) === $templateId) {
                    $found = (string) $row['flowId'];
                    break;
                }
            }
        } catch (\Throwable $e) {
            Host::log('The flow of a mail could not be looked up: ' . $e->getMessage());
        }

        return self::$flows[$key] = $found;
    }
}
