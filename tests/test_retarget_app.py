import gzip
import hashlib
import importlib.util
import io
import json
import pathlib
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("retarget_app", ROOT / "scripts" / "retarget-app.py")
ra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ra)
bl = ra.bl

FIREFOX = """[Application]
name=org.mozilla.firefox
runtime=org.fedoraproject.Platform/x86_64/f45
sdk=org.fedoraproject.Sdk/x86_64/f45
command=firefox

[Context]
shared=ipc;network;

[Extension org.mozilla.firefox.Locale]
directory=share/runtime/locale
"""
APPDATA = """<?xml version="1.0" encoding="UTF-8"?>
<components version="0.8" origin="flatpak">
  <component type="desktop">
    <id>org.mozilla.firefox.desktop</id>
    <name>Firefox</name>
    <bundle type="flatpak" runtime="org.fedoraproject.Platform/x86_64/f45" sdk="org.fedoraproject.Sdk/x86_64/f45">app/org.mozilla.firefox/x86_64/stable</bundle>
  </component>
</components>
"""


def make_image(root, metadata=FIREFOX, appdata=APPDATA):
    root = pathlib.Path(root)
    (root / "blobs" / "sha256").mkdir(parents=True)
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, data in (("metadata", metadata.encode()), ("files/bin/firefox", b"#!/bin/sh")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    layer_digest, layer_size = bl.add_blob(root, gzip.compress(raw.getvalue()))
    labels = {"org.flatpak.ref": "app/org.mozilla.firefox/x86_64/stable", "org.flatpak.metadata": metadata,
              "org.flatpak.commit": "abc", "org.flatpak.commit-metadata.xa.metadata": bl.commit_metadata_label(metadata),
              "org.freedesktop.appstream.appdata": appdata}
    config = {"config": {"Labels": labels},
              "rootfs": {"type": "layers", "diff_ids": ["sha256:" + hashlib.sha256(raw.getvalue()).hexdigest()]}}
    cdigest, csize = bl.add_blob(root, json.dumps(config).encode())
    manifest = {"schemaVersion": 2, "config": {"mediaType": bl.MT_CONFIG, "digest": cdigest, "size": csize},
                "layers": [{"mediaType": bl.MT_LAYER, "digest": layer_digest, "size": layer_size}]}
    mdigest, msize = bl.add_blob(root, json.dumps(manifest).encode())
    (root / "index.json").write_text(json.dumps({"manifests": [{"digest": mdigest, "size": msize}]}))
    return layer_digest


class RetargetAppTest(unittest.TestCase):
    def retarget(self, tmp, **kw):
        base_layer = make_image(tmp / "src", **kw)
        digest = ra.retarget(tmp / "src", tmp / "out", "27.0")
        manifest = json.loads(bl.blob_path(tmp / "out", digest).read_text())
        config = json.loads(bl.blob_path(tmp / "out", manifest["config"]["digest"]).read_text())
        return base_layer, manifest, config["config"]["Labels"]

    def test_app_runs_on_the_oculus_runtime_and_fedoras_layer_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            base_layer, manifest, labels = self.retarget(tmp)
            self.assertEqual(manifest["layers"][0]["digest"], base_layer)
            self.assertEqual(len(manifest["layers"]), 2)
            meta = labels["org.flatpak.metadata"]
            self.assertIn("name=org.mozilla.firefox", meta)
            self.assertIn("runtime=com.oculusdesktop.Platform/x86_64/27.0", meta)
            self.assertIn("sdk=com.oculusdesktop.Sdk/x86_64/27.0", meta)
            self.assertIn("shared=ipc;network;", meta)                       # permissions are Fedora's
            self.assertIn("[Extension org.mozilla.firefox.Locale]", meta)
            self.assertEqual(labels["org.flatpak.ref"], "app/org.mozilla.firefox/x86_64/stable")
            self.assertNotIn("org.flatpak.commit", labels)

    def test_new_layer_has_the_metadata_and_the_policy_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            _, manifest, labels = self.retarget(tmp)
            with tarfile.open(bl.blob_path(tmp / "out", manifest["layers"][1]["digest"]), "r:gz") as tar:
                self.assertEqual(tar.extractfile("metadata").read().decode(), labels["org.flatpak.metadata"])
                placeholder = tar.extractfile("files/lib64/firefox/distribution/policies.json").read()
            # sets nothing for anyone the flatpak patch doesn't bind a policy for
            self.assertEqual(json.loads(placeholder), {"policies": {}})

    def test_chromium_placeholder_is_an_empty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            meta = FIREFOX.replace("org.mozilla.firefox", "org.chromium.Chromium")
            _, manifest, _ = self.retarget(tmp, metadata=meta)
            with tarfile.open(bl.blob_path(tmp / "out", manifest["layers"][1]["digest"]), "r:gz") as tar:
                member = tar.getmember("files/chromium/policies/policies/managed")
                self.assertTrue(member.isdir())

    def test_appstream_gets_the_marker_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, labels = self.retarget(pathlib.Path(tmp))
            values = ET.fromstring(labels["org.freedesktop.appstream.appdata"]).findall(
                ".//custom/value[@key='com.oculusdesktop.bypasses-parental-controls']")
            self.assertEqual([v.text for v in values], ["web"])
            bundle = ET.fromstring(labels["org.freedesktop.appstream.appdata"]).find(".//bundle")
            self.assertEqual(bundle.get("runtime"), "com.oculusdesktop.Platform/x86_64/27.0")
            self.assertEqual(bundle.get("sdk"), "com.oculusdesktop.Sdk/x86_64/27.0")
            again = ra.mark_appdata(labels["org.freedesktop.appstream.appdata"])
            self.assertEqual(again.count("bypasses-parental-controls"), 1)

    def test_an_app_that_is_not_a_browser_gets_no_placeholder_and_no_marker(self):
        for app_id in sorted(ra.NO_POLICY):
            with self.subTest(app_id), tempfile.TemporaryDirectory() as tmp:
                tmp = pathlib.Path(tmp)
                _, manifest, labels = self.retarget(tmp, metadata=FIREFOX.replace("org.mozilla.firefox", app_id))
                with tarfile.open(bl.blob_path(tmp / "out", manifest["layers"][1]["digest"]), "r:gz") as tar:
                    self.assertEqual(tar.getnames(), ["metadata"])
                appdata = labels["org.freedesktop.appstream.appdata"]
                self.assertNotIn("bypasses-parental-controls", appdata)
                self.assertNotIn("<custom", appdata)
                self.assertIn('runtime="com.oculusdesktop.Platform/x86_64/27.0"', appdata)
                self.assertIn("runtime=com.oculusdesktop.Platform/x86_64/27.0", labels["org.flatpak.metadata"])

    def test_a_translation_extension_is_copied_unchanged(self):
        locale = "[Runtime]\nname=org.libreoffice.LibreOffice.Locale\nruntime=org.fedoraproject.Platform/x86_64/f45\n"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            make_image(tmp / "src", metadata=locale)
            source = json.loads((tmp / "src" / "index.json").read_text())["manifests"][0]["digest"]
            self.assertEqual(ra.retarget(tmp / "src", tmp / "out", "27.0"), source)
            self.assertEqual({p.relative_to(tmp / "out"): p.read_bytes() for p in (tmp / "out").rglob("*") if p.is_file()},
                             {p.relative_to(tmp / "src"): p.read_bytes() for p in (tmp / "src").rglob("*") if p.is_file()})

    def test_an_app_without_a_placeholder_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            make_image(tmp / "src", metadata=FIREFOX.replace("org.mozilla.firefox", "org.example.Other"))
            with self.assertRaises(SystemExit):
                ra.retarget(tmp / "src", tmp / "out", "27.0")

    def test_every_listed_app_is_accounted_for_and_browsers_have_a_flatpak_policy_entry(self):
        listed = [line.split()[1] for line in (ROOT / "apps" / "fedora-apps.txt").read_text().splitlines()
                  if line.strip() and not line.startswith("#")]
        patch = (ROOT.parent / "packages" / "specs" / "oculus-flatpak" / "oculus-flatpak-browser-policy.patch").read_text()
        for app_id in ra.PLACEHOLDERS:
            self.assertIn(f'"{app_id}"', patch)
        self.assertEqual(sorted(listed), sorted([*ra.PLACEHOLDERS, *ra.NO_POLICY, *ra.EXTENSIONS]))


if __name__ == "__main__":
    unittest.main()
