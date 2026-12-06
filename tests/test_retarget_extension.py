import base64
import gzip
import hashlib
import importlib.util
import io
import json
import pathlib
import tarfile
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("retarget_extension", ROOT / "scripts" / "retarget-extension.py")
rx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rx)
bl = rx.bl

OPENH264 = """[Runtime]
name=org.fedoraproject.Platform.Codecs.openh264
runtime=org.fedoraproject.Platform/x86_64/f45
sdk=org.fedoraproject.Sdk/x86_64/f45

[Extra Data]
name=libopenh264.so.bz2
uri=http://ciscobinary.openh264.org/libopenh264.so.bz2
"""
GL = OPENH264.split("[Extra Data]")[0].replace("Codecs.openh264", "GL.default")


def make_image(root, metadata):
    root = pathlib.Path(root)
    (root / "blobs" / "sha256").mkdir(parents=True)
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, data in (("metadata", metadata.encode()), ("files/bin/apply_extra", b"#!/bin/sh")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    layer_digest, layer_size = bl.add_blob(root, gzip.compress(raw.getvalue()))
    labels = {"org.flatpak.ref": "runtime/org.fedoraproject.Platform.Codecs.openh264/x86_64/f45",
              "org.flatpak.metadata": metadata, "org.flatpak.commit": "abc",
              "org.flatpak.commit-metadata.xa.metadata": bl.commit_metadata_label(metadata),
              "org.flatpak.commit-metadata.xa.extra-data-sources": "keep-me"}
    config = {"config": {"Labels": labels},
              "rootfs": {"type": "layers", "diff_ids": ["sha256:" + hashlib.sha256(raw.getvalue()).hexdigest()]}}
    cdigest, csize = bl.add_blob(root, json.dumps(config).encode())
    manifest = {"schemaVersion": 2, "config": {"mediaType": bl.MT_CONFIG, "digest": cdigest, "size": csize},
                "layers": [{"mediaType": bl.MT_LAYER, "digest": layer_digest, "size": layer_size}]}
    mdigest, msize = bl.add_blob(root, json.dumps(manifest).encode())
    (root / "index.json").write_text(json.dumps({"manifests": [{"digest": mdigest, "size": msize}]}))
    return layer_digest


class RetargetExtensionTest(unittest.TestCase):
    def test_extra_data_extension_runs_in_the_oculus_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            base_layer = make_image(tmp / "src", OPENH264)
            digest = rx.retarget(tmp / "src", tmp / "out", "27.0")
            manifest = json.loads(bl.blob_path(tmp / "out", digest).read_text())
            self.assertEqual(len(manifest["layers"]), 2)
            self.assertEqual(manifest["layers"][0]["digest"], base_layer)  # Fedora's layer, untouched
            config = json.loads(bl.blob_path(tmp / "out", manifest["config"]["digest"]).read_text())
            self.assertEqual(len(config["rootfs"]["diff_ids"]), 2)
            labels = config["config"]["Labels"]
            meta = labels["org.flatpak.metadata"]
            self.assertIn("name=org.fedoraproject.Platform.Codecs.openh264", meta)  # the extension keeps its name
            self.assertIn("runtime=com.oculusdesktop.Platform/x86_64/27.0", meta)
            self.assertIn("sdk=com.oculusdesktop.Sdk/x86_64/27.0", meta)
            self.assertIn("[Extra Data]", meta)
            self.assertEqual(base64.b64decode(labels["org.flatpak.commit-metadata.xa.metadata"]), meta.encode() + b"\0\0s")
            self.assertEqual(labels["org.flatpak.commit-metadata.xa.extra-data-sources"], "keep-me")
            self.assertEqual(labels["org.flatpak.ref"], "runtime/org.fedoraproject.Platform.Codecs.openh264/x86_64/f45")
            self.assertNotIn("org.flatpak.commit", labels)
            # the new top layer carries the metadata file
            with tarfile.open(bl.blob_path(tmp / "out", manifest["layers"][1]["digest"]), "r:gz") as tar:
                self.assertEqual(tar.extractfile("metadata").read().decode(), meta)

    def test_extensions_without_extra_data_are_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            make_image(tmp / "src", GL)
            self.assertIsNone(rx.retarget(tmp / "src", tmp / "out", "27.0"))
            self.assertFalse((tmp / "out").exists())


if __name__ == "__main__":
    unittest.main()
