<?php declare(strict_types=1);

namespace Zx\Bus\Command;

use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputArgument;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;
use Zx\Bus\Registry;

#[AsCommand(name: 'zx:bus:register', description: 'Register the bus hooks of an app (<Name>.bus.json, written by zx host)')]
final class RegisterCommand extends Command
{
    public function __construct(private readonly string $projectDir)
    {
        parent::__construct();
    }

    protected function configure(): void
    {
        $this->addArgument('file', InputArgument::REQUIRED);
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        $bundle = json_decode((string) file_get_contents((string) $input->getArgument('file')), true);
        if (!\is_array($bundle) || !isset($bundle['app'], $bundle['url'])) {
            $output->writeln('<error>Not a bus registration: it needs app, url and hooks.</error>');

            return 1;
        }
        Registry::register(Registry::file($this->projectDir), $bundle);
        foreach ((array) ($bundle['hooks'] ?? []) as $hook) {
            $output->writeln(sprintf('  %s  %s  priority %d  fail-%s', $hook['hook'] ?? '?', $hook['service'] ?? '?', $hook['priority'] ?? 0, $hook['failure'] ?? 'closed'));
        }
        $output->writeln('Registered for ' . $bundle['app'] . '. The container is rebuilt on the next request (or: bin/console cache:clear).');

        return 0;
    }
}
