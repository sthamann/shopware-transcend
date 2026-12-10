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
 * `--workers=N` (or ZX_WORKERS) forks N of them on one socket; several hosts on the same address work
 * too: the port is opened with SO_REUSEPORT, and the kernel shares the connections among them. After each request every service that keeps per-request state is
 * reset (Host::leave).
 *
 * `--idle=S` (or ZX_IDLE): a host that is not asked needs no memory. The process listens without linking;
 * the first connection forks the worker(s), which link and serve, and a worker that has had no request
 * and no connection for S seconds ends. The next connection forks them again: it waits for the linking
 * once (0.2 to 0.4 s), every request after it does not. Many hosts on one machine then hold memory only
 * for those in use.
 */
final class Worker
{
    private const MAX_BODY = 16 * 1024 * 1024;

    public static function serve(string $address, int $workers = 1, int $idle = 0): int
    {
        $context = stream_context_create(['socket' => ['so_reuseport' => true, 'backlog' => 512]]);
        $server = @stream_socket_server('tcp://' . $address, $errno, $error, \STREAM_SERVER_BIND | \STREAM_SERVER_LISTEN, $context);
        if ($server === false) {
            fwrite(\STDERR, "cannot listen on $address: $error\n");

            return 1;
        }
        if ($idle > 0 && \function_exists('pcntl_fork')) {
            return self::lazy($server, $address, $workers, $idle);
        }
        if ($workers > 1 && \function_exists('pcntl_fork')) {
            return self::supervise($server, $address, $workers);
        }

        return self::loop($server, $address);
    }

    /**
     * Listen, link nothing; fork the workers when a connection comes, wait until all of them have ended
     * (each after `$idle` seconds without a request), listen again.
     *
     * @param resource $server
     */
    private static function lazy($server, string $address, int $workers, int $idle): int
    {
        $children = [];
        pcntl_signal(\SIGTERM, static function () use (&$children): void {
            foreach (array_keys($children) as $pid) {
                posix_kill($pid, \SIGTERM);
            }
            exit(0);
        });
        fwrite(\STDERR, sprintf("zx host %s: listening on %s, linked on demand, workers end after %d s idle (pid %d)\n", Host::$config['app'] ?? '?', $address, $idle, getmypid()));
        $forked = 0.0;
        while (true) {
            pcntl_signal_dispatch();
            if ($children === []) {
                $read = [$server];
                $write = $except = null;
                if (@stream_select($read, $write, $except, 5) !== 1) {
                    continue;
                }
                // workers that ended right after they started (a link that fails) leave the connection waiting:
                // forking again at once would do so forever. They are started again after a pause.
                if (microtime(true) - $forked < 10.0) {
                    fwrite(\STDERR, sprintf("zx host %s: the workers ended within 10 s of their start; starting them again in 10 s\n", Host::$config['app'] ?? '?'));
                    sleep(10);
                }
                $forked = microtime(true);
                for ($i = 0; $i < $workers; ++$i) {
                    $pid = pcntl_fork();
                    if ($pid === 0) {
                        pcntl_signal(\SIGTERM, \SIG_DFL);
                        exit(self::loop($server, $address, $idle));
                    }
                    if ($pid > 0) {
                        $children[$pid] = true;
                    }
                }
                continue;
            }
            $pid = pcntl_wait($status, \WNOHANG);
            if ($pid > 0) {
                unset($children[$pid]);
                continue;
            }
            usleep(200000);
        }
    }

    /**
     * Several worker processes on one socket, each a host of its own: the supervisor forks them before
     * anything is linked, so that no connection (database, shop) is shared between processes, and starts
     * a worker again when one ends. Each keeps its own trees; a worker that lacks one the shop sent to
     * another asks for it once (`missing`), and has it from then on.
     *
     * @param resource $server
     */
    private static function supervise($server, string $address, int $workers): int
    {
        $children = [];
        $start = static function () use ($server, $address, &$children): void {
            $pid = pcntl_fork();
            if ($pid === 0) {
                pcntl_signal(\SIGTERM, \SIG_DFL);
                exit(self::loop($server, $address));
            }
            if ($pid > 0) {
                $children[$pid] = true;
            }
        };
        pcntl_signal(\SIGTERM, static function () use (&$children): void {
            foreach (array_keys($children) as $pid) {
                posix_kill($pid, \SIGTERM);
            }
            exit(0);
        });
        for ($i = 0; $i < $workers; ++$i) {
            $start();
        }
        fwrite(\STDERR, sprintf("zx host %s: %d workers on %s (supervisor pid %d)\n", Host::$config['app'] ?? '?', $workers, $address, getmypid()));
        while (true) {
            pcntl_signal_dispatch();
            $pid = pcntl_wait($status, \WNOHANG);
            if ($pid > 0) {
                unset($children[$pid]);
                fwrite(\STDERR, "zx host: worker $pid ended; a new one is started\n");
                $start();
                continue;
            }
            usleep(200000);
        }
    }

    /** @param resource $server */
    private static function loop($server, string $address, int $idle = 0): int
    {
        $linked = hrtime(true);
        Host::linker();
        fwrite(\STDERR, sprintf("zx host %s: linked in %.0f ms, serving on %s (pid %d)\n", Host::$config['app'] ?? '?', (hrtime(true) - $linked) / 1e6, $address, getmypid()));

        /** @var array<int, resource> $clients */
        $clients = [];
        /** @var array<int, string> $buffers */
        $buffers = [];
        $active = time();
        while (true) {
            if ($idle > 0 && $clients === [] && time() - $active >= $idle) {
                fwrite(\STDERR, sprintf("zx host %s: idle for %d s, the worker ends (pid %d)\n", Host::$config['app'] ?? '?', $idle, getmypid()));

                return 0;
            }
            $read = array_merge([$server], array_values($clients));
            $write = $except = null;
            if (@stream_select($read, $write, $except, $idle > 0 ? max(1, min(60, $idle)) : 60) === false) {
                continue;
            }
            if ($read !== []) {
                $active = time();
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
