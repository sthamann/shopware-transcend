<?php
// One-off import script kept from an older version. Outside the autoload root.
$rows = unserialize(file_get_contents($argv[1]));
foreach ($rows as $row) {
    echo $row['name'], "\n";
}
