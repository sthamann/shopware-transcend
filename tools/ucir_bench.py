"""Benchmark warm PHP -> native Rust -> PHP calls with a pinned plan. No Shopware or DB."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zx.ucir import link, package

PHP = r"""
require $argv[1];
$c = new Zx\Portable\Client;
$items = [['id'=>'p1','gross'=>5500,'net'=>4622,'qty'=>1,'topseller'=>false]];
$t=[];
for ($i=0;$i<2100;$i++) {
    $start=hrtime(true);
    $res=$c->decide($items);
    $ns=hrtime(true)-$start;
    if(count($res['proposals']) !== 1) throw new Exception('invalid proposals');
    if($i>=100)$t[]=$ns;
}
sort($t);
echo json_encode(['p50'=>$t[999],'p95'=>$t[1899],'p99'=>$t[1979]]);
"""


def main():
    lib = link.binary().with_name("libtranscend." + ("dylib" if sys.platform == "darwin" else "so"))
    with tempfile.TemporaryDirectory() as work:
        plugin = Path(work)
        (plugin / "Resources").mkdir()
        client = link.HERE / "adapter/src/Client.php"
        (plugin / "Client.php").write_bytes(client.read_bytes())
        for size in (1, 10, 50, 100):
            rules = [
                {
                    "id": f"fee{i}",
                    "owner": f"package{i}",
                    "when": [["net", "lt", 5000 if i == 0 else 4000]],
                    "emit": {"op": "fee", "net": 495, "purpose": "subtotal", "label": "Fee", "tax": "goods"},
                }
                for i in range(size)
            ]
            raw = package.encode(
                {
                    "schema": "transcend.plan/1",
                    "currency": "EUR",
                    "tenant": "lab",
                    "policy": "review",
                    "rules": rules,
                }
            )
            (plugin / "Resources/plan.json").write_bytes(raw)
            env = dict(os.environ, ZX_UCIR_LIB=str(lib), ZX_UCIR_PLAN=package.sha(raw))
            result = subprocess.check_output(
                ["php", "-d", "ffi.enable=true", "-r", PHP, plugin / "Client.php"], env=env
            )
            print(json.dumps({"rules": size, "matched": 1, "n": 2000, "unit": "ns", **json.loads(result)}))


if __name__ == "__main__":
    main()
