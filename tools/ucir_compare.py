"""Run a trusted PHP probe twice against original and bound release archives.

A probe receives a directory of selected plugins as argv[1] and writes a JSON
array of observations. Use isolated test doubles for external writes. Neither
this tool nor the generated compatibility runtime is a sandbox.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from zx.ucir import convert, link, package

PROBE = r"""<?php
register_shutdown_function(static function() {
    $out=[];
    foreach(json_decode(getenv('ZX_PROBE_CLASSES'),true) as $key=>$c) {
        if (class_exists($c,false)) $out[$key]=[
            'started'=>$c::$started, 'closed'=>$c::$closed, 'steps'=>$c::$steps,
            'operations'=>$c::$operations ?? 0, 'completed'=>$c::$completed ?? 0, 'returned'=>$c::$returned, 'fallback'=>$c::$fallback
        ];
    }
    file_put_contents(getenv('ZX_PROBE_FILE'),json_encode((object)$out,JSON_THROW_ON_ERROR));
});
"""


def compare(directory, pin, probe, owners, lib):
    raw = (directory / "release.json").read_bytes()
    if package.sha(raw) != pin:
        raise ValueError("untrusted release")
    index = json.loads(raw)
    rows = {r["id"]: r for r in index["extensions"]}
    programs = {k: rows[k]["virtualized"] for k in owners}
    results = []
    for target in ("shopware", "virtualized"):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            pre = root / "bootstrap.php"
            pre.write_text(PROBE)
            stats = root / "stats.json"
            for owner in programs:
                path = "extensions/" + package.safe(owner) + "/" + target + ".zip"
                data = (directory / path).read_bytes()
                if package.sha(data) != index["files"][path]:
                    raise ValueError("changed archive")
                convert.output(root / "plugins", package.archive(data))
            env = {k: v for k, v in os.environ.items() if not k.startswith(("OPENAI_", "ZX_UCIR_"))}
            env.update(
                ZX_UCIR_LIB=str(lib.resolve()),
                ZX_UCIR_FLOWS="1",
                ZX_UCIR_CALLS="1",
                ZX_UCIR_MODULES=",".join(v["pin"] for v in programs.values()),
                ZX_PROBE_CLASSES=json.dumps({k: v["class"] for k, v in programs.items()}),
                ZX_PROBE_FILE=str(stats),
            )
            wire = subprocess.check_output(
                [
                    "php",
                    "-d",
                    "ffi.enable=true",
                    "-d",
                    f"auto_prepend_file={pre}",
                    probe.resolve(),
                    root / "plugins",
                ],
                env=env,
                cwd=root,
                timeout=120,
            )
            observations = json.loads(wire)
            if not isinstance(observations, list) or not observations:
                raise ValueError("probe must output a nonempty JSON list")
            results.append(observations)
            counts = json.loads(stats.read_bytes())
    a, b = results
    if len(a) != len(b):
        raise ValueError("different result lengths")
    diffs = [i for i, (before, after) in enumerate(zip(a, b)) if package.encode(before) != package.encode(after)]
    inactive = [
        k
        for k in programs
        if k not in counts
        or not (counts[k]["steps"] or counts[k]["returned"] or counts[k]["completed"])
        or counts[k]["started"] != counts[k]["closed"]
    ]
    return {"cases": len(a), "mismatches": diffs, "inactiveOrUnclosed": inactive, "runtime": counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--trusted-sha256", required=True)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("owners", nargs="+")
    parser.add_argument(
        "--lib",
        type=Path,
        default=link.binary().parent / ("libtranscend.dylib" if sys.platform == "darwin" else "libtranscend.so"),
    )
    args = parser.parse_args()
    result = compare(args.directory, args.trusted_sha256, args.probe, args.owners, args.lib)
    print(json.dumps(result, indent=2))
    return int(bool(result["mismatches"] or result["inactiveOrUnclosed"]))


if __name__ == "__main__":
    raise SystemExit(main())
