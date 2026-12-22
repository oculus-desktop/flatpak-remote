#!/usr/bin/env python3
"""Whether Epic's Easy Anti-Cheat setup program is still the one that apps/overlays/com.epicgames.launcher pins.

Epic serves it from an unversioned URL and changes it now and then. The overlay carries its url, size and sha256 as extra data and
the signed policy carries the sha256 too, so a changed file makes the download fail on a fresh install until both are bumped (and the
policy is reviewed again, README "Apps with host services"). This says so before anyone is hit by it: exit 0 when the file is the
pinned one, 1 when it changed (and prints the new size and sha256), 2 when it could not be fetched.

    check-eac-installer.py [--url URL]
"""
import hashlib
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "apps" / "overlays" / "com.epicgames.launcher"
URL = "https://modules-cdn.eac-prod.on.epicgames.com/service/linux_x64/easyanticheat_eos_setup"


def pinned():
    policy = (OVERLAY / "oculus-service" / "policy.ini").read_text()
    return re.search(r"(?m)^Arguments=install;([0-9a-f]{64});", policy).group(1)


def main(argv):
    url = argv[1] if len(argv) == 3 and argv[0] == "--url" else URL
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    except OSError as error:
        print(f"could not fetch {url}: {error}", file=sys.stderr)
        return 2
    actual = hashlib.sha256(data).hexdigest()
    if actual == pinned():
        print(f"unchanged: {len(data)} bytes, sha256 {actual}")
        return 0
    print(f"CHANGED: {len(data)} bytes, sha256 {actual}\npinned:  {pinned()}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
