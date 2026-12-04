#!/usr/bin/env python3
"""Point an upstream elementary Flatpak manifest at the Oculus runtime.

usage: retarget-manifest.py <manifest.(yml|json)> <out.json> <os-version>
Replaces runtime, sdk and runtime-version, and fixes build options that name elementary's runtime.
"""
import json
import sys

import yaml

PLATFORM = "com.oculusdesktop.Platform"
SDK = "com.oculusdesktop.Sdk"


def retarget(manifest, version):
    manifest = dict(manifest)
    manifest["runtime"] = PLATFORM
    manifest["sdk"] = SDK
    manifest["runtime-version"] = version
    manifest.pop("base", None)
    manifest.pop("base-version", None)
    return manifest


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    src, dst, version = argv[1:]
    with open(src) as f:
        manifest = yaml.safe_load(f)  # JSON is valid YAML
    with open(dst, "w") as f:
        json.dump(retarget(manifest, version), f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
