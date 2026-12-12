<?php declare(strict_types=1);
// php -d ffi.enable=1 tools/ucir_transaction_bench.php LIB APPLICATION PIN TRANSACTION
// Measures PHP serialization, FFI and the entire Rust transaction with recorded host replies.
if ($argc !== 5) throw new InvalidArgumentException('Expected library, image, SHA256 and transaction');
$ffi = FFI::cdef('char *transcend_dispatch_pinned(const char *,const char *,const char *); void transcend_free(char *);', realpath($argv[1]));
$image = file_get_contents($argv[2]);
$pin = $argv[3];
if (!hash_equals(hash('sha256', $image), $pin)) throw new RuntimeException('Wrong image pin');
$tx = json_decode(file_get_contents($argv[4]), false, flags: JSON_THROW_ON_ERROR);
$samples = [];
$expected = null;
for ($i=0; $i<2100; ++$i) {
    $start = hrtime(true);
    $p = $ffi->transcend_dispatch_pinned($pin, $image, json_encode($tx, JSON_THROW_ON_ERROR | JSON_PRESERVE_ZERO_FRACTION));
    if ($p === null || FFI::isNull($p)) throw new RuntimeException('No result');
    try {
        $raw = FFI::string($p);
        $reply = json_decode($raw, false, flags: JSON_THROW_ON_ERROR);
    } finally {
        $ffi->transcend_free($p);
    }
    $elapsed = hrtime(true) - $start;
    $expected ??= $raw;
    if ($reply->status !== 'committed' || $raw !== $expected) throw new RuntimeException('Incomplete or unstable transaction');
    if ($i >= 100) $samples[] = $elapsed;
}
sort($samples);
echo json_encode([
    'pin'=>$pin, 'unit'=>'ns', 'n'=>count($samples), 'steps'=>count($tx->steps),
    'calls'=>$reply->calls,'trace'=>count($reply->trace),'effects'=>count($reply->effects),
    'p50'=>$samples[999], 'p95'=>$samples[1899], 'p99'=>$samples[1979]
], JSON_THROW_ON_ERROR).PHP_EOL;
