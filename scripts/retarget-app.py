#!/usr/bin/env python3
"""Put one of Fedora's Flatpak apps (or one of its extensions) on the Oculus runtime.

usage: retarget-app.py <src-oci-dir> <out-oci-dir> <oculus-version>

Fedora builds its Flatpak apps (Firefox, Chromium, LibreOffice, GIMP) on org.fedoraproject.Platform, which Oculus machines do not have: our
runtime is Fedora's, renamed. Like retarget-extension.py, this keeps Fedora's layers untouched (referenced by digest) and adds
one small layer. The new layer carries:
  - `metadata`, with [Application] runtime= and sdk= pointing at the Oculus runtime and SDK;
  - the placeholder for the browser policy (apps/fedora-apps.yml), which `flatpak run` replaces by a read-only bind for users
    who have a web filter (packages/specs/oculus-flatpak, oculus-flatpak-browser-policy.patch). Everyone else keeps the
    placeholder, which sets nothing.
The image's AppStream data (the `org.freedesktop.appstream.appdata` label, which is what Oculus Software shows) gets
`<custom><value key="com.oculusdesktop.bypasses-parental-controls">web</value></custom>`, so Software and the family service
can warn.

The policy placeholder and the marker are for browsers only. The apps in NO_POLICY use the system's resolver, so the website
filter already applies to them. The extensions in EXTENSIONS (translations) run nothing and are copied unchanged.
An app in none of the three lists is refused. Exit status 0 on success, 2 for bad usage.
"""
import gzip
import hashlib
import importlib.util
import io
import json
import pathlib
import shutil
import sys
import tarfile
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("build_layered", HERE.parent / "runtime" / "build-layered.py")
bl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bl)

MARKER_KEY = "com.oculusdesktop.bypasses-parental-controls"
MARKER_VALUE = "web"

# Where each app reads its policy from, inside the app's files (must match browser_policies in the flatpak patch).
# A file is created with the given content, a directory empty.
PLACEHOLDERS = {
    "org.mozilla.firefox": [("files/lib64/firefox/distribution/policies.json", b'{"policies": {}}\n')],
    "org.chromium.Chromium": [("files/chromium/policies/policies/managed", None)],
}


# Apps that are not browsers: no placeholder and no marker
NO_POLICY = {"org.libreoffice.LibreOffice", "org.gimp.GIMP"}
# Extensions of those apps without extra data: nothing in them runs in a runtime (as in retarget-extension.py)
EXTENSIONS = {"org.libreoffice.LibreOffice.Locale"}


def retarget_application_lines(text, version, arch="x86_64"):
    """Rewrite only [Application] runtime= and sdk=."""
    out, section = [], None
    for line in text.splitlines():
        if line.startswith("["):
            section = line
        elif section == "[Application]" and line.startswith("runtime="):
            line = f"runtime=com.oculusdesktop.Platform/{arch}/{version}"
        elif section == "[Application]" and line.startswith("sdk="):
            line = f"sdk=com.oculusdesktop.Sdk/{arch}/{version}"
        out.append(line)
    return "\n".join(out) + "\n"


