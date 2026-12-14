#!/usr/bin/env php
<?php declare(strict_types=1);
// Operator-owned reference service. Only a fixed, reviewed document example is loaded.
require __DIR__.'/Documents/storage.php';
function price_per_page(int $pages): int {
    return 2 * $pages;
}
$request = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
if ($request['operation'] !== 'read' || $request['action'] !== 'storage_cost'
    || $request['tenant'] !== 'demo' || $request['subject'] !== 'editor'
    || !is_int($request['input']['pages'])) exit(2);
echo json_encode(['value'=>storageCost($request['input']['pages'])], JSON_THROW_ON_ERROR);
