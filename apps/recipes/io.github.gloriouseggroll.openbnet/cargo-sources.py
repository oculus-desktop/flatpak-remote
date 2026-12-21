#!/usr/bin/env python3
"""Write flatpak-builder sources that vendor the crates of a Cargo.lock, for an offline build with CARGO_HOME=<module>/cargo.

usage: cargo-sources.py <Cargo.lock> <cargo-sources.json>
Every crate must come from crates.io with a checksum; anything else (a git dependency) fails, to be looked at.
"""
import json
import pathlib
import sys
import tomllib

REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"
CONFIG = """[source.crates-io]
replace-with = "vendored-sources"

[source.vendored-sources]
directory = "cargo/vendor"
"""


def sources(lock):
    out = []
    for package in lock["package"]:
        source = package.get("source")
        if source is None:  # a member of the workspace, or patched from its tree
            continue
        name, version, sha256 = package["name"], package["version"], package.get("checksum")
        if source != REGISTRY or not sha256:
            raise SystemExit(f"{name} {version} does not come from crates.io: {source}")
        dest = f"cargo/vendor/{name}-{version}"
        out.append({"type": "archive", "archive-type": "tar-gzip", "sha256": sha256, "dest": dest,
                    "url": f"https://static.crates.io/crates/{name}/{name}-{version}.crate"})
        out.append({"type": "inline", "contents": json.dumps({"package": sha256, "files": {}}), "dest": dest,
                    "dest-filename": ".cargo-checksum.json"})
    out.append({"type": "inline", "contents": CONFIG, "dest": "cargo", "dest-filename": "config.toml"})
    return out


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    lock = tomllib.loads(pathlib.Path(argv[1]).read_text())
    pathlib.Path(argv[2]).write_text(json.dumps(sources(lock), indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
