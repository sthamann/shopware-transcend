<?php declare(strict_types=1);

require dirname(__DIR__) . '/runtime/boot.php';

Zx\Host\Http\Kernel::serve();
