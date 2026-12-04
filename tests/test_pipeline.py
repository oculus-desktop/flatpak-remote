import importlib.util
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_layered = None


def load_runtime(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "runtime" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_layered = load_runtime("build_layered", "build-layered.py")
gen_index = load("gen_index", "gen-index.py")
check = load("check_upstream", "check-upstream.py")
retarget = load("retarget", "retarget-manifest.py")

CFG = {"REGISTRY_HOST": "ghcr.io", "REGISTRY_NS": "oculus-desktop/flatpak", "ARCH": "x86_64",
       "FEDORA_RELEASE": "45", "PAGES_URL": "https://example.github.io/r"}


def fake_inspect(ref, raw=False):
    if "missing" in ref:
        raise subprocess.CalledProcessError(1, "skopeo")
    if "plain" in ref:
        return {"Digest": "sha256:aa", "Labels": {}, "Architecture": "amd64", "Os": "linux"}
    if raw:
        return {"mediaType": "application/vnd.oci.image.manifest.v1+json"}
    return {"Digest": "sha256:abc", "Architecture": "amd64", "Os": "linux",
            "Labels": {"org.flatpak.ref": "app/io.elementary.calculator/x86_64/stable"}}


class IndexTest(unittest.TestCase):
    def test_index_shape_matches_flatpak_expectations(self):
        index = gen_index.build_index(CFG, ["io.elementary.calculator"], fake_inspect)
        self.assertEqual(index["Registry"], "https://ghcr.io/")
        entry = index["Results"][0]
        self.assertEqual(entry["Name"], "oculus-desktop/flatpak/io.elementary.calculator")
        image = entry["Images"][0]
        self.assertEqual(image["Digest"], "sha256:abc")
        self.assertEqual(image["Tags"], ["latest"])
        self.assertEqual(image["Labels"]["org.flatpak.ref"], "app/io.elementary.calculator/x86_64/stable")
        json.dumps(index)

    def test_unpublished_and_non_flatpak_images_are_skipped(self):
        index = gen_index.build_index(CFG, ["missing-app", "plain-image"], fake_inspect)
        self.assertEqual(index["Results"], [])


class UpstreamTest(unittest.TestCase):
    apps = [{"id": "a", "ref": "release"}, {"id": "b", "ref": "master"}]

    def resolver(self, app):
        return "v1", "sha-" + app["id"]

    def test_nothing_changed(self):
        state = {"runtime": "fp", "apps": {"a": "sha-a", "b": "sha-b"}}
        self.assertEqual(check.decide(self.apps, state, self.resolver, "fp")["apps"], [])

    def test_only_changed_app_rebuilds(self):
        state = {"runtime": "fp", "apps": {"a": "old", "b": "sha-b"}}
        todo = check.decide(self.apps, state, self.resolver, "fp")
        self.assertEqual([a["id"] for a in todo["apps"]], ["a"])
        self.assertFalse(todo["runtime"])

    def test_unresolvable_app_is_skipped_not_fatal(self):
        def resolver(app):
            if app["id"] == "a":
                raise subprocess.CalledProcessError(1, "gh")
            return "v1", "sha-b"
        todo = check.decide(self.apps, {}, resolver, "fp")
        self.assertEqual([a["id"] for a in todo["apps"]], ["b"])

    def test_runtime_change_rebuilds_everything(self):
        state = {"runtime": "old", "apps": {"a": "sha-a", "b": "sha-b"}}
        todo = check.decide(self.apps, state, self.resolver, "fp")
        self.assertTrue(todo["runtime"])
        self.assertEqual(len(todo["apps"]), 2)


class FingerprintTest(unittest.TestCase):
    def test_fedora_base_digest_changes_fingerprint(self):
        import os
        os.environ["FEDORA_BASE_DIGESTS"] = "sha256:a sha256:b"
        first = check.runtime_fingerprint()
        os.environ["FEDORA_BASE_DIGESTS"] = "sha256:a sha256:c"
        try:
            self.assertNotEqual(first, check.runtime_fingerprint())
        finally:
            del os.environ["FEDORA_BASE_DIGESTS"]

    def test_fingerprint_covers_nested_runtime_files(self):
        # runtime/ contains directories (overlay/), which must not break hashing
        self.assertEqual(len(check.runtime_fingerprint()), 64)


BASE_METADATA = """[Runtime]
name=org.fedoraproject.Platform
runtime=org.fedoraproject.Platform/x86_64/f45
sdk=org.fedoraproject.Sdk/x86_64/f45

[Extension org.fedoraproject.Platform.GL]
versions=f45;1.4
"""


class LayeredImageTest(unittest.TestCase):
    def make_base(self, root):
        import gzip, hashlib, io, tarfile
        root = pathlib.Path(root)
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as tar:
            for name, data in (("metadata", BASE_METADATA.encode()), ("files/bin/bash", b"bash")):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        layer = gzip.compress(raw.getvalue())
        diff_id = "sha256:" + hashlib.sha256(raw.getvalue()).hexdigest()
        layer_digest, layer_size = build_layered.add_blob(root, layer)
        config = {"config": {"Labels": {"org.flatpak.ref": "runtime/org.fedoraproject.Platform/x86_64/f45",
                                        "org.flatpak.commit": "abc", "org.flatpak.installed-size": "1"}},
                  "rootfs": {"type": "layers", "diff_ids": [diff_id]}}
        cdigest, csize = build_layered.add_blob(root, json.dumps(config).encode())
        manifest = {"schemaVersion": 2, "config": {"mediaType": build_layered.MT_CONFIG, "digest": cdigest, "size": csize},
                    "layers": [{"mediaType": build_layered.MT_LAYER, "digest": layer_digest, "size": layer_size}]}
        mdigest, msize = build_layered.add_blob(root, json.dumps(manifest).encode())
        (root / "index.json").write_text(json.dumps({"manifests": [{"digest": mdigest, "size": msize}]}))
        return layer_digest

    def test_base_layer_is_kept_and_oculus_layer_added(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            base_layer = self.make_base(tmp / "base")
            (tmp / "delta" / "files" / "lib64").mkdir(parents=True)
            (tmp / "delta" / "files" / "lib64" / "libgranite-7.so.7").write_bytes(b"granite")
            digest = build_layered.build(tmp / "base", tmp / "delta", "com.oculusdesktop.Platform", "27.0", tmp / "out")

            manifest = json.loads(build_layered.blob_path(tmp / "out", digest).read_text())
            self.assertEqual(len(manifest["layers"]), 2)
            self.assertEqual(manifest["layers"][0]["digest"], base_layer)  # Fedora's layer, untouched
            config = json.loads(build_layered.blob_path(tmp / "out", manifest["config"]["digest"]).read_text())
            self.assertEqual(len(config["rootfs"]["diff_ids"]), 2)
            labels = config["config"]["Labels"]
            self.assertEqual(labels["org.flatpak.ref"], "runtime/com.oculusdesktop.Platform/x86_64/27.0")
            self.assertNotIn("org.flatpak.commit", labels)
            self.assertIn("name=com.oculusdesktop.Platform", labels["org.flatpak.metadata"])
            import base64
            xa = base64.b64decode(labels["org.flatpak.commit-metadata.xa.metadata"])
            self.assertEqual(xa, labels["org.flatpak.metadata"].encode() + b"\0\0s")
            self.assertEqual(base64.b64decode(labels["org.flatpak.commit-metadata.ostree.ref-binding"]),
                             b"runtime/com.oculusdesktop.Platform/x86_64/27.0\0" + bytes([47]) + b"\0as")

    def test_metadata_keeps_fedora_extensions_and_retargets_runtime_lines(self):
        text = build_layered.retarget_metadata(BASE_METADATA, "com.oculusdesktop.Sdk", "27.0")
        self.assertIn("name=com.oculusdesktop.Sdk", text)
        self.assertIn("runtime=com.oculusdesktop.Platform/x86_64/27.0", text)
        self.assertIn("sdk=com.oculusdesktop.Sdk/x86_64/27.0", text)
        self.assertIn("[Extension org.fedoraproject.Platform.GL]\nversions=f45;1.4", text)


class TreeDeltaTest(unittest.TestCase):
    def test_only_new_or_changed_paths_are_kept(self):
        import os, tempfile
        spec = importlib.util.spec_from_file_location("tree_delta", ROOT / "runtime" / "tree-delta.py")
        tree_delta = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tree_delta)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            for side in ("base", "new"):
                (tmp / side / "bin").mkdir(parents=True)
                (tmp / side / "bin" / "same").write_text("x")
                (tmp / side / "empty").write_text("")
                os.symlink("same", tmp / side / "bin" / "link")
            (tmp / "new" / "bin" / "changed").write_text("new")
            (tmp / "base" / "bin" / "changed").write_text("old")
            (tmp / "new" / "bin" / "added").write_text("a")
            (tmp / "new" / "lib" / "sysimage").mkdir(parents=True)
            (tmp / "new" / "lib" / "sysimage" / "rpmdb").write_text("db")
            tree_delta.main(["x", str(tmp / "base"), str(tmp / "new"), str(tmp / "out")])
            kept = sorted(p.relative_to(tmp / "out").as_posix() for p in (tmp / "out").rglob("*") if not p.is_dir())
            self.assertEqual(kept, ["bin/added", "bin/changed"])


class RetargetTest(unittest.TestCase):
    def test_runtime_sdk_and_version_replaced(self):
        m = retarget.retarget({"app-id": "x", "runtime": "io.elementary.Platform", "sdk": "io.elementary.Sdk",
                               "runtime-version": "9.1", "base": "foo"}, "27.0")
        self.assertEqual(m["runtime"], "com.oculusdesktop.Platform")
        self.assertEqual(m["sdk"], "com.oculusdesktop.Sdk")
        self.assertEqual(m["runtime-version"], "27.0")
        self.assertNotIn("base", m)


if __name__ == "__main__":
    unittest.main()
