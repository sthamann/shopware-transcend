<?php declare(strict_types=1);

namespace Zx\Host\Http;

use Zx\Host\Host;

/**
 * A host process that stays: the plugin is linked once (0.2 to 0.4 s with Shopware's definitions) and
 * then serves request after request from memory. That is what makes a synchronous hook affordable; under
 * a web server that starts PHP for each request, every cart calculation would pay for the linking.
 *
 *   php runtime/bin/zx serve [address]      default 0.0.0.0:8000
 *
 * HTTP/1.1 with keep-alive, one request at a time per process; idle connections do not block others.
 * Start several processes on the same address: the port is opened with SO_REUSEPORT, and the kernel
 * shares the connections among them. After each request every service that keeps per-request state is
 * reset (Host::leave).
 */
final class Worker
{
    private const MAX_BODY = 16 * 1024 * 1024;

    public static function serve(string $address): int
    {
        $context = stream_context_create(['socket' => ['so_reuseport' => true, 'backlog' => 128]]);
        $server = @stream_socket_server('tcp://' . $address, $errno, $error, \STREAM_SERVER_BIND | \STREAM_SERVER_LISTEN, $context);
        if ($server === false) {
            fwrite(\STDERR, "cannot listen on $address: $error\n");

            return 1;
        }
        $linked = hrtime(true);
        Host::linker();
        fwrite(\STDERR, sprintf("zx host %s: linked in %.0f ms, serving on %s (pid %d)\n", Host::$config['app'] ?? '?', (hrtime(true) - $linked) / 1e6, $address, getmypid()));

        /** @var array<int, resource> $clients */
        $clients = [];
        /** @var array<int, string> $buffers */
        $buffers = [];
        while (true) {
            $read = array_merge([$server], array_values($clients));
            $write = $except = null;
            if (@stream_select($read, $write, $except, 60) === false) {
                continue;
            }
            foreach ($read as $socket) {
                if ($socket === $server) {
                    $client = @stream_socket_accept($server, 0);
                    if ($client !== false) {
                        stream_set_blocking($client, false);
                        $clients[(int) $client] = $client;
                        $buffers[(int) $client] = '';
                    }
                    continue;
                }
                $id = (int) $socket;
                $chunk = fread($socket, 65536);
                if ($chunk === '' || $chunk === false) {
                    if (feof($socket)) {
                        fclose($socket);
                        unset($clients[$id], $buffers[$id]);
                    }
                    continue;
                }
                $buffers[$id] .= $chunk;
                while (($request = self::take($buffers[$id])) !== null) {
                    if ($request === false) {
                        fwrite($socket, "HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n");
                        fclose($socket);
                        unset($clients[$id], $buffers[$id]);
                        continue 2;
                    }
                    [$method, $uri, $headers, $body] = $request;
                    try {
                        [$status, $out, $raw] = Kernel::handle($method, $uri, $headers, $body);
                    } finally {
                        Host::leave();
                    }
                    $close = strtolower($headers['connection'] ?? '') === 'close';
                    $head = 'HTTP/1.1 ' . $status . ' ' . self::reason($status) . "\r\n";
                    foreach ($out as $name => $value) {
                        $head .= $name . ': ' . $value . "\r\n";
                    }
                    $head .= 'Content-Length: ' . \strlen($raw) . "\r\nConnection: " . ($close ? 'close' : 'keep-alive') . "\r\n\r\n";
                    stream_set_blocking($socket, true);
                    fwrite($socket, $head . $raw);
                    stream_set_blocking($socket, false);
                    if (Host::$later !== []) {
                        // what the request put off until its answer went out (the replay of a mail); this
                        // process serves nobody else meanwhile
                        try {
                            Kernel::after();
                        } finally {
                            Host::leave();
                        }
                    }
                    if ($close) {
                        fclose($socket);
                        unset($clients[$id], $buffers[$id]);
                        continue 2;
                    }
                }
            }
        }
    }

    /**
     * One complete request from the front of the buffer, or null when it is not all there yet; false
     * when it cannot be read.
     *
     * @return array{0: string, 1: string, 2: array<string, string>, 3: string}|false|null
     */
    private static function take(string &$buffer): array|false|null
    {
        $end = strpos($buffer, "\r\n\r\n");
        if ($end === false) {
            return \strlen($buffer) > 65536 ? false : null;
        }
        $lines = explode("\r\n", substr($buffer, 0, $end));
        $first = explode(' ', array_shift($lines));
        if (\count($first) < 3) {
            return false;
        }
        $headers = [];
        foreach ($lines as $line) {
            $colon = strpos($line, ':');
            if ($colon !== false) {
                $headers[strtolower(trim(substr($line, 0, $colon)))] = trim(substr($line, $colon + 1));
            }
        }
        if (isset($headers['transfer-encoding'])) {
            return false;   // the shop sends a length; chunked bodies are not read here
        }
        $length = (int) ($headers['content-length'] ?? 0);
        if ($length < 0 || $length > self::MAX_BODY) {
            return false;
        }
        if (\strlen($buffer) < $end + 4 + $length) {
            return null;
        }
        $body = substr($buffer, $end + 4, $length);
        $buffer = (string) substr($buffer, $end + 4 + $length);

        return [$first[0], $first[1], $headers, $body];
    }

    private static function reason(int $status): string
    {
        return [200 => 'OK', 204 => 'No Content', 302 => 'Found', 400 => 'Bad Request', 401 => 'Unauthorized', 403 => 'Forbidden',
            404 => 'Not Found', 405 => 'Method Not Allowed', 422 => 'Unprocessable Entity', 500 => 'Internal Server Error', 501 => 'Not Implemented'][$status] ?? 'Status';
    }
}
