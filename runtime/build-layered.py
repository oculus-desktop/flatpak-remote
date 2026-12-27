#!/usr/bin/env python3
"""Assemble a layered Flatpak OCI image: Fedora's runtime layer(s) unchanged, an optional Fedora Updates layer, and
one Oculus layer.

usage: build-layered.py <base-oci-dir> <delta-tree> <name> <version> <out-oci-dir> [<updates-tree>]

  base-oci-dir  OCI layout of Fedora's runtime image (skopeo copy docker://... oci:<dir>)
  delta-tree    directory holding only the files that are new or changed relative to the base, laid out
                like the base layer (files/...). Whiteouts are not supported (runtime layers only add or replace).
  name          runtime ID, com.oculusdesktop.Platform or com.oculusdesktop.Sdk
  version       runtime branch (the OS version, 27.0)
  updates-tree  Fedora's updates to the base, laid out like delta-tree; they go in a layer of their own, under ours

The runtime's `metadata` is the base's with only the [Runtime] name/runtime/sdk lines rewritten, so extension
points and environment follow Fedora automatically.

The base layers are referenced by digest and never rewritten, so the image shares them with Fedora's.
"""
import gzip
import hashlib
import io
import json
import pathlib
import shutil
import sys
import tarfile

MT_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
MT_CONFIG = "application/vnd.oci.image.config.v1+json"
MT_LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"


def commit_metadata_label(text):
    """base64 of a serialized GVariant 'v' holding the string <text> (as Fedora's images store xa.metadata)."""
    import base64
    return base64.b64encode(text.encode() + b"\0\0s").decode()


def ref_binding_label(ref):
    """base64 of a serialized GVariant 'v' holding as [ref] (ostree.ref-binding)."""
    import base64
    data = ref.encode() + b"\0"
    return base64.b64encode(data + bytes([len(data)]) + b"\0as").decode()


def blob_path(root, digest):
    return pathlib.Path(root) / "blobs" / digest.replace(":", "/")


