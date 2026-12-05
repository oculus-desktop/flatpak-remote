#!/usr/bin/env python3
"""Pack a directory tree into a single-layer Flatpak extension OCI image.

usage: make-extension.py <tree> <extension-id> <branch> <out-oci-dir> [arch]

<tree> becomes files/ of the extension, so it holds lib/, glvnd/, vulkan/ ... as the runtime's extension point expects
(see merge-dirs of [Extension org.fedoraproject.Platform.GL] in the runtime metadata). The image is shaped like
Fedora's own extension images (for example f45/mesa) so Flatpak treats it identically.
Writes <out>.content-hash next to the image.
"""
import hashlib
import importlib.util
import io
import json
import pathlib
import shutil
import sys
import tarfile
import gzip

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("build_layered", HERE.parent / "runtime" / "build-layered.py")
bl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bl)


def metadata_text(ext_id, branch, arch):
    ref = f"{ext_id}/{arch}/{branch}"
    return f"[Runtime]\nname={ext_id}\nruntime={ref}\nsdk={ref}\n"


def layer(tree, metadata):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo("metadata")
        data = metadata.encode()
        info.size, info.mode, info.mtime = len(data), 0o644, 0
        tar.addfile(info, io.BytesIO(data))
        root = pathlib.Path(tree)
        for path in sorted(root.rglob("*")):
            ti = tar.gettarinfo(str(path), "files/" + path.relative_to(root).as_posix())
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            ti.mtime = 0
            if ti.isreg():
                with open(path, "rb") as f:
                    tar.addfile(ti, f)
            else:
                tar.addfile(ti)
    tar_bytes = raw.getvalue()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(tar_bytes)
    return buf.getvalue(), "sha256:" + hashlib.sha256(tar_bytes).hexdigest()


def build(tree, ext_id, branch, out_dir, arch="x86_64"):
    ref = f"runtime/{ext_id}/{arch}/{branch}"
    md = metadata_text(ext_id, branch, arch)
    out = pathlib.Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    (out / "blobs" / "sha256").mkdir(parents=True)
    (out / "oci-layout").write_text(json.dumps({"imageLayoutVersion": "1.0.0"}))

    gz, diff_id = layer(tree, md)
    digest, size = bl.add_blob(out, gz)
    installed = sum(p.stat().st_size for p in pathlib.Path(tree).rglob("*") if p.is_file() and not p.is_symlink())
    labels = {
        "org.flatpak.ref": ref,
        "org.flatpak.metadata": md,
        "org.flatpak.subject": f"Oculus {ref}",
        "org.flatpak.download-size": str(size),
        "org.flatpak.installed-size": str(installed),
        "org.flatpak.commit-metadata.xa.metadata": bl.commit_metadata_label(md),
        "org.flatpak.commit-metadata.ostree.ref-binding": bl.ref_binding_label(ref),
    }
    config = {
        "architecture": "amd64", "os": "linux",
        "config": {"Labels": labels},
        "rootfs": {"type": "layers", "diff_ids": [diff_id]},
        "history": [{"created_by": "oculus nvidia gl extension"}],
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
    out.with_name(out.name + ".content-hash").write_text(diff_id.split(":")[1] + "\n")
    return m_digest


def main(argv):
    if len(argv) not in (5, 6):
        print(__doc__, file=sys.stderr)
        return 2
    print(build(*argv[1:]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
