<?php declare(strict_types=1);

namespace Zx\Application;

/** The shop supplies review policy and data. A guest receives neither a callable nor an object handle. */
final class Dispatcher
{
    private readonly string $image;
    private readonly string $pin;
    private readonly string $tenant;
    private readonly array $topics;
    private readonly array $policy;
    private readonly array $providers;
    private ?\FFI $ffi = null;

    public function __construct()
    {
        $this->image = file_get_contents(__DIR__.'/Resources/application.json');
        $this->pin = hash('sha256', $this->image);
        $info = json_decode(file_get_contents(__DIR__.'/Resources/manifest.json'), true, flags: JSON_THROW_ON_ERROR);
        $this->tenant = $info['tenant'];
        $this->topics = $info['topics'];
        $this->providers = $info['providers'] ?? [];
        $this->policy = json_decode(getenv('ZX_UCIR_GRANTS') ?: '{}', true, flags: JSON_THROW_ON_ERROR);
        if (!hash_equals($this->pin, $info['pin'])) throw new \RuntimeException('Application revision mismatch');
    }

    public function owners(string $topic): array
    {
        return array_values(array_filter($this->topics[$topic] ?? [], fn ($id) =>
            in_array($topic, $this->policy[$id]['events'] ?? [], true)));
    }

    public function grant(string $owner): array
    {
        return $this->policy[$owner] ?? [];
    }

    /** The optional resolver is trusted host code. Supply read-only responses or a recorded transcript.
     * This method never sends requests to a target selected by the extension. */
    public function event(string $topic, array $payload, ?callable $resolve = null, ?object $state = null): object
    {
        $owners = $this->owners($topic);
        if (!$owners) throw new \RuntimeException('Application event not granted');
        foreach ($this->providers as $id) {
            if (in_array($topic, $this->policy[$id]['events'] ?? [], true) && !in_array($id, $owners, true)) {
                $owners[] = $id;
            }
        }
        $config = [];
        foreach ($owners as $id) $config[$id] = (object) ($this->policy[$id]['config'] ?? []);
        $now = new \DateTimeImmutable('now', new \DateTimeZone('UTC'));
        $frame = ['tenant'=>$this->tenant, 'active'=>$owners, 'config'=>(object)$config,
            'today'=>$now->format('Y-m-d'), 'now'=>$now->format('c'),
            'steps'=>[['event'=>$topic, 'payload'=>(object)$payload]], 'answers'=>[], 'state'=>$state ?? (object)[]];
        for ($i=0; $i<=64; ++$i) {
            $result = $this->dispatch($frame);
            if ($result->status !== 'import' || $resolve === null) return $result;
            if ($i === 64) break;
            $call = $result->call;
            try {
                $frame['answers'][] = ['call'=>$call, 'result'=>$resolve($call)];
            } catch (\DomainException $e) {
                $frame['answers'][] = ['call'=>$call, 'error'=>['type'=>'DomainException', 'parents'=>['Exception'], 'message'=>$e->getMessage()]];
            }
        }
        throw new \RuntimeException('Host response limit');
    }

    private function dispatch(array $frame): object
    {
        $library = getenv('ZX_UCIR_LIB');
        if (getenv('ZX_UCIR_APPLICATION') !== $this->pin || !$library || !str_starts_with($library, '/')) {
            throw new \RuntimeException('Missing application pin or Rust library');
        }
        $this->ffi ??= \FFI::cdef('char *transcend_dispatch_pinned(const char *,const char *,const char *); void transcend_free(char *);', $library);
        $pointer = $this->ffi->transcend_dispatch_pinned($this->pin, $this->image,
            json_encode($frame, JSON_THROW_ON_ERROR | JSON_PRESERVE_ZERO_FRACTION));
        if ($pointer === null || \FFI::isNull($pointer)) throw new \RuntimeException('Application rejected');
        try {
            return json_decode(\FFI::string($pointer), false, flags: JSON_THROW_ON_ERROR);
        } finally {
            $this->ffi->transcend_free($pointer);
        }
    }
}