def add_blob(root, data):
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    path = blob_path(root, digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return digest, len(data)


def read_json(path):
    with open(path) as f:
        return json.load(f)


def unversioned_extensions(text):
    """Headers of Fedora's extension points that name no version: Flatpak then uses the runtime's own branch."""
    sections = {}
    section = None
    for line in text.splitlines():
        if line.startswith("["):
            section = line
            sections.setdefault(section, False)
        elif line.startswith(("version=", "versions=")):
            sections[section] = True
    return {s for s, versioned in sections.items() if s.startswith("[Extension org.fedoraproject.") and not versioned}


def retarget_metadata(text, name, version, arch="x86_64"):
    """Rewrite the [Runtime] section's name, runtime and sdk lines for the Oculus runtime, and give Fedora's unversioned
    extension points Fedora's branch (f45): ours is the Oculus version, which no Fedora extension is published as."""
    unversioned = unversioned_extensions(text)
    fedora = next((line.rsplit("/", 1)[1] for line in text.splitlines()
                   if line.startswith("runtime=org.fedoraproject.Platform/")), None)
    out = []
    section = None
    for line in text.splitlines():
        if line.startswith("["):
            section = line
        elif section == "[Runtime]" and line.startswith("name="):
            line = f"name={name}"
        elif section == "[Runtime]" and line.startswith("runtime="):
            line = f"runtime=com.oculusdesktop.Platform/{arch}/{version}"
        elif section == "[Runtime]" and line.startswith("sdk="):
            line = f"sdk=com.oculusdesktop.Sdk/{arch}/{version}"
        out.append(line)
        if fedora and line in unversioned:
            out.append(f"versions={fedora}")
    return "\n".join(out) + "\n"


def sdk_extension_names():
    text = (pathlib.Path(__file__).resolve().parent / "sdk-extensions.txt").read_text()
    return [line for line in text.split("\n") if line and not line.startswith("#")]


def sdk_extension_points(text, names):
    """An extension point for each mirrored SDK extension, with Fedora's branch in `version`. flatpak-builder looks only
    for a point named after the extension, and only at `version`; without one it asks for the SDK's own branch (27.0),
    so --install-deps-from finds nothing. Fedora's general point (versions=f45) is enough for flatpak itself."""
    fedora = next((line.rsplit("/", 1)[1] for line in text.splitlines()
                   if line.startswith("runtime=org.fedoraproject.Platform/")), None)
    if not fedora:
        return ""
    return "".join(f"\n[Extension org.fedoraproject.Sdk.Extension.{name}]\ndirectory=lib/sdk/{name}\n"
                   f"version={fedora}\nadd-ld-path=lib\nno-autodownload=true\n" for name in names)


# The SDK extensions Oculus builds itself (qt6/, cef/): name, the file holding its branch, the key in it
OWN_SDK_EXTENSIONS = (("qt6", "qt-branch.env", "QT_BRANCH"), ("cef", "cef-branch.env", "CEF_BRANCH"))
# Where they are mounted. /usr is read-only in a build, so the SDK has to hold these folders: Fedora's extensions sit on a
# point with `subdirectories`, which flatpak gives a tmpfs, but these do not.
OWN_SDK_EXTENSION_DIRS = tuple(f"files/lib/sdk/{name}" for name, _, _ in OWN_SDK_EXTENSIONS)


def own_sdk_extension_points(version):
    """Extension points for the SDK extensions Oculus builds itself (qt6/, cef/), at their branch, so a manifest can
    list them under sdk-extensions."""
    out = ""
    for name, env, key in OWN_SDK_EXTENSIONS:
        text = (pathlib.Path(__file__).resolve().parent / env).read_text()
        branch = next(line.split("=", 1)[1].strip() for line in text.splitlines() if line.startswith(key + "="))
        out += (f"\n[Extension com.oculusdesktop.Sdk.Extension.{name}]\ndirectory=lib/sdk/{name}\n"
                f"version={version}-{branch}\nno-autodownload=true\n")
    return out


def base_metadata(base_dir, layers):
    """Read the `metadata` file from the base image's (last) layer."""
    path = blob_path(base_dir, layers[-1]["digest"])
    with tarfile.open(path, "r:*") as tar:
        return tar.extractfile("metadata").read().decode()


def delta_layer(tree, metadata_text, empty_dirs=()):
    """Return (gzip bytes, diff_id) of a tar with a delta tree and, when given, the new metadata file and empty folders."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        if metadata_text is not None:
            info = tarfile.TarInfo("metadata")
            data = metadata_text.encode()
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
        for name in empty_dirs:
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.mtime = 0
            tar.addfile(info)
        for path in sorted(pathlib.Path(tree).rglob("*")):
            arcname = path.relative_to(tree).as_posix()
            ti = tar.gettarinfo(str(path), arcname)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            ti.mtime = 0
            if ti.isreg():
                with open(path, "rb") as f:
                    tar.addfile(ti, f)
            else:
                tar.addfile(ti)
    tar_bytes = raw.getvalue()
    diff_id = "sha256:" + hashlib.sha256(tar_bytes).hexdigest()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(tar_bytes)
    return buf.getvalue(), diff_id


def build(base_dir, tree, name, version, out_dir, arch="x86_64", updates=None):
    ref = f"runtime/{name}/{arch}/{version}"
    base_index = read_json(pathlib.Path(base_dir) / "index.json")
    base_manifest = read_json(blob_path(base_dir, base_index["manifests"][0]["digest"]))
    base_config = read_json(blob_path(base_dir, base_manifest["config"]["digest"]))

    out = pathlib.Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    (out / "blobs" / "sha256").mkdir(parents=True)
    (out / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}))

    # Base layers: copied by digest, unchanged
    layers = []
    for layer in base_manifest["layers"]:
        dest = blob_path(out, layer["digest"])
        shutil.copyfile(blob_path(base_dir, layer["digest"]), dest)
        layers.append(layer)

    base_text = base_metadata(base_dir, base_manifest["layers"])
    metadata_text = retarget_metadata(base_text, name, version, arch)
    if name == "com.oculusdesktop.Sdk":
        metadata_text += sdk_extension_points(base_text, sdk_extension_names()) + own_sdk_extension_points(version)
    mount_points = OWN_SDK_EXTENSION_DIRS if name == "com.oculusdesktop.Sdk" else ()
    added = []  # (history name, diff_id) of each layer on top of the base's
    trees = [("oculus layer", tree, metadata_text)]
    # Fedora's updates go under our layer, which stays the same size whatever Fedora changes; none, no layer
    if updates and any(pathlib.Path(updates).rglob("*/*")):
        trees.insert(0, ("fedora updates layer", updates, None))
    for history, layer_tree, layer_metadata in trees:
        # the folders go into our layer, the one with the metadata
        gz, diff_id = delta_layer(layer_tree, layer_metadata, mount_points if layer_metadata else ())
        digest, size = add_blob(out, gz)
        layers.append({"mediaType": MT_LAYER, "digest": digest, "size": size})
        added.append((history, diff_id))

    config = json.loads(json.dumps(base_config))
    labels = config.setdefault("config", {}).setdefault("Labels", {})
    labels["org.flatpak.ref"] = ref
    labels["org.flatpak.metadata"] = metadata_text
    labels["org.flatpak.subject"] = f"Oculus {ref}"
    # Sizes now include the added layer; the commit-specific labels of the base no longer describe this image
    for key in [k for k in labels if k.startswith("org.flatpak.commit")]:
        del labels[key]
    # Flatpak builds the commit from these base64 GVariant labels and checks xa.metadata against the index
    labels["org.flatpak.commit-metadata.xa.metadata"] = commit_metadata_label(metadata_text)
    labels["org.flatpak.commit-metadata.ostree.ref-binding"] = ref_binding_label(ref)
    for key in ("io.github.containers.DeltaUrl",):
        labels.pop(key, None)
    config.setdefault("rootfs", {"type": "layers", "diff_ids": []})["diff_ids"] += [diff_id for _, diff_id in added]
    config["history"] = ([{"created_by": "fedora base layer"}] * (len(layers) - len(added))
                         + [{"created_by": history} for history, _ in added])

    # What apps are built against: Fedora's base layers plus our (deterministic) layers, whatever the build timestamps say
    content = hashlib.sha256("\n".join([l["digest"] for l in layers[:-len(added)]]
                                       + [diff_id for _, diff_id in added]).encode()).hexdigest()
    out.with_name(out.name + ".content-hash").write_text(content + "\n")

    config_digest, config_size = add_blob(out, json.dumps(config).encode())
    manifest = {
        "schemaVersion": 2,
        "mediaType": MT_MANIFEST,
        "config": {"mediaType": MT_CONFIG, "digest": config_digest, "size": config_size},
        "layers": layers,
    }
    manifest_digest, manifest_size = add_blob(out, json.dumps(manifest).encode())
    (out / "index.json").write_text(json.dumps({
        "schemaVersion": 2,
        "manifests": [{"mediaType": MT_MANIFEST, "digest": manifest_digest, "size": manifest_size,
                       "annotations": {"org.opencontainers.image.ref.name": "latest"}}],
    }))
    return manifest_digest


def main(argv):
    if len(argv) not in (6, 7):
        print(__doc__, file=sys.stderr)
        return 2
    print(build(*argv[1:6], updates=argv[6] if len(argv) == 7 else None))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
