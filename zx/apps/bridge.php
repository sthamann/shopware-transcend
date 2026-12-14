<?php declare(strict_types=1);
// Only the built-in adapter code is staged. No PHP from the extension is evaluated.
require $argv[1].'/Dispatcher.php';
require $argv[1].'/Client.php';
$input = json_decode(stream_get_contents(STDIN), false, flags: JSON_THROW_ON_ERROR);
putenv('ZX_UCIR_GRANTS='.base64_decode($input->grants, true));
$client = new Zx\Application\Client(new Zx\Application\Dispatcher());
try {
    $out = $client->decide(array_map(fn ($item) => (array)$item, $input->cart->items), ['fields'=>$input->fields]);
    $reply = ['accepted'=>true, 'fees'=>$out['proposals'], 'fields'=>(object)$out['order_fields']];
} catch (RuntimeException $error) {
    $reply = ['accepted'=>false, 'reason'=>$error->getMessage()];
}
echo json_encode($reply, JSON_THROW_ON_ERROR), PHP_EOL;
