<?php declare(strict_types=1);

namespace Zx\Host;

/** The shop answered a call of the plugin's code with an error. The message is the shop's own. */
class ShopError extends \RuntimeException
{
    public function __construct(public readonly int $status, public readonly string $call, public readonly mixed $reply)
    {
        $details = [];
        foreach (\is_array($reply) ? ($reply['errors'] ?? []) : [] as $error) {
            $details[] = trim(($error['detail'] ?? $error['title'] ?? '') . (isset($error['source']['pointer']) ? ' (' . $error['source']['pointer'] . ')' : ''));
        }
        if ($details === [] && \is_array($reply)) {
            // a route of a plugin answers in its own shape: {"error": "..."}, {"message": "..."}
            foreach (['error', 'message', 'detail'] as $key) {
                if (\is_string($reply[$key] ?? null) && $reply[$key] !== '') {
                    $details[] = $reply[$key];
                    break;
                }
            }
        }
        $text = $details ? implode('; ', array_unique($details)) : (\is_string($reply) ? substr($reply, 0, 300) : 'no details');
        $hint = '';
        if (preg_match_all('/"([a-z0-9_]+:[a-z]+)"|Missing privilege[s]?:? ?\[?"?([a-z0-9_:", ]+)/i', $text, $m) && stripos($text, 'privilege') !== false) {
            $hint = ' Add the privilege to the <permissions> of the app (zx host --grant) and update the app in the shop.';
        }
        parent::__construct(sprintf('%s answered %d: %s.%s', $call, $status, rtrim($text, '.'), $hint));
        // Said here, not where it is caught: plugin code often catches \Exception and goes on.
        Host::log('shop refused: ' . $this->getMessage());
    }
}