def mark_appdata(appdata, version=None, arch="x86_64", extra=None, marker=True):
    """Add the marker to every <component> of an AppStream document, and with `version` point each <bundle>'s runtime and
    sdk at the Oculus ones (Software reads them). `extra` maps more <custom> keys to values. Idempotent."""
    root = ET.fromstring(appdata)
    components = [root] if root.tag == "component" else list(root.iter("component"))
    if not components:
        raise ValueError("the AppStream data has no <component>")
    for component in components:
        for bundle in component.findall("bundle"):
            if version and bundle.get("runtime"):
                bundle.set("runtime", f"com.oculusdesktop.Platform/{arch}/{version}")
            if version and bundle.get("sdk"):
                bundle.set("sdk", f"com.oculusdesktop.Sdk/{arch}/{version}")
        values = {**({MARKER_KEY: MARKER_VALUE} if marker else {}), **(extra or {})}
        if not values:
            continue
        custom = component.find("custom")
        if custom is None:
            custom = ET.SubElement(component, "custom")
        for key, text in values.items():
            for value in custom.findall("value"):
                if value.get("key") == key:
                    value.text = text
                    break
            else:
                ET.SubElement(custom, "value", key=key).text = text
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def retarget(src_dir, out_dir, version):
    src = pathlib.Path(src_dir)
    index = bl.read_json(src / "index.json")
    manifest = bl.read_json(bl.blob_path(src, index["manifests"][0]["digest"]))
    config = bl.read_json(bl.blob_path(src, manifest["config"]["digest"]))
    labels = config.setdefault("config", {}).setdefault("Labels", {})
    old = labels["org.flatpak.metadata"]
    app_id = next(line[5:] for line in old.splitlines() if line.startswith("name="))
    browser = app_id in PLACEHOLDERS
    if not browser and app_id not in NO_POLICY | EXTENSIONS:
        raise SystemExit(f"{app_id}: not listed as a browser with a policy placeholder, as needing none, or as an extension")

    out = pathlib.Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    if app_id in EXTENSIONS:
        shutil.copytree(src, out)
        return index["manifests"][0]["digest"]
    new = retarget_application_lines(old, version)
    (out / "blobs" / "sha256").mkdir(parents=True)
    (out / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}))
    layers = []
    for layer in manifest["layers"]:
        shutil.copyfile(bl.blob_path(src, layer["digest"]), bl.blob_path(out, layer["digest"]))
        layers.append(layer)

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        def add(name, data, mode=0o644):
            info = tarfile.TarInfo(name)
            info.mtime, info.mode = 0, mode
            if data is None:
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))

        add("metadata", new.encode())
        for name, data in PLACEHOLDERS.get(app_id, []):
            add(name, data)
    tar_bytes = raw.getvalue()
    diff_id = "sha256:" + hashlib.sha256(tar_bytes).hexdigest()
    digest, size = bl.add_blob(out, gzip.compress(tar_bytes, mtime=0))
    layers.append({"mediaType": bl.MT_LAYER, "digest": digest, "size": size})

    labels["org.flatpak.metadata"] = new
    labels["org.flatpak.commit-metadata.xa.metadata"] = bl.commit_metadata_label(new)
    if "org.freedesktop.appstream.appdata" in labels:
        labels["org.freedesktop.appstream.appdata"] = mark_appdata(labels["org.freedesktop.appstream.appdata"], version,
                                                                  marker=browser)
    keep = {"org.flatpak.commit-metadata.xa.metadata", "org.flatpak.commit-metadata.ostree.ref-binding",
            "org.flatpak.commit-metadata.xa.extra-data-sources"}
    for key in [k for k in labels if k.startswith("org.flatpak.commit") and k not in keep]:
        del labels[key]    # sizes and the commit id no longer describe this image
    config.setdefault("rootfs", {"type": "layers", "diff_ids": []})["diff_ids"].append(diff_id)
    config.setdefault("history", []).append({"created_by": "oculus app retarget"})
    config_digest, config_size = bl.add_blob(out, json.dumps(config).encode())
    new_manifest = dict(manifest)
    new_manifest["config"] = {"mediaType": bl.MT_CONFIG, "digest": config_digest, "size": config_size}
    new_manifest["layers"] = layers
    manifest_digest, manifest_size = bl.add_blob(out, json.dumps(new_manifest).encode())
    (out / "index.json").write_text(json.dumps({
        "schemaVersion": 2,
        "manifests": [{"mediaType": bl.MT_MANIFEST, "digest": manifest_digest, "size": manifest_size,
                       "annotations": {"org.opencontainers.image.ref.name": "latest"}}],
    }))
    return manifest_digest


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    print(retarget(*argv[1:]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
