<?php declare(strict_types=1);

// php zx/hostkit/tests/parts.php: the shared part store (PartStore) on its own, in a scratch directory.

require __DIR__ . '/../src/Host.php';
require __DIR__ . '/../src/Http/PartStore.php';

use Zx\Host\Http\PartStore;

$ok = 0;
$check = static function (bool $cond, string $what) use (&$ok): void {
    if (!$cond) {
        fwrite(\STDERR, "FAIL $what\n");
        exit(1);
    }
    ++$ok;
};

$dir = sys_get_temp_dir() . '/zx-parts-test-' . getmypid();
putenv('APP_SECRET=one');
$tree = ['o' => 'Cart', 'p' => ['price' => 1.0, 'items' => [], 'name' => 'ä/ü', 'n' => null]];
$hash = sha1((string) json_encode($tree));

$a = new PartStore($dir);
$check($a->shared(), 'a directory store is shared');
$check($a->get($hash) === null, 'nothing before it was put');
$a->put($hash, $tree);
$b = new PartStore($dir); // another worker
$check($b->get($hash) === $tree, 'another worker reads the same tree, types kept (1.0 stays a float)');
$check(\is_float($b->get($hash)['p']['price']), 'a float stays a float');
$check($b->get('../../etc/passwd') === null && $b->get(str_repeat('z', 40)) === null, 'only a sha1 is a key');

$file = $dir . '/' . substr($hash, 0, 2) . '/' . $hash . '.part';
$raw = (string) file_get_contents($file);
file_put_contents($file, substr($raw, 0, -1) . 'X');
$check((new PartStore($dir))->get($hash) === null, 'a changed entry is refused');
file_put_contents($file, $raw);

putenv('APP_SECRET=two');
$check((new PartStore($dir))->get($hash) === null, 'an entry sealed with another secret is refused');
putenv('APP_SECRET=one');

$off = new PartStore('off');
$off->put($hash, $tree);
$check(!$off->shared() && $off->get($hash) === null, 'off keeps nothing');

touch($file, time() - 7200);
$check((new PartStore($dir))->sweep() === 1 && !is_file($file), 'an old entry is swept');

array_map('rmdir', glob($dir . '/*') ?: []);
@rmdir($dir);
echo "$ok ok\n";
