#!/usr/bin/env python3
"""Generate the Flatpak OCI remote index (index/static) from the images in the registry.

usage: gen-index.py <out-dir>
Reads every image name from apps/apps.yml, the apps recorded as built in state/versions.json (this is where the
third-party apps live), the runtime, and runtime/mirrored-extensions.txt, inspects
each with skopeo, and writes <out-dir>/index/static in the format the Flatpak client expects
(the same shape Fedora's registry serves). Also writes oculus.flatpakrepo, and copies state/signatures to
<out-dir>/sigs. When signing/enforce exists the remote file makes clients check signatures, and an image whose
newest build isn't signed yet keeps its previously published entry.
"""
import base64
import json
import pathlib
import shutil
import subprocess
import sys
import urllib.request
from xml.etree import ElementTree

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_config():
    cfg = {}
    for line in (ROOT / "config.env").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            cfg[key] = value
    return cfg


def skopeo_inspect(ref, raw=False):
    cmd = ["skopeo", "inspect"] + (["--raw"] if raw else []) + [f"docker://{ref}"]
    return json.loads(subprocess.run(cmd, check=True, capture_output=True, text=True).stdout)


def nvidia_gl_image(version, bits=64):
    """Registry image holding org.fedoraproject.Platform.GL(32).nvidia-<version with dashes> (see nvidia-gl/build.sh)."""
    return ("nvidia-gl-" if bits == 64 else "nvidia-gl32-") + version.replace(".", "-")


