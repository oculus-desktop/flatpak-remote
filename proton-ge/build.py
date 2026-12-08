#!/usr/bin/env python3
"""Build com.valvesoftware.Steam.CompatibilityTool.Proton-GE, the optional Proton-GE add-on for Steam.

usage: build.py <out-dir>
Flathub's add-on is GloriousEggroll's official release, so this follows Flathub: the release URL and sha256 come from
Flathub's manifest and the user's machine downloads that file from GitHub (extra data). Nothing of it is stored here.
Writes <out-dir>/ext.oci and <out-dir>/fingerprint.
"""
import hashlib
import importlib.util
import json
import pathlib
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
EXT_ID = "com.valvesoftware.Steam.CompatibilityTool.Proton-GE"
APP_REF = "app/com.valvesoftware.Steam/x86_64/stable"
UPSTREAM = f"https://raw.githubusercontent.com/flathub/{EXT_ID}/master/"
RELEASES = "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


codecs = _load(ROOT / "extra-codecs" / "make-extra-codecs.py", "make_extra_codecs")
retarget = _load(ROOT / "scripts" / "retarget-manifest.py", "retarget_manifest")


def release_source(manifest):
    """(url, sha256) of the release Flathub's manifest builds."""
    for module in manifest.get("modules", []):
        for src in module.get("sources", []):
            if isinstance(src, dict) and str(src.get("url", "")).startswith(RELEASES) and src.get("sha256"):
                return src["url"], src["sha256"]
    raise SystemExit("Flathub's manifest no longer has a Proton-GE release source")


def appstream(metainfo_text):
    """Flathub's add-on metadata, as an AppStream catalog entry for Oculus Software."""
    component = ET.fromstring(metainfo_text.encode())
    summary = component.find("summary")
    if summary is not None:
        summary.text = "GloriousEggroll's community build of Proton"
    bundle = ET.SubElement(component, "bundle", {"type": "flatpak"})
    bundle.text = f"runtime/{EXT_ID}/x86_64/stable"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<components version="0.8" origin="flatpak">\n'
            + ET.tostring(component, encoding="unicode") + "\n</components>\n")


def fetch(name, read=None):
    """A file of Flathub's repository. The repository uses symbolic links, which are served as the target's name."""
    def download(path):
        with urllib.request.urlopen(UPSTREAM + path, timeout=60) as response:
            return response.read().decode()
    read = read or download
    text = read(name)
    target = text.strip()
    if "\n" not in target and "/" not in target and target.endswith((".yml", ".xml")):
        text = read(target)
    return text


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = pathlib.Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    url, sha256 = release_source(yaml.safe_load(fetch(f"{EXT_ID}.yml")))
    metainfo = fetch(f"{EXT_ID}.metainfo.xml")
    source = {"file": "proton-ge.tar.gz", "url": url, "sha256": sha256, "size": retarget.download_size(url)}
    cfg = codecs.load_config()
    with tempfile.TemporaryDirectory() as tmp:
        codecs.build_extra_data(cfg, EXT_ID, "stable", [source], HERE / "apply_extra", out / "ext.oci", tmp,
                                "oculus proton-ge add-on", extension_of=APP_REF, appdata=appstream(metainfo),
                                # Steam looks for this at the top of the add-on; it points on into extra/ (apply_extra)
                                links={"compatibilitytool.vdf": "extra/compatibilitytool.vdf"})
    h = hashlib.sha256(json.dumps(source, sort_keys=True).encode())
    for path in (HERE / "apply_extra", HERE / "build.py", ROOT / "config.env"):
        h.update(path.read_bytes())
    (out / "fingerprint").write_text(h.hexdigest()[:16] + "\n")
    print(f"built {EXT_ID} from {url}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
