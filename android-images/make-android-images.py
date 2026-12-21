#!/usr/bin/env python3
"""Build the Android image extensions of com.oculusdesktop.Android as OCI Flatpak images.

usage: make-android-images.py <out-dir> [--channel NAME=FILE.json ...]

The images are Waydroid's own (LineageOS), and Oculus stores and redistributes none of them: each extension is Flatpak
extra data, the download address, size and sha256 that Waydroid's update channel names, and the user's machine fetches
the file from there. apply_extra unpacks it. --channel reads a channel from a file instead of ota.waydro.id (tests).

Writes <out-dir>/<variant>.oci for Vanilla, Gapps and Vendor, <out-dir>/Nvidia.oci (waydroid-nvidia, pinned below) and <out-dir>/fingerprint.
"""
import argparse
import hashlib
import importlib.util
import json
import pathlib
import re
import tempfile
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent

PREFIX = "com.oculusdesktop.Android.Images."
CHANNELS = {
    "Vanilla": "https://ota.waydro.id/system/lineage/waydroid_x86_64/VANILLA.json",
    "Gapps": "https://ota.waydro.id/system/lineage/waydroid_x86_64/GAPPS.json",
    "Vendor": "https://ota.waydro.id/vendor/waydroid_x86_64/MAINLINE.json",
}

# waydroid-nvidia's released files (github.com/Shiro836/waydroid-nvidia), for computers whose only GPU is NVIDIA. MIT,
# Apache-2.0 and BSD-3-Clause; pinned, so a new release is a change here that someone has looked at
NVIDIA_ID = "com.oculusdesktop.Android.Nvidia"
NVIDIA_TAG = "v0.4.0"
_NVIDIA = "https://github.com/Shiro836/waydroid-nvidia"
NVIDIA_SOURCES = [
    {"file": file, "url": url.format(base=_NVIDIA, tag=NVIDIA_TAG), "size": size, "sha256": sha256}
    for file, url, size, sha256 in (
        ("host.tar.zst", "{base}/releases/download/{tag}/waydroid-nvidia-host-x86_64-{tag}.tar.zst", 1009997,
         "a228fc3dc20bb7740bcc3f5c08da11d2c60117e9bb66a637f13261d687362f5f"),
        ("guest.tar.zst", "{base}/releases/download/{tag}/waydroid-nvidia-guest-android-x86_64-{tag}.tar.zst", 16994620,
         "6c2546ef10b08ddfb2b97ee134a08baf20f06003550b78e70d6d21694c4fbb03"),
        ("prebuilts.tar.zst", "{base}/releases/download/{tag}/waydroid-nvidia-guest-prebuilts-{tag}.tar.zst", 8914638,
         "afcd878dfe17f822205aa1803a47b71e198271f9dbec4a7c7e917ac56b746290"),
        ("source.tar.gz", "{base}/archive/refs/tags/{tag}.tar.gz", 1131165,
         "97aba82ba3b77952d1ba65a060a00e631f92b0dbca93df0c729551195a1e635f"),
    )
]

# Oculus's build of its composer (github.com/oculus-desktop/oculus-waydroid-composer): the same source and patches
# plus ours, which makes an app's window the size of the app. Its version starts with NVIDIA_TAG's
NVIDIA_SOURCES.append({
    "file": "hwcomposer.waydroid.so",
    "url": f"https://github.com/oculus-desktop/oculus-waydroid-composer/releases/download/{NVIDIA_TAG}-1/"
           "hwcomposer.waydroid.so",
    "size": 683464,
    "sha256": "e1be1a575010154f1f1b06a7594516e23d10c12a8d6054c1ba82471e96baff29",
})


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def newest(channel):
    """The newest release of a channel, refused if it isn't what we would let a machine download."""
    releases = channel.get("response") or []
    if not releases:
        raise ValueError("the channel lists nothing")
    release = max(releases, key=lambda r: int(r["datetime"]))
    url, sha256, size = str(release["url"]), str(release["id"]), int(release["size"])
    # These end up in the extension's metadata, a line each
    if not re.fullmatch(r"https://[A-Za-z0-9._~/%+-]+", url):
        raise ValueError(f"odd address {url!r}")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError(f"odd checksum {sha256!r}")
    if not 0 < size < 8 << 30:
        raise ValueError(f"odd size {size}")
    return {"url": url, "sha256": sha256, "size": size}


def read(address):
    with urllib.request.urlopen(address, timeout=60) as response:
        return json.loads(response.read(4 << 20))


def build(out, channels):
    extra = _load(ROOT / "extra-codecs" / "make-extra-codecs.py", "make_extra_codecs")
    cfg = extra.load_config()
    branch = cfg["OS_VERSION"]
    fingerprint = hashlib.sha256()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for variant, channel in channels.items():
            source = dict(newest(channel), file="image.zip")
            extra.build_extra_data(cfg, PREFIX + variant, branch, [source], HERE / "apply_extra",
                                   out / f"{variant}.oci", tmp, "oculus android image extension")
            fingerprint.update(f"{variant} {source['sha256']} {source['url']}\n".encode())
        extra.build_extra_data(cfg, NVIDIA_ID, branch, NVIDIA_SOURCES, HERE / "apply_extra_nvidia",
                               out / "Nvidia.oci", tmp, "oculus android nvidia extension")
    for path in (HERE / "apply_extra_nvidia", HERE / "apply_extra", HERE / "make-android-images.py", ROOT / "config.env"):
        fingerprint.update(path.read_bytes())
    (out / "fingerprint").write_text(fingerprint.hexdigest()[:16] + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=pathlib.Path)
    parser.add_argument("--channel", action="append", default=[], metavar="NAME=FILE")
    args = parser.parse_args()
    files = dict(c.split("=", 1) for c in args.channel)
    channels = {name: json.loads(pathlib.Path(files[name]).read_text()) if name in files else read(address)
                for name, address in CHANNELS.items()}
    build(args.out, channels)


if __name__ == "__main__":
    main()
