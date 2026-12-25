#!/usr/bin/env python3
"""Write every store path this machine built into a Nix binary cache directory.

For darwin-build.yml: scripts/export-built-paths.py <directory>

The cache is written by hand because `nix copy` refuses a path whose references
are not in the same cache, and those are the gigabytes that cache.nixos.org
already serves. Nix checks each NarHash when it reads a path back.
"""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def main() -> None:
    out = Path(sys.argv[1])
    (out / "nar").mkdir(parents=True, exist_ok=True)

    listing = subprocess.run(
        ["nix", "path-info", "--all", "--json", "--json-format", "1"],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout

    # "ultimate" marks a path built here rather than downloaded from another
    # cache. That includes archives a build fetched by hash: the npm tools refer
    # to theirs, and Nix rebuilds a cached package when anything it refers to is
    # missing.
    built = {path: info for path, info in json.loads(listing).items() if info["ultimate"]}

    def export(path: str) -> None:
        info = built[path]
        store_hash = Path(path).name.split("-", 1)[0]
        nar = f"nar/{store_hash}.nar"
        with open(out / nar, "wb") as archive:
            subprocess.run(["nix", "store", "dump-path", path], check=True, stdout=archive)
        # Uncompressed, because actions/cache compresses the whole directory.
        (out / f"{store_hash}.narinfo").write_text(
            f"StorePath: {path}\n"
            f"URL: {nar}\n"
            "Compression: none\n"
            f"NarHash: {info['narHash']}\n"
            f"NarSize: {info['narSize']}\n"
            f"References: {' '.join(Path(ref).name for ref in info['references'])}\n"
        )

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        list(pool.map(export, built))

    size = sum(info["narSize"] for info in built.values())
    print(f"Exported {len(built)} store paths, {size / 1e9:.1f} GB before compression.")


if __name__ == "__main__":
    main()
