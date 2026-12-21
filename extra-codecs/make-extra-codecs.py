#!/usr/bin/env python3
"""Build the Extra Codecs extension and its stub app as OCI Flatpak images.

usage: make-extra-codecs.py <rpms.json> <out-dir> [--rpms-i386 FILE] [--png-64 FILE] [--png-128 FILE]

<rpms.json> lists the RPM Fusion packages the extension downloads on the user's machine:
    [{"name", "version", "url", "sha256", "size"}, ...]       (build.sh writes it)
Writes <out-dir>/ext.oci and <out-dir>/app.oci. With --rpms-i386 also <out-dir>/ext-i386.oci, the same codecs built for
32-bit, which the stub app declares too (32-bit apps such as Steam mount it), and <out-dir>/openh264-i386.oci, Cisco's
32-bit OpenH264, extra data like the others (openh264-i386.env).

The extension (org.fedoraproject.Platform.Codecs.ExtraCodecs) holds no codec binaries: it is Flatpak "extra data", so Flatpak
downloads the RPMs from RPM Fusion, checks their sha256 and runs files/bin/apply_extra (extra-codecs/apply_extra) to unpack
them. The runtime's extension point org.fedoraproject.Platform.Codecs mounts it.

Flatpak runs apply_extra in files/extra/, and nothing outside it can be written, so the image carries links from where the
extension point looks (files/lib, files/share) to where the files are unpacked.

The stub app (com.oculusdesktop.ExtraCodecs) is what Oculus Software lists. It does nothing itself: it declares the
extension, so installing it makes Flatpak install the extension too (and removing it removes the extension).
"""
import argparse
import base64
import datetime
import gzip
import hashlib
import importlib.util
import io
import json
import pathlib
import shutil
import struct
import sys
import tarfile
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent

APP_ID = "com.oculusdesktop.ExtraCodecs"
EXT_ID = "org.fedoraproject.Platform.Codecs.ExtraCodecs"
EXT32_ID = "com.oculusdesktop.Platform.Codecs.ExtraCodecs.i386"
OPENH264_32_ID = "com.oculusdesktop.Platform.openh264.i386"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bl = _load(ROOT / "runtime" / "build-layered.py", "build_layered")
mk = _load(ROOT / "nvidia-gl" / "make-extension.py", "make_extension")


def load_config(path=ROOT / "config.env"):
    cfg = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            cfg[key] = value.strip().strip('"')
    return cfg


# --- GVariant labels (how Flatpak reads an OCI image's commit metadata) ---

def be64_label(n):
    """A 'v' holding a uint64 stored big-endian, as Flatpak writes xa.download-size / xa.installed-size."""
    return base64.b64encode(struct.pack(">Q", n) + b"\0t").decode()


def extra_data_label(sources):
    """A 'v' holding xa.extra-data-sources: a(ayttays) of (file name as a NUL-terminated byte string, download size,
    installed size, sha256, uri), the shape of Fedora's own openh264 extension. Flatpak stores the sizes big-endian inside
    the native uint64, so they are byte-swapped here."""
    from gi.repository import GLib

    def swap(n):
        return int.from_bytes(n.to_bytes(8, "big"), "little")

    items = [(s["file"].encode() + b"\0", swap(s["size"]), 0, bytes.fromhex(s["sha256"]), s["url"]) for s in sources]
    variant = GLib.Variant.new_variant(GLib.Variant("a(ayttays)", items))
    return base64.b64encode(variant.get_data_as_bytes().get_data()).decode()


# --- images ---

def write_image(tree, ref, metadata, extra_labels, out_dir, created_by):
    """Pack <tree> (becomes files/) into a single-layer OCI image with the labels Flatpak reads from an OCI remote."""
    out = pathlib.Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    (out / "blobs" / "sha256").mkdir(parents=True)
    (out / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}))
    gz, diff_id = mk.layer(tree, metadata)
    digest, size = bl.add_blob(out, gz)
    installed = sum(p.stat().st_size for p in pathlib.Path(tree).rglob("*") if p.is_file() and not p.is_symlink())
    labels = {
        "org.flatpak.ref": ref,
        "org.flatpak.metadata": metadata,
        "org.flatpak.download-size": str(size),
        "org.flatpak.installed-size": str(installed),
        "org.flatpak.commit-metadata.xa.metadata": bl.commit_metadata_label(metadata),
        "org.flatpak.commit-metadata.ostree.ref-binding": bl.ref_binding_label(ref),
    }
    labels.update(extra_labels(size, installed))
    config = {
        "architecture": "amd64", "os": "linux",
        "config": {"Labels": labels},
        "rootfs": {"type": "layers", "diff_ids": [diff_id]},
        "history": [{"created_by": created_by}],
    }
    config_digest, config_size = bl.add_blob(out, json.dumps(config).encode())
    manifest = {
        "schemaVersion": 2, "mediaType": bl.MT_MANIFEST,
        "config": {"mediaType": bl.MT_CONFIG, "digest": config_digest, "size": config_size},
        "layers": [{"mediaType": bl.MT_LAYER, "digest": digest, "size": size}],
    }
    m_digest, m_size = bl.add_blob(out, json.dumps(manifest).encode())
    (out / "index.json").write_text(json.dumps({
        "schemaVersion": 2,
        "manifests": [{"mediaType": bl.MT_MANIFEST, "digest": m_digest, "size": m_size,
                       "annotations": {"org.opencontainers.image.ref.name": "latest"}}],
    }))
    return m_digest


