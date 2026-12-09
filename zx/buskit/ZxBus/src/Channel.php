<?php declare(strict_types=1);

namespace Zx\Bus;

use Doctrine\DBAL\Connection;
use Shopware\Core\PlatformRequest;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpKernel\HttpKernelInterface;

/**
 * The Admin API and the Store API inside the running request, for an app.
 *
 * During a synchronous hook the host does not call the shop back over the network. It says what it
 * would have asked (the method, the path, the body, the headers of an Admin or Store API call), and
 * the shop answers it here: as a sub-request through its own kernel, authenticated as the app's
 * integration. The answer is the one the API gives, and so are the rights: what the app's role may
 * not read or write is refused here as there.
 */
class Channel
{
    /** @var array<string, ?string> app name -> integration access key */
    private array $keys = [];

    /** @var array<string, array{status: int, body: mixed}> answers of this request, by key */
    private array $memo = [];

    public function __construct(
        private readonly HttpKernelInterface $kernel,
        private readonly Connection $connection,
        private readonly RequestStack $stack
    ) {
    }

    /**
     * @param array{api: string, method: string, path: string, body?: mixed, headers?: array<string, string>} $call
     *
     * @return array{status: int, body: mixed}
     */
    /** The attribute that marks a request the bus makes to answer a host (Channel::answer). */
    public const OWN = '_zx_bus';

    public function answer(string $app, array $call, bool $read = true): array
    {
        $key = self::key($call);
        if ($read && isset($this->memo[$key])) {
            return $this->memo[$key];
        }
        $headers = ['HTTP_ACCEPT' => 'application/json', 'CONTENT_TYPE' => 'application/json'];
        foreach ((array) ($call['headers'] ?? []) as $name => $value) {
            $headers['HTTP_' . strtoupper(str_replace('-', '_', (string) $name))] = (string) $value;
        }
        // never null: Symfony reads a request without content from php://input, which is the outer request's body
        // (a storefront form is no JSON: Shopware would answer 400; a Store API body would become this call's parameters)
        $body = \array_key_exists('body', $call) && $call['body'] !== null ? (string) json_encode($call['body'], \JSON_PRESERVE_ZERO_FRACTION) : '';
        $prefix = $call['api'] === 'store' ? '/store-api' : '/api';
        $request = Request::create($prefix . $call['path'], strtoupper($call['method']), [], [], [], $headers, $body);
        // the bus's own request: its kernel events are plumbing, not requests of the shop (EventHook)
        $request->attributes->set(self::OWN, true);
        if ($call['api'] !== 'store') {
            $access = $this->accessKey($app);
            if ($access === null) {
                return ['status' => 403, 'body' => ['errors' => [['detail' => "the app $app has no integration"]]]];
            }
            // As the API's own authentication would leave it: a token of the app's integration.
            $request->attributes->set(PlatformRequest::ATTRIBUTE_OAUTH_ACCESS_TOKEN_ID, 'zx-bus');
            $request->attributes->set(PlatformRequest::ATTRIBUTE_OAUTH_CLIENT_ID, $access);
            $request->attributes->set(PlatformRequest::ATTRIBUTE_OAUTH_PRE_AUTHENTICATED, true);
        }
        // The API call is a request of its own: for its duration it is the only one on the stack, so that
        // Shopware checks its scope, its sales channel and its language against it, not against the
        // storefront request it happens in.
        $requests = new \ReflectionProperty(RequestStack::class, 'requests');
        $outer = $requests->getValue($this->stack);
        $requests->setValue($this->stack, []);
        try {
            $response = $this->kernel->handle($request, HttpKernelInterface::SUB_REQUEST, true);
            $answer = ['status' => $response->getStatusCode(), 'body' => json_decode((string) $response->getContent(), true)];
        } catch (\Throwable $e) {
            $answer = ['status' => 500, 'body' => ['errors' => [['detail' => $e->getMessage()]]]];
        } finally {
            $requests->setValue($this->stack, $outer);
        }
        if ($read) {
            $this->memo[$key] = $answer;
        }

        return $answer;
    }

    /** @param array<string, mixed> $call */
    public static function key(array $call): string
    {
        return \Zx\Bus\Wire\Calls::key($call);
    }

    public function reset(): void
    {
        $this->memo = [];
    }

    private function accessKey(string $app): ?string
    {
        if (!\array_key_exists($app, $this->keys)) {
            $key = $this->connection->fetchOne('SELECT i.access_key FROM app a JOIN integration i ON i.id = a.integration_id WHERE a.name = :name AND a.active = 1', ['name' => $app]);
            $this->keys[$app] = \is_string($key) ? $key : null;
        }

        return $this->keys[$app];
    }
}
