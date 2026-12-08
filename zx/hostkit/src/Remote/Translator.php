<?php declare(strict_types=1);

namespace Zx\Host\Remote;

use Symfony\Contracts\Translation\LocaleAwareInterface;
use Symfony\Contracts\Translation\TranslatorInterface;

/**
 * The snippets are in the shop. A translation returns its key and remembers the parameters; where the
 * text reaches the customer (a flash message), the shop translates the key.
 */
class Translator implements TranslatorInterface, LocaleAwareInterface
{
    /** @var array<string, array<string, mixed>> */
    public array $used = [];

    private string $locale = 'en-GB';

    public function trans(string $id, array $parameters = [], ?string $domain = null, ?string $locale = null): string
    {
        $this->used[$id] = $parameters;

        return $id;
    }

    public function getLocale(): string
    {
        return $this->locale;
    }

    public function setLocale(string $locale): void
    {
        $this->locale = $locale;
    }
}