def extension_metadata(cfg, sources, ext_id=EXT_ID):
    # apply_extra runs in the runtime named here, so it must be one that is installed: Oculus machines have
    # com.oculusdesktop.Platform (every app needs it), never org.fedoraproject.Platform ("runtime/org.fedoraproject.Platform/
    # x86_64/f45 not installed" aborted the install)
    ref = f"com.oculusdesktop.Platform/{cfg['ARCH']}/{cfg['OS_VERSION']}"
    sdk = f"com.oculusdesktop.Sdk/{cfg['ARCH']}/{cfg['OS_VERSION']}"
    lines = ["[Runtime]", f"name={ext_id}", f"runtime={ref}", f"sdk={sdk}", "", "[Extra Data]"]
    for i, s in enumerate(sources):
        suffix = "" if i == 0 else str(i)    # flatpak-builder numbers the entries after the first
        lines += [f"name{suffix}={s['file']}", f"checksum{suffix}={s['sha256']}", f"size{suffix}={s['size']}",
                  f"uri{suffix}={s['url']}"]
    return "\n".join(lines) + "\n"


def build_extension(cfg, packages, out_dir, tmp, ext_id=EXT_ID):
    sources = [{"file": f"{p['name']}.rpm", "sha256": p["sha256"], "size": int(p["size"]), "url": p["url"]}
               for p in packages]
    return build_extra_data(cfg, ext_id, f"f{cfg['FEDORA_RELEASE']}", sources, HERE / "apply_extra", out_dir, tmp,
                            "oculus extra codecs extension", links={"lib": "extra/lib", "share": "extra/share"})


def build_openh264(cfg, source, out_dir, tmp):
    return build_extra_data(cfg, OPENH264_32_ID, cfg["OS_VERSION"], [source], HERE / "apply_extra_openh264", out_dir,
                            tmp, "oculus 32-bit openh264 extension", links={"lib": "extra/lib"})


def build_extra_data(cfg, ext_id, branch, sources, apply_extra, out_dir, tmp, created_by, extension_of=None,
                     appdata=None, links=None, scripts=None):
    """An extension image holding only apply_extra: the user's machine downloads `sources` and apply_extra unpacks them.
    `links` ({name: target}) are the image's symbolic links into extra/, where apply_extra runs; `scripts` ({name: file}) are
    programs the extension offers the app it is mounted in."""
    tree = pathlib.Path(tmp) / f"{ext_id}-tree"
    (tree / "bin").mkdir(parents=True)
    shutil.copy(apply_extra, tree / "bin" / "apply_extra")
    (tree / "bin" / "apply_extra").chmod(0o755)
    for name, source in (scripts or {}).items():
        shutil.copy(source, tree / name)
        (tree / name).chmod(0o755)
    for name, target in (links or {}).items():
        (tree / name).symlink_to(target)
    ref = f"runtime/{ext_id}/{cfg['ARCH']}/{branch}"
    metadata = extension_metadata(cfg, sources, ext_id)
    if extension_of:
        metadata += f"\n[ExtensionOf]\nref={extension_of}\n"

    def labels(size, installed):
        out = {
            "org.flatpak.subject": f"Oculus {ref}",
            "org.flatpak.commit-metadata.xa.extra-data-sources": extra_data_label(sources),
        }
        if appdata:
            out["org.freedesktop.appstream.appdata"] = appdata
        return out
    return write_image(tree, ref, metadata, labels, out_dir, created_by)


def app_metadata(cfg, with_i386=False):
    arch, os_version = cfg["ARCH"], cfg["OS_VERSION"]
    i386 = [f"[Extension {EXT32_ID}]", "directory=extra-codecs-i386", f"versions=f{cfg['FEDORA_RELEASE']}",
            "autodelete=true", ""] if with_i386 else []
    return "\n".join([
        "[Application]",
        f"name={APP_ID}",
        f"runtime=com.oculusdesktop.Platform/{arch}/{os_version}",
        f"sdk=com.oculusdesktop.Sdk/{arch}/{os_version}",
        "command=true",
        "",
        # The stub never runs. Declaring the runtime's extension by name makes Flatpak install it together with the app
        # (and autodelete removes it with the app); the runtime's own extension point is what mounts it into other apps.
        f"[Extension {EXT_ID}]",
        "directory=extra-codecs",
        f"versions=f{cfg['FEDORA_RELEASE']}",
        "autodelete=true",
        "",
        *i386,
    ])


