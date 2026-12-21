#!/usr/bin/env python3
"""Build com.oculusdesktop.Gaming.Proton-GE, the GloriousEggroll Proton that Steam, Lutris, openbnet and Nexus share.

usage: build.py <out-dir>
Follows GloriousEggroll's latest release. The release is downloaded here only to check it against its published sha512 and
to record its sha256 and size; the user's machine downloads the same file from GitHub (extra data). Nothing of it is stored.
Writes <out-dir>/ext.oci and <out-dir>/fingerprint. GH_TOKEN, when set, is sent to the GitHub API (not to downloads).
"""
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
EXT_ID = "com.oculusdesktop.Gaming.Proton-GE"
BRANCH = "stable"
REPO = "GloriousEggroll/proton-ge-custom"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


codecs = _load(ROOT / "extra-codecs" / "make-extra-codecs.py", "make_extra_codecs")


def latest_release():
    request = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json"})
    if os.environ.get("GH_TOKEN"):
        request.add_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def release_assets(release):
    """(tag, tarball URL, sha512sum URL) of the x86_64 build. Older releases named it without the architecture."""
    tag = release.get("tag_name", "")
    if release.get("prerelease") or not re.fullmatch(r"GE-Proton[0-9]+-[0-9]+", tag):
        raise SystemExit(f"not a GE-Proton release: {tag!r}")
    urls = {a["name"]: a["browser_download_url"] for a in release.get("assets", [])}
    for stem in (f"{tag}-x86_64", tag):
        tarball, checksum = urls.get(f"{stem}.tar.gz"), urls.get(f"{stem}.sha512sum")
        if tarball and checksum and tarball.startswith(DOWNLOADS) and checksum.startswith(DOWNLOADS):
            return tag, tarball, checksum
    raise SystemExit(f"{tag} has no x86_64 tarball with a checksum")


def measure(url, sha512):
    """(sha256, size) of the file at url, after checking it against its published sha512."""
    want, got, size = hashlib.sha512(), hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=300) as response:
        while chunk := response.read(1 << 20):
            want.update(chunk)
            got.update(chunk)
            size += len(chunk)
    if want.hexdigest() != sha512:
        raise SystemExit(f"{url} does not match its published sha512")
    return got.hexdigest(), size


def published_sha512(url):
    with urllib.request.urlopen(url, timeout=60) as response:
        words = response.read().decode().split()
    if not words or not re.fullmatch(r"[0-9a-f]{128}", words[0]):
        raise SystemExit(f"{url} holds no sha512")
    return words[0]


def appstream(tag, date):
    """The add-on's AppStream catalog entry for Oculus Software, with the release it installs."""
    component = ET.parse(HERE / f"{EXT_ID}.metainfo.xml").getroot()
    releases = ET.SubElement(component, "releases")
    ET.SubElement(releases, "release", {"version": tag.removeprefix("GE-Proton"), "date": date})
    bundle = ET.SubElement(component, "bundle", {"type": "flatpak"})
    bundle.text = f"runtime/{EXT_ID}/x86_64/{BRANCH}"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<components version="0.8" origin="flatpak">\n'
            + ET.tostring(component, encoding="unicode") + "\n</components>\n")


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = pathlib.Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    release = latest_release()
    tag, url, checksum = release_assets(release)
    sha256, size = measure(url, published_sha512(checksum))
    source = {"file": "proton-ge.tar.gz", "url": url, "sha256": sha256, "size": size}
    cfg = codecs.load_config()
    platform = f"runtime/com.oculusdesktop.Platform/{cfg['ARCH']}/{cfg['OS_VERSION']}"
    with tempfile.TemporaryDirectory() as tmp:
        # An extension of the Platform, not of one app: it must install on a computer without Steam
        codecs.build_extra_data(cfg, EXT_ID, BRANCH, [source], HERE / "apply_extra", out / "ext.oci", tmp,
                                "oculus proton-ge", extension_of=platform,
                                appdata=appstream(tag, release["published_at"][:10]),
                                # Steam looks for this at the top of the extension; it points on into extra/ (apply_extra)
                                links={"compatibilitytool.vdf": "extra/compatibilitytool.vdf"},
                                # for launchers that start games with umu
                                scripts={"oculus-tool": HERE / "oculus-tool"})
    h = hashlib.sha256(json.dumps(source, sort_keys=True).encode())
    for path in (HERE / "apply_extra", HERE / "oculus-tool", HERE / "build.py", HERE / f"{EXT_ID}.metainfo.xml", ROOT / "config.env"):
        h.update(path.read_bytes())
    (out / "fingerprint").write_text(h.hexdigest()[:16] + "\n")
    print(f"built {EXT_ID} from {url}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
