<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use League\Flysystem\DirectoryListing;
use League\Flysystem\Filesystem;
use League\Flysystem\FilesystemOperator;
use League\Flysystem\Local\LocalFilesystemAdapter;
use Zx\Host\Host;

/**
 * A private filesystem of the shop, or of the plugin in it.
 *
 * An app has no files in the shop. What a plugin keeps for itself (an archive, an export, a cache) is
 * kept here: a directory per shop under ZX_FILES, or under var/files. Put a volume there. Files the
 * shop itself serves (the public filesystem) are not this; they have no answer.
 */
class Files implements FilesystemOperator
{
    /** @var array<string, Filesystem> */
    private array $open = [];

    public function __construct(private readonly string $kind, private readonly string $prefix = '')
    {
    }

    public static function root(): string
    {
        return rtrim(getenv('ZX_FILES') ?: Host::var('files'), '/');
    }

    private function at(): Filesystem
    {
        // asked at every call: one process may work for several shops, one after the other
        $shop = preg_replace('/[^A-Za-z0-9_-]/', '_', Host::shop()->id);

        return $this->open[$shop] ??= new Filesystem(new LocalFilesystemAdapter(
            self::root() . '/' . $shop . '/' . $this->kind . ($this->prefix === '' ? '' : '/' . trim($this->prefix, '/'))
        ));
    }

    public function fileExists(string $location): bool
    {
        return $this->at()->fileExists($location);
    }

    public function directoryExists(string $location): bool
    {
        return $this->at()->directoryExists($location);
    }

    public function has(string $location): bool
    {
        return $this->at()->has($location);
    }

    public function read(string $location): string
    {
        return $this->at()->read($location);
    }

    public function readStream(string $location)
    {
        return $this->at()->readStream($location);
    }

    public function listContents(string $location, bool $deep = self::LIST_SHALLOW): DirectoryListing
    {
        return $this->at()->listContents($location, $deep);
    }

    public function lastModified(string $path): int
    {
        return $this->at()->lastModified($path);
    }

    public function fileSize(string $path): int
    {
        return $this->at()->fileSize($path);
    }

    public function mimeType(string $path): string
    {
        return $this->at()->mimeType($path);
    }

    public function visibility(string $path): string
    {
        return $this->at()->visibility($path);
    }

    public function write(string $location, string $contents, array $config = []): void
    {
        $this->at()->write($location, $contents, $config);
    }

    public function writeStream(string $location, $contents, array $config = []): void
    {
        $this->at()->writeStream($location, $contents, $config);
    }

    public function setVisibility(string $path, string $visibility): void
    {
        $this->at()->setVisibility($path, $visibility);
    }

    public function delete(string $location): void
    {
        $this->at()->delete($location);
    }

    public function deleteDirectory(string $location): void
    {
        $this->at()->deleteDirectory($location);
    }

    public function createDirectory(string $location, array $config = []): void
    {
        $this->at()->createDirectory($location, $config);
    }

    public function move(string $source, string $destination, array $config = []): void
    {
        $this->at()->move($source, $destination, $config);
    }

    public function copy(string $source, string $destination, array $config = []): void
    {
        $this->at()->copy($source, $destination, $config);
    }
}
