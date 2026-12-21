#!/usr/bin/env python3
"""Find umu-launcher's latest release.

usage: resolve.py <out-dir>
Writes <out-dir>/lock.json ({"tag", "url", "sha256"} of the release's zipapp) and <out-dir>/hash (its identity).
GH_TOKEN, when set, is sent to the GitHub API.
"""
import hashlib
import json
import os
import pathlib
import re
import sys
import urllib.request

REPO = "Open-Wine-Components/umu-launcher"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"


def zipapp(release):
    """The lock of a release: its zipapp, with the sha256 GitHub records for the asset."""
    tag = release.get("tag_name", "")
    if release.get("prerelease") or not re.fullmatch(r"[0-9]+(\.[0-9]+)+", tag):
        raise SystemExit(f"not a umu release: {tag!r}")
    for asset in release.get("assets", []):
        if asset["name"] == f"umu-launcher-{tag}-zipapp.tar":
            digest = asset.get("digest") or ""
            url = asset["browser_download_url"]
            if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) and url.startswith(DOWNLOADS):
                return {"tag": tag, "url": url, "sha256": digest.removeprefix("sha256:")}
    raise SystemExit(f"umu {tag} has no zipapp with a sha256")


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = pathlib.Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GH_TOKEN"):
        request.add_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
    with urllib.request.urlopen(request, timeout=60) as response:
        lock = zipapp(json.load(response))
    text = json.dumps(lock, sort_keys=True)
    (out / "lock.json").write_text(text + "\n")
    (out / "hash").write_text(hashlib.sha256(text.encode()).hexdigest()[:16] + "\n")
    print(f"umu {lock['tag']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