def appstream_xml(cfg, has_png):
    """The metainfo as flatpak-builder's appstream step would leave it: bundle, cached icons, release timestamps."""
    comp = ET.parse(HERE / "app" / f"{APP_ID}.metainfo.xml").getroot()
    for release in comp.iter("release"):
        date = release.attrib.pop("date", None)
        if date:
            when = datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
            release.set("timestamp", str(int(when.timestamp())))
    if has_png:
        for size in (64, 128):
            icon = ET.SubElement(comp, "icon", {"type": "cached", "width": str(size), "height": str(size)})
            icon.text = f"{APP_ID}.png"
    bundle = ET.SubElement(comp, "bundle", {
        "type": "flatpak",
        "runtime": f"com.oculusdesktop.Platform/{cfg['ARCH']}/{cfg['OS_VERSION']}",
        "sdk": f"com.oculusdesktop.Sdk/{cfg['ARCH']}/{cfg['OS_VERSION']}",
    })
    bundle.text = f"app/{APP_ID}/{cfg['ARCH']}/stable"
    ET.indent(comp, space="  ")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<components version="0.8" origin="flatpak">\n'
            + ET.tostring(comp, encoding="unicode") + "\n</components>\n")


def data_uri(path):
    return "data:image/png;base64," + base64.b64encode(pathlib.Path(path).read_bytes()).decode()


def build_app(cfg, out_dir, tmp, png_64=None, png_128=None, with_i386=False):
    tree = pathlib.Path(tmp) / "app-tree"
    share = tree / "share"
    (share / "metainfo").mkdir(parents=True)
    shutil.copy(HERE / "app" / f"{APP_ID}.metainfo.xml", share / "metainfo")
    scalable = share / "icons" / "hicolor" / "scalable" / "apps"
    scalable.mkdir(parents=True)
    shutil.copy(HERE / "app" / f"{APP_ID}.svg", scalable)
    small = share / "icons" / "hicolor" / "64x64" / "apps"
    small.mkdir(parents=True)
    if png_64 and png_128:
        shutil.copy(png_64, small / f"{APP_ID}.png")
        big = share / "icons" / "hicolor" / "128x128" / "apps"
        big.mkdir(parents=True)
        shutil.copy(png_128, big / f"{APP_ID}.png")
    else:
        shutil.copy(HERE / "app" / f"{APP_ID}-64.svg", small / f"{APP_ID}.svg")
    ref = f"app/{APP_ID}/{cfg['ARCH']}/stable"
    metadata = app_metadata(cfg, with_i386)
    has_png = bool(png_64 and png_128)

    def labels(size, installed):
        out = {
            "org.flatpak.subject": "Oculus Extra Codecs",
            "org.flatpak.commit-metadata.xa.ref": bl.commit_metadata_label(ref),
            "org.flatpak.commit-metadata.xa.download-size": be64_label(size),
            "org.flatpak.commit-metadata.xa.installed-size": be64_label(installed),
            "org.flatpak.commit-metadata.ostree.collection-binding": base64.b64encode(b"\0\0s").decode(),
            "org.freedesktop.appstream.appdata": appstream_xml(cfg, has_png),
        }
        if has_png:
            out["org.freedesktop.appstream.icon-64"] = data_uri(png_64)
            out["org.freedesktop.appstream.icon-128"] = data_uri(png_128)
        return out
    return write_image(tree, ref, metadata, labels, out_dir, "oculus extra codecs stub app")


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rpms")
    ap.add_argument("out")
    ap.add_argument("--rpms-i386")
    ap.add_argument("--openh264-size", type=int, default=0, help="size of Cisco's download, with --rpms-i386")
    ap.add_argument("--png-64")
    ap.add_argument("--png-128")
    args = ap.parse_args(argv[1:])
    import tempfile
    cfg = load_config()
    packages = json.loads(pathlib.Path(args.rpms).read_text())
    if not packages:
        print("no packages to download", file=sys.stderr)
        return 1
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        ext = build_extension(cfg, packages, out / "ext.oci", tmp)
        app = build_app(cfg, out / "app.oci", tmp, args.png_64, args.png_128, with_i386=bool(args.rpms_i386))
        built = {"extension": ext, "app": app}
        if args.rpms_i386:
            built["extension-i386"] = build_extension(cfg, json.loads(pathlib.Path(args.rpms_i386).read_text()),
                                                      out / "ext-i386.oci", tmp, EXT32_ID)
            openh264 = load_config(HERE / "openh264-i386.env")
            source = {"file": "libopenh264.so.bz2", "url": openh264["OPENH264_URL"],
                      "sha256": openh264["OPENH264_SHA256"], "size": args.openh264_size}
            built["openh264-i386"] = build_openh264(cfg, source, out / "openh264-i386.oci", tmp)
    print(json.dumps(built))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
