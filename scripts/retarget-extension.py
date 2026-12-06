#!/usr/bin/env python3
"""Point a mirrored Fedora runtime extension that has extra data at the Oculus runtime.

usage: retarget-extension.py <src-oci-dir> <out-oci-dir> <oculus-version>

Flatpak runs an extension's apply_extra in the runtime named by the extension's own `runtime=` line. Fedora's extensions
name org.fedoraproject.Platform, which Oculus machines do not have (our runtime is Fedora's image renamed to
com.oculusdesktop.Platform), so installing one with extra data (org.fedoraproject.Platform.Codecs.openh264) aborted with
"runtime/org.fedoraproject.Platform/x86_64/f45 not installed". The [Runtime] runtime= and sdk= lines are rewritten the
same way build-layered.py rewrites the runtime's own. Fedora's layers stay untouched (referenced by digest); one small
layer carries the new `metadata` file.

Extensions without [Extra Data] are left alone (exit status 3, nothing written): they never run anything in a runtime.
"""
import importlib.util
import io
import json
import pathlib
import shutil
import sys
import tarfile

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("build_layered", HERE.parent / "runtime" / "build-layered.py")
bl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bl)

UNCHANGED = 3


def retarget_runtime_lines(text, version, arch="x86_64"):
    """Rewrite only [Runtime] runtime= and sdk= (the extension keeps its own name)."""
    out, section = [], None
    for line in text.splitlines():
        if line.startswith("["):
            section = line
        elif section == "[Runtime]" and line.startswith("runtime="):
            line = f"runtime=com.oculusdesktop.Platform/{arch}/{version}"
        elif section == "[Runtime]" and line.startswith("sdk="):
            line = f"sdk=com.oculusdesktop.Sdk/{arch}/{version}"
        out.append(line)
    return "\n".join(out) + "\n"


def has_extra_data(text):
    return any(line.strip() == "[Extra Data]" for line in text.splitlines())


def retarget(src_dir, out_dir, version):
    src = pathlib.Path(src_dir)
    index = bl.read_json(src / "index.json")
    manifest = bl.read_json(bl.blob_path(src, index["manifests"][0]["digest"]))
    config = bl.read_json(bl.blob_path(src, manifest["config"]["digest"]))
    labels = config.setdefault("config", {}).setdefault("Labels", {})
    old = labels.get("org.flatpak.metadata", "")
    if not has_extra_data(old):
        return None
    new = retarget_runtime_lines(old, version)
    if new == old:
        return None

    out = pathlib.Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    (out / "blobs" / "sha256").mkdir(parents=True)
    (out / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}))
    layers = []
    for layer in manifest["layers"]:
        shutil.copyfile(bl.blob_path(src, layer["digest"]), bl.blob_path(out, layer["digest"]))
        layers.append(layer)

    # a layer holding only the new metadata file; it replaces the one below it when the image is unpacked
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo("metadata")
        data = new.encode()
        info.size, info.mode, info.mtime = len(data), 0o644, 0
        tar.addfile(info, io.BytesIO(data))
    import gzip
    import hashlib
    tar_bytes = raw.getvalue()
    diff_id = "sha256:" + hashlib.sha256(tar_bytes).hexdigest()
    digest, size = bl.add_blob(out, gzip.compress(tar_bytes, mtime=0))
    layers.append({"mediaType": bl.MT_LAYER, "digest": digest, "size": size})

    labels["org.flatpak.metadata"] = new
    labels["org.flatpak.commit-metadata.xa.metadata"] = bl.commit_metadata_label(new)
    for key in [k for k in labels if k.startswith("org.flatpak.commit") and k != "org.flatpak.commit-metadata.xa.metadata"
                and k != "org.flatpak.commit-metadata.ostree.ref-binding" and k != "org.flatpak.commit-metadata.xa.extra-data-sources"]:
        del labels[key]    # sizes and the commit id no longer describe this image
    config.setdefault("rootfs", {"type": "layers", "diff_ids": []})["diff_ids"].append(diff_id)
    config.setdefault("history", []).append({"created_by": "oculus runtime retarget"})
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
    digest = retarget(*argv[1:])
    if digest is None:
        return UNCHANGED
    print(digest)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
