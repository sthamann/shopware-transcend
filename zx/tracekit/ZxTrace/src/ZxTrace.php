<?php declare(strict_types=1);

namespace Zx\Trace;

use Shopware\Core\Framework\Plugin;
use Symfony\Component\DependencyInjection\Compiler\PassConfig;
use Symfony\Component\DependencyInjection\ContainerBuilder;
use Zx\Trace\DependencyInjection\TracePass;

/**
 * Records, for the plugins named in ZX_TRACE_NAMESPACES (comma separated PHP namespaces), what each of their
 * listeners and cart processors does when the shop runs: entities searched and written (with the fields
 * the criteria name), configuration keys read and written, line items added to and removed from the cart.
 * One JSON object per call in var/log/zx-trace.jsonl. `zx logic <plugin> --trace <file>` compares it with
 * what the code says.
 *
 * For a reference shop only: every listener of a traced plugin is wrapped, and every configuration read
 * of the shop goes through one more call.
 */
class ZxTrace extends Plugin
{
    public function build(ContainerBuilder $container): void
    {
        parent::build($container);
        $container->addCompilerPass(new TracePass(), PassConfig::TYPE_BEFORE_OPTIMIZATION, 1000);
    }
}