def image_names(cfg):
    # The 32-bit userspace extension (compat-i386/)
    names = ["com.oculusdesktop.Platform", "com.oculusdesktop.Sdk", "com.oculusdesktop.Platform.Compat.i386"]
    for app in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]:
        names.append(app["id"])
    state_file = ROOT / "state" / "versions.json"
    if state_file.exists():
        names += json.loads(state_file.read_text()).get("apps", {})
    for line in (ROOT / "runtime" / "mirrored-extensions.txt").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            names.append(f"fedora-f{cfg['FEDORA_RELEASE']}-{line}")
    # NVIDIA GL extensions, one per host driver version (nvidia-gl/, state/nvidia-gl.json)
    nvidia_state = ROOT / "state" / "nvidia-gl.json"
    if nvidia_state.exists():
        for version in json.loads(nvidia_state.read_text()).get("versions", []):
            names += [nvidia_gl_image(version), nvidia_gl_image(version, bits=32)]
    # Opt-in Extra Codecs: the stub app Oculus Software lists and its extra-data extension (extra-codecs/, published when built)
    names += ["com.oculusdesktop.ExtraCodecs", "extra-codecs-ext", "extra-codecs-i386-ext", "openh264-i386-ext"]
    # The Android images of com.oculusdesktop.Android (android-images/, published when built)
    names += [f"com.oculusdesktop.Android.Images.{variant}" for variant in ("Vanilla", "Gapps", "Vendor")]
    names.append("com.oculusdesktop.Android.Nvidia")
    # Fedora's Firefox and Chromium on the Oculus runtime (apps/fedora-apps.txt, .github/workflows/fedora-apps.yml; published when built)
    for line in (ROOT / "apps" / "fedora-apps.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            names.append(line.split()[1])
    # The Wine, Mono, VLC, GTK 2, Qt 6, CEF and Java extensions that apps declare under add-extensions (published when built).
    names += [f"com.oculusdesktop.Platform.{name}" for name in ("Wine", "Mono", "Vlc", "Gtk2", "Qt6", "Cef")]
    names += [f"com.oculusdesktop.Sdk.Extension.{name}" for name in ("qt6", "cef")]
    names += [f"com.oculusdesktop.Platform.{kind}{n}" for kind in ("Jre", "Jdk") for n in (8, 17, 21, 25)]
    # The Proton-GE and umu that the game launchers share (proton-ge/, umu/; published when built). proton-ge-ext is the
    # last image of the Steam-only add-on, listed so installs of it are moved across (apps/superseded.yml)
    names += ["com.oculusdesktop.Gaming.Proton-GE", "com.oculusdesktop.Gaming.Umu", "proton-ge-ext"]
    # The last image of elementary's Mail under its own ID, listed so installs of it are moved across (apps/superseded.yml)
    names.append("io.elementary.mail")
    # Apps in excluded.yml are delisted even though their images are still in the registry
    excluded = yaml.safe_load((ROOT / "apps" / "excluded.yml").read_text()).get("excluded") or []
    gone = {n.lower() for n in excluded}
    names = [n for n in names if n.lower() not in gone]
    # The Oculus runtime, SDK and Extra Codecs first; apps now share the com.oculusdesktop. prefix, so they sort with the rest
    first = {"com.oculusdesktop.extracodecs", "com.oculusdesktop.platform", "com.oculusdesktop.sdk"}
    return sorted({n.lower() for n in names}, key=lambda n: (n not in first, n))


def is_signed(repo, digest):
    return (ROOT / "state" / "signatures" / (repo + "@" + digest.replace(":", "="))).is_dir()


def published_index(cfg):
    """The entries clients see now, by name."""
    try:
        with urllib.request.urlopen(f"{cfg['PAGES_URL']}/index/static", timeout=60) as response:
            return {entry["Name"]: entry for entry in json.load(response)["Results"]}
    except (OSError, ValueError, KeyError) as e:
        print(f"warning: can't read the published index: {e}", file=sys.stderr)
        return {}


def signed_entries(results, previous, signed=is_signed):
    """Replace each unsigned entry with the published one if that is signed, so a publish in progress never makes
    an app uninstallable. An app with no signed build at all is left out."""
    out = []
    for entry in results:
        name = entry["Name"]
        if all(signed(name, i["Digest"]) for i in entry["Images"]):
            out.append(entry)
            continue
        old = previous.get(name)
        if old and all(signed(name, i["Digest"]) for i in old["Images"]):
            print(f"warning: {name} isn't signed yet, keeping the published build", file=sys.stderr)
            out.append(old)
        else:
            print(f"warning: leaving out {name}: no signed build", file=sys.stderr)
    return out


def variant_label(text):
    """A commit metadata label of an OCI index: base64 of a serialized GVariant of type v holding a string."""
    return base64.b64encode(text.encode() + b"\0\0s").decode()


# Ends the end-of-life message of a rename whose saved data stays behind; Oculus Software looks for it
KEEP_DATA_MARK = "(saved data is not carried over)"


def mark_superseded(results, superseded):
    """Mark the old entry of each renamed app or extension end-of-life with a rebase to the new one, which makes clients offer the
    move. An old app whose replacement isn't in the index is left as it is."""
    refs = {}
    for entry in results:
        for image in entry["Images"]:
            # Apps, and extensions that were renamed (Proton-GE)
            parts = image["Labels"]["org.flatpak.ref"].split("/")
            refs[(parts[1], image["Architecture"])] = image
    for old, new in superseded.items():
        moves_data = True
        if isinstance(new, dict):
            new, moves_data = new["to"], new.get("data", True)
        message = f"{old} has been renamed to {new}"
        if not moves_data:
            message += " " + KEEP_DATA_MARK
        for (app_id, arch), image in refs.items():
            target = refs.get((new, arch))
            if app_id != old or not target:
                continue
            # A copy: the entry may be the published one, and the labels are shared with it
            image["Labels"] = image["Labels"] | {
                "org.flatpak.commit-metadata.ostree.endoflife": variant_label(message),
                "org.flatpak.commit-metadata.ostree.endoflife-rebase": variant_label(target["Labels"]["org.flatpak.ref"]),
            }


def unlisted_replacements(results, superseded):
    """(new, old) pairs where an app's AppStream says it replaces another one we publish, not in apps/superseded.yml."""
    appdata = {}
    for entry in results:
        for image in entry["Images"]:
            parts = image["Labels"]["org.flatpak.ref"].split("/")
            if parts[0] == "app":
                appdata[parts[1]] = image["Labels"].get("org.freedesktop.appstream.appdata", "")
    found = set()
    for app_id, xml in appdata.items():
        try:
            replaced = [e.text for e in ElementTree.fromstring(xml).iter() if e.tag == "replaces" for e in e.findall("id")]
        except ElementTree.ParseError:
            continue
        for old in replaced:
            old = (old or "").strip().removesuffix(".desktop")
            if old != app_id and old in appdata and old not in superseded:
                found.add((app_id, old))
    return sorted(found)


def repo_file(cfg, root=ROOT):
    text = REPO_FILE.format(pages=cfg["PAGES_URL"])
    if (root / "signing" / "enforce").exists():
        key = base64.b64encode((root / "signing" / "oculus.gpg").read_bytes()).decode()
        text += f"GPGKey={key}\nSignatureLookaside={cfg['PAGES_URL']}/sigs\n"
    return text


def build_index(cfg, names, inspect=skopeo_inspect):
    registry = f"https://{cfg['REGISTRY_HOST']}/"
    arch_map = {"x86_64": "amd64", "aarch64": "arm64"}
    results = []
    for name in names:
        repo = f"{cfg['REGISTRY_NS']}/{name}"
        ref = f"{cfg['REGISTRY_HOST']}/{repo}:latest"
        try:
            info = inspect(ref)
            manifest = inspect(ref, raw=True)
        except subprocess.CalledProcessError:
            # Not published yet (for example the SDK): leave it out of the index
            print(f"skipping {name}: not in the registry", file=sys.stderr)
            continue
        labels = info.get("Labels") or {}
        if "org.flatpak.ref" not in labels:
            print(f"skipping {name}: not a Flatpak image", file=sys.stderr)
            continue
        results.append({
            "Name": repo,
            "Images": [{
                "Architecture": info.get("Architecture", arch_map.get(cfg["ARCH"], "amd64")),
                "Digest": info["Digest"],
                "Labels": labels,
                "MediaType": manifest.get("mediaType", "application/vnd.oci.image.manifest.v1+json"),
                "OS": info.get("Os", "linux"),
                "Tags": ["latest"],
            }],
            "Lists": [],
        })
    return {"Registry": registry, "Results": results}


REPO_FILE = """[Flatpak Repo]
Title=Oculus Apps
Url=oci+{pages}
Homepage=https://github.com/oculus-desktop
Comment=Apps curated for Oculus Desktop
Description=Apps curated and built for Oculus Desktop
"""


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = pathlib.Path(argv[1])
    cfg = load_config()
    index = build_index(cfg, image_names(cfg))
    if (ROOT / "signing" / "enforce").exists():
        index["Results"] = signed_entries(index["Results"], published_index(cfg))
    superseded = yaml.safe_load((ROOT / "apps" / "superseded.yml").read_text()) or {}
    mark_superseded(index["Results"], superseded)
    for new, old in unlisted_replacements(index["Results"], superseded):
        print(f"::warning::{new} says it replaces {old}: check it, then add it to apps/superseded.yml", file=sys.stderr)
    (out / "index").mkdir(parents=True, exist_ok=True)
    (out / "index" / "static").write_text(json.dumps(index, indent=1))
    (out / "oculus.flatpakrepo").write_text(repo_file(cfg))
    signatures = ROOT / "state" / "signatures"
    if signatures.is_dir():
        shutil.copytree(signatures, out / "sigs", dirs_exist_ok=True)
    print(f"indexed {len(index['Results'])} images")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
