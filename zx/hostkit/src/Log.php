<?php declare(strict_types=1);

namespace Zx\Host;

use Psr\Log\AbstractLogger;

class Log extends AbstractLogger
{
    public function log($level, string|\Stringable $message, array $context = []): void
    {
        Host::log('[' . $level . '] ' . $message . ($context ? ' ' . json_encode($context, \JSON_PARTIAL_OUTPUT_ON_ERROR) : ''));
    }
}
