import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_path(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
            "Labels": {"org.flatpak.ref": "app/com.oculusdesktop.calculator/x86_64/stable"}}


class IndexTest(unittest.TestCase):
    def test_index_shape_matches_flatpak_expectations(self):
        index = gen_index.build_index(CFG, ["com.oculusdesktop.calculator"], fake_inspect)
        self.assertEqual(index["Registry"], "https://ghcr.io/")
        entry = index["Results"][0]
        self.assertEqual(entry["Name"], "oculus-desktop/flatpak/com.oculusdesktop.calculator")
        image = entry["Images"][0]
        self.assertEqual(image["Digest"], "sha256:abc")
        self.assertEqual(image["Tags"], ["latest"])
        self.assertEqual(image["Labels"]["org.flatpak.ref"], "app/com.oculusdesktop.calculator/x86_64/stable")
        json.dumps(index)

    def test_image_names_include_apps_recorded_as_built(self):
        names = gen_index.image_names(CFG)
        state = json.loads((gen_index.ROOT / "state" / "versions.json").read_text())["apps"]
        self.assertTrue(state)
        excluded = gen_index.yaml.safe_load((ROOT / "apps" / "excluded.yml").read_text())["excluded"]
        for app_id in state.keys() - set(excluded):
            self.assertIn(app_id.lower(), names)
        self.assertEqual(names[:3], ["com.oculusdesktop.extracodecs", "com.oculusdesktop.platform", "com.oculusdesktop.sdk"])
        self.assertIn("extra-codecs-ext", names)

    def test_unpublished_and_non_flatpak_images_are_skipped(self):
        index = gen_index.build_index(CFG, ["missing-app", "plain-image"], fake_inspect)
        self.assertEqual(index["Results"], [])


class NvidiaGlTest(unittest.TestCase):
    def load_planner(self):
        spec = importlib.util.spec_from_file_location("nvidia_gl_plan", ROOT / "scripts" / "nvidia-gl-plan.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_new_host_version_is_built_and_old_ones_are_kept(self):
        plan = self.load_planner().plan({"script": "x", "versions": ["615.71.10", "620.70.06"]}, ["620.70.10"], "x")
        self.assertEqual(plan["todo"], ["620.70.10"])
        self.assertEqual(plan["keep"], ["615.71.10", "620.70.06", "620.70.10"])

    def test_only_the_newest_versions_are_kept(self):
        state = {"script": "x", "versions": ["610.43.02", "615.71.10", "620.70.06"]}
        plan = self.load_planner().plan(state, ["620.70.10"], "x")
        self.assertNotIn("610.43.02", plan["keep"])
        self.assertEqual(len(plan["keep"]), 3)

    def test_a_changed_build_script_rebuilds_the_shipped_version(self):
        plan = self.load_planner().plan({"script": "old", "versions": ["620.70.10"]}, ["620.70.10"], "new")
        self.assertEqual(plan["todo"], ["620.70.10"])

    def test_a_changed_build_script_leaves_older_published_versions_alone(self):
        # Their RPMs may no longer exist at the script's source, so rebuilding them would fail on every run
        plan = self.load_planner().plan({"script": "old", "versions": ["620.70.10", "620.85.02"]}, ["620.85.02"], "new")
        self.assertEqual(plan["todo"], ["620.85.02"])
        self.assertEqual(plan["keep"], ["620.70.10", "620.85.02"])

    def test_force_rebuilds_every_kept_version(self):
        plan = self.load_planner().plan({"script": "x", "versions": ["620.70.10", "620.85.02"]}, ["620.85.02"], "x", force=True)
        self.assertEqual(plan["todo"], ["620.70.10", "620.85.02"])

    def test_nothing_to_do_when_published_and_unchanged(self):
        plan = self.load_planner().plan({"script": "x", "versions": ["620.70.10"]}, ["620.70.10"], "x")
        self.assertEqual(plan["todo"], [])

    def test_garbage_versions_are_ignored(self):
        plan = self.load_planner().plan({"script": "x", "versions": []}, ["not a version", "620.70.10"], "x")
        self.assertEqual(plan["todo"], ["620.70.10"])

    def test_extension_image_matches_flatpaks_expectations(self):
        import tempfile
        spec = importlib.util.spec_from_file_location("make_extension", ROOT / "nvidia-gl" / "make-extension.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            (tmp / "tree" / "lib").mkdir(parents=True)
            (tmp / "tree" / "lib" / "libGLX_nvidia.so.620.70.10").write_bytes(b"x")
            (tmp / "tree" / "lib" / "libGLX_nvidia.so.0").symlink_to("libGLX_nvidia.so.620.70.10")
            ext = "org.fedoraproject.Platform.GL.nvidia-620-70-10"
            mod.build(tmp / "tree", ext, "f45", tmp / "out.oci")
            idx = json.loads((tmp / "out.oci" / "index.json").read_text())
            manifest = json.loads(mod.bl.blob_path(tmp / "out.oci", idx["manifests"][0]["digest"]).read_text())
            config = json.loads(mod.bl.blob_path(tmp / "out.oci", manifest["config"]["digest"]).read_text())
            labels = config["config"]["Labels"]
            self.assertEqual(labels["org.flatpak.ref"], f"runtime/{ext}/x86_64/f45")
            self.assertIn(f"name={ext}", labels["org.flatpak.metadata"])
            self.assertEqual(len(manifest["layers"]), 1)

    def test_published_versions_are_indexed(self):
        self.assertEqual(gen_index.nvidia_gl_image("620.70.10"), "nvidia-gl-620-70-10")


class ExtraCodecsTest(unittest.TestCase):
    """The opt-in Extra Codecs stub app and its extra-data extension (extra-codecs/make-extra-codecs.py)."""
    SHA = "ab" * 32

    @classmethod
    def setUpClass(cls):
        import tempfile
        try:
            import gi  # noqa: F401  (PyGObject encodes the extra-data GVariant; CI's Fedora container has it)
        except ImportError:
            raise unittest.SkipTest("PyGObject not installed")
        cls.mod = load_path("make_extra_codecs", ROOT / "extra-codecs" / "make-extra-codecs.py")
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = pathlib.Path(cls.tmp.name)
        (tmp / "rpms.json").write_text(json.dumps([
            {"name": "x264-libs", "version": "1", "url": "https://example.invalid/x264.rpm", "sha256": cls.SHA, "size": 123456},
            {"name": "x265-libs", "version": "2", "url": "https://example.invalid/x265.rpm", "sha256": "cd" * 32, "size": 7}]))
        assert cls.mod.main(["x", str(tmp / "rpms.json"), str(tmp / "out")]) == 0
        cls.out = tmp / "out"

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "tmp"):
            cls.tmp.cleanup()

    def labels(self, name):
        bl = self.mod.bl
        idx = json.loads((self.out / name / "index.json").read_text())
        manifest = json.loads(bl.blob_path(self.out / name, idx["manifests"][0]["digest"]).read_text())
        return json.loads(bl.blob_path(self.out / name, manifest["config"]["digest"]).read_text())["config"]["Labels"]

    def test_files_unpacked_into_extra_are_linked_where_flatpak_looks(self):
        import tarfile
        bl = self.mod.bl
        idx = json.loads((self.out / "ext.oci" / "index.json").read_text())
        manifest = json.loads(bl.blob_path(self.out / "ext.oci", idx["manifests"][0]["digest"]).read_text())
        with tarfile.open(bl.blob_path(self.out / "ext.oci", manifest["layers"][0]["digest"])) as tar:
            links = {m.name: m.linkname for m in tar.getmembers() if m.issym()}
        self.assertEqual(links, {"files/lib": "extra/lib", "files/share": "extra/share"})

    def test_extra_data_label_round_trips(self):
        import base64
        from gi.repository import GLib
        label = self.mod.extra_data_label([{"file": "x264-libs.rpm", "size": 123456, "sha256": self.SHA, "url": "https://e/x"}])
        inner = GLib.Variant.new_from_bytes(GLib.VariantType("v"), GLib.Bytes.new(base64.b64decode(label)), False).get_variant()
        name, size, installed, sha, uri = inner.unpack()[0]
        self.assertEqual(bytes(name), b"x264-libs.rpm\0")
        self.assertEqual(int.from_bytes(size.to_bytes(8, "little"), "big"), 123456)   # Flatpak stores the size big-endian
        self.assertEqual(bytes(sha).hex(), self.SHA)
        self.assertEqual(uri, "https://e/x")

    def test_extension_declares_extra_data(self):
        labels = self.labels("ext.oci")
        self.assertEqual(labels["org.flatpak.ref"], "runtime/org.fedoraproject.Platform.Codecs.ExtraCodecs/x86_64/f45")
        meta = labels["org.flatpak.metadata"]
        self.assertIn("[Extra Data]", meta)
        self.assertIn(f"checksum={self.SHA}", meta)
        self.assertIn("name1=x265-libs.rpm", meta)      # entries after the first are numbered
        self.assertIn("org.flatpak.commit-metadata.xa.extra-data-sources", labels)

    def test_stub_app_is_listable_and_pulls_the_extension(self):
        labels = self.labels("app.oci")
        self.assertEqual(labels["org.flatpak.ref"], "app/com.oculusdesktop.ExtraCodecs/x86_64/stable")
        meta = labels["org.flatpak.metadata"]
        self.assertIn("[Extension org.fedoraproject.Platform.Codecs.ExtraCodecs]", meta)
        self.assertIn("autodelete=true", meta)
        appdata = labels["org.freedesktop.appstream.appdata"]
        self.assertIn("<id>com.oculusdesktop.ExtraCodecs</id>", appdata)
        self.assertIn("https://oculusdesktop.com", appdata)
        self.assertIn('type="flatpak"', appdata)

    def test_apply_extra_unpacks_codec_libraries(self):
        import os, shutil, tempfile
        if not shutil.which("tar"):
            self.skipTest("no tar")
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "bin").mkdir()
            (d / "bin" / "bsdtar").write_text('#!/bin/sh\nexec tar "$@"\n')
            (d / "bin" / "bsdtar").chmod(0o755)
            # a fake "rpm" is a tar here, which is all the bsdtar shim reads
            src = d / "src" / "usr" / "lib64" / "ffmpeg"
            src.mkdir(parents=True)
            (src / "libavcodec.so.62").write_text("x")
            (d / "src" / "usr" / "share" / "gstreamer-1.0").mkdir(parents=True)
            run = d / "run"
            run.mkdir()
            subprocess.run(["tar", "-cf", str(run / "x264-libs.rpm"), "-C", str(d / "src"), "usr"], check=True)
            subprocess.run(["sh", str(ROOT / "extra-codecs" / "apply_extra")], cwd=run, check=True,
                           env={**os.environ, "PATH": f"{d / 'bin'}:{os.environ['PATH']}"})
            self.assertTrue((run / "lib" / "libavcodec.so.62").exists())       # lib/ffmpeg/* moved up to lib/
            self.assertFalse((run / "x264-libs.rpm").exists())                  # the downloaded RPMs are removed


class GreenCommitTest(unittest.TestCase):
    """Our own apps are built from the newest commit of main that passed its tests."""

    def resolve(self, runs, commits=("c3", "c2", "c1"), repo="oculus-desktop/oculus-fonts"):
        def gh(path):
            if "/actions/" in path:
                return {"workflow_runs": [{"head_sha": sha, "event": event, "head_repository": {"full_name": source}}
                                          for sha, event, source in runs]}
            if "/commits?" in path:
                return [{"sha": sha} for sha in commits]
            return {"sha": commits[0]}

        with mock.patch.object(check, "gh", gh):
            return check.resolve({"id": "a", "repo": repo, "ref": "main"})[1]

    def test_a_red_or_untested_head_is_passed_over(self):
        ours = "oculus-desktop/oculus-fonts"
        self.assertEqual(self.resolve([("c1", "push", ours), ("c2", "workflow_dispatch", ours)]), "c2")

    def test_pull_request_runs_do_not_count(self):
        runs = [("c3", "pull_request", "oculus-desktop/oculus-fonts"), ("c2", "push", "someone/oculus-fonts"),
                ("c1", "push", "oculus-desktop/oculus-fonts")]
        self.assertEqual(self.resolve(runs), "c1")

    def test_nothing_green_builds_nothing(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.resolve([])

    def test_other_peoples_apps_and_our_recipes_follow_the_head(self):
        self.assertEqual(self.resolve([], repo="elementary/code"), "c3")
        self.assertEqual(self.resolve([], repo="oculus-desktop/flatpak-remote"), "c3")


class UpstreamTest(unittest.TestCase):
    apps = [{"id": "a", "ref": "release"}, {"id": "b", "ref": "master"}]

    def resolver(self, app):
        return "v1", "sha-" + app["id"]

    def decide(self, state, fp="c1", overlay=lambda i: "o1", **kw):
        return check.decide(self.apps, state, self.resolver, fp, overlay=overlay, **kw)

    def test_nothing_changed(self):
        state = {"runtime_content": "c1", "apps": {"a": "sha-a:o1", "b": "sha-b:o1"}}
        self.assertEqual(self.decide(state)["apps"], [])

    def test_only_changed_app_rebuilds(self):
        state = {"runtime_content": "c1", "apps": {"a": "old:o1", "b": "sha-b:o1"}}
        todo = self.decide(state)
        self.assertEqual([a["id"] for a in todo["apps"]], ["a"])
        self.assertEqual(todo["apps"][0]["key"], "sha-a:o1")
        self.assertEqual(todo["runtime_content"], "c1")

    def test_changed_overlay_rebuilds_that_app_only(self):
        state = {"runtime_content": "c1", "apps": {"a": "sha-a:o1", "b": "sha-b:o1"}}
        todo = self.decide(state, overlay=lambda i: "o2" if i == "a" else "o1")
        self.assertEqual([a["id"] for a in todo["apps"]], ["a"])

    def test_known_failure_is_not_retried_until_something_changes(self):
        state = {"runtime_content": "c1", "apps": {"b": "sha-b:o1"}, "failed": {"a": {"key": "sha-a:o1", "fp": "c1"}}}
        self.assertEqual(self.decide(state)["apps"], [])
        # upstream moved on, or we changed the overlay: try again
        state["failed"]["a"]["key"] = "older:o1"
        self.assertEqual([a["id"] for a in self.decide(state)["apps"]], ["a"])
        state["failed"]["a"] = {"key": "sha-a:o1", "fp": "c1"}
        self.assertEqual([a["id"] for a in self.decide(state, overlay=lambda i: "o2")["apps"]], ["a", "b"])

    def test_unresolvable_app_is_skipped_not_fatal(self):
        def resolver(app):
            if app["id"] == "a":
                raise subprocess.CalledProcessError(1, "gh")
            return "v1", "sha-b"
        todo = check.decide(self.apps, {}, resolver, "c1", overlay=lambda i: "o1")
        self.assertEqual([a["id"] for a in todo["apps"]], ["b"])

    def test_runtime_change_rebuilds_everything_including_failures(self):
        state = {"runtime_content": "old", "apps": {"a": "sha-a:o1"}, "failed": {"b": {"key": "sha-b:o1", "fp": "old"}}}
        todo = self.decide(state)
        self.assertEqual(len(todo["apps"]), 2)

    def built(self, **deps):
        return {"runtime_content": "old", "apps": {"a": "sha-a:o1", "b": "sha-b:o1"}, "deps": deps}

    def test_only_apps_using_a_changed_library_rebuild(self):
        state = self.built(a={"libgtk.so": "1", "libc.so": "1"}, b={"libc.so": "1"})
        todo = self.decide(state, libs={"libgtk.so": "2", "libc.so": "1", "libother.so": "9"})
        self.assertEqual([a["id"] for a in todo["apps"]], ["a"])

    def test_a_changed_library_nothing_uses_rebuilds_no_app(self):
        state = self.built(a={"libc.so": "1"}, b={})
        self.assertEqual(self.decide(state, libs={"libc.so": "1", "libother.so": "2"})["apps"], [])

    def test_a_library_that_disappears_rebuilds_its_users(self):
        state = self.built(a={"libold.so.1": "1"}, b={})
        self.assertEqual([a["id"] for a in self.decide(state, libs={"libold.so.2": "1"})["apps"]], ["a"])

    def test_an_app_without_a_record_rebuilds_on_any_runtime_change(self):
        state = self.built(a={"libc.so": "1"})
        self.assertEqual([a["id"] for a in self.decide(state, libs={"libc.so": "1"})["apps"]], ["b"])

    def test_a_failed_library_rebuild_is_not_retried_every_run(self):
        state = self.built(a={"libc.so": "1"}, b={})
        state.update(runtime_content="c1", failed={"a": {"key": "sha-a:o1", "fp": "c1"}})
        self.assertEqual(self.decide(state, libs={"libc.so": "2"})["apps"], [])

    def test_record_keeps_the_hashes_of_what_was_built(self):
        plan = {"runtime_content": "c", "apps": [{"id": "a", "key": "k"}, {"id": "b", "key": "k"}]}
        state = check.record({"deps": {"b": {"libc.so": "0"}}}, plan, {"a", "b"}, set(),
                             {"a": ["libc.so", "libfromsdk.so", "pkgconfig:json", "pkgconfig:its-own"]},
                             {"libc.so": "1", "pkgconfig:json": "2"})
        self.assertEqual(state["deps"], {"a": {"libc.so": "1", "libfromsdk.so": "", "pkgconfig:json": "2"}})

    def test_runtime_inputs_changing_without_content_change_rebuilds_no_apps(self):
        # e.g. an unrelated RPM rebuilt the Pantheon repo image: the runtime is rebuilt but its content is identical
        self.assertTrue(check.runtime_plan({"runtime": "old"}, "new")["runtime"])
        state = {"runtime": "old", "runtime_content": "c1", "apps": {"a": "sha-a:o1", "b": "sha-b:o1"}}
        self.assertEqual(self.decide(state)["apps"], [])

    def test_runtime_unchanged_needs_no_runtime_build(self):
        self.assertFalse(check.runtime_plan({"runtime": "same"}, "same")["runtime"])
        self.assertTrue(check.runtime_plan({"runtime": "same"}, "same", force=True)["runtime"])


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

    def test_fedora_updates_get_their_own_layer_under_ours(self):
        import tarfile, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            base_layer = self.make_base(tmp / "base")
            (tmp / "updates" / "files" / "lib64").mkdir(parents=True)
            (tmp / "updates" / "files" / "lib64" / "libssl.so.4").write_bytes(b"newer")
            (tmp / "delta" / "files").mkdir(parents=True)

            def build(out):
                digest = build_layered.build(tmp / "base", tmp / "delta", "com.oculusdesktop.Platform", "27.0",
                                             tmp / out, updates=tmp / "updates")
                return json.loads(build_layered.blob_path(tmp / out, digest).read_text())

            manifest = build("out")
            self.assertEqual(manifest["layers"][0]["digest"], base_layer)
            self.assertEqual(len(manifest["layers"]), 3)
            with tarfile.open(build_layered.blob_path(tmp / "out", manifest["layers"][1]["digest"])) as tar:
                self.assertNotIn("metadata", tar.getnames())
                self.assertIn("files/lib64/libssl.so.4", tar.getnames())
            config = json.loads(build_layered.blob_path(tmp / "out", manifest["config"]["digest"]).read_text())
            self.assertEqual(len(config["rootfs"]["diff_ids"]), 3)
            self.assertEqual([h["created_by"] for h in config["history"]][1:], ["fedora updates layer", "oculus layer"])
            content = (tmp / "out.content-hash").read_text()

            # A change of ours leaves the updates layer as it was; a change of Fedora's changes what apps build against
            (tmp / "delta" / "files" / "ours").write_bytes(b"x")
            again = build("out2")
            self.assertEqual(again["layers"][1]["digest"], manifest["layers"][1]["digest"])
            (tmp / "updates" / "files" / "lib64" / "libssl.so.4").write_bytes(b"newest")
            build("out3")
            self.assertNotEqual((tmp / "out3.content-hash").read_text(), content)

    def test_the_sdk_holds_the_mount_points_of_our_extensions(self):
        import tarfile, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            self.make_base(tmp / "base")
            (tmp / "delta" / "files").mkdir(parents=True)
            for name, expected in (("com.oculusdesktop.Sdk", True), ("com.oculusdesktop.Platform", False)):
                digest = build_layered.build(tmp / "base", tmp / "delta", name, "27.0", tmp / name)
                manifest = json.loads(build_layered.blob_path(tmp / name, digest).read_text())
                with tarfile.open(build_layered.blob_path(tmp / name, manifest["layers"][-1]["digest"])) as tar:
                    dirs = {m.name for m in tar.getmembers() if m.isdir()}
                for point in ("files/lib/sdk/qt6", "files/lib/sdk/cef"):
                    self.assertEqual(point in dirs, expected, (name, point))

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
            content = (pathlib.Path(str(tmp / "out") + ".content-hash")).read_text().strip()
            self.assertEqual(len(content), 64)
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

    def test_unversioned_fedora_extensions_keep_fedoras_branch(self):
        base = ("[Runtime]\nname=org.fedoraproject.Platform\nruntime=org.fedoraproject.Platform/x86_64/f45\n\n"
                "[Extension org.fedoraproject.Platform.Codecs]\ndirectory=lib64/codecs\n\n"
                "[Extension org.fedoraproject.Platform.GL]\nversions=f45;1.4\n\n"
                "[Extension org.freedesktop.Platform.Other]\ndirectory=x\n")
        text = build_layered.retarget_metadata(base, "com.oculusdesktop.Platform", "27.0")
        self.assertIn("[Extension org.fedoraproject.Platform.Codecs]\nversions=f45\ndirectory=lib64/codecs", text)
        self.assertIn("[Extension org.fedoraproject.Platform.GL]\nversions=f45;1.4", text)
        self.assertEqual(text.count("versions="), 2)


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


class SourceRefTest(unittest.TestCase):
    def test_overlay_source_ref_replaces_the_pinned_commit_with_a_branch(self):
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location("cu", pathlib.Path(__file__).resolve().parent.parent / "scripts" / "check-upstream.py")
        cu = importlib.util.module_from_spec(spec); spec.loader.exec_module(cu)
        pinned = {"id": "com.github.gijsgoudzwaard.image-optimizer", "repo": "x/y", "manifest": "auto", "ref": "8212165", "pinned": "1.0"}
        out = cu.with_source_ref(pinned)
        self.assertEqual(out["ref"], "master")
        self.assertNotIn("pinned", out)
        other = {"id": "com.example.none", "repo": "x/y", "manifest": "auto", "ref": "abc", "pinned": "1.0"}
        self.assertEqual(cu.with_source_ref(other), other)


class ResolvePathTest(unittest.TestCase):
    """An app in a multi-app registry is rebuilt only when commits touch its own directory."""

    def setUp(self):
        self.cu = load("cu_path", "check-upstream.py")
        self.calls = []

        def fake_gh(path):
            self.calls.append(path)
            if "commits?" in path:
                return [{"sha": "aaa111"}]
            return {"sha": "head999"}

        self.cu.gh = fake_gh

    def test_path_resolves_to_the_last_commit_touching_it(self):
        app = {"id": "x.y", "repo": "o/registry", "ref": "main", "path": "registry/x.y"}
        self.assertEqual(self.cu.resolve(app), ("main", "aaa111"))
        self.assertEqual(self.calls, ["repos/o/registry/commits?sha=main&path=registry/x.y&per_page=1"])

    def test_without_path_the_branch_head_is_used(self):
        app = {"id": "x.y", "repo": "o/registry", "ref": "main"}
        self.assertEqual(self.cu.resolve(app), ("main", "head999"))

    def test_a_path_no_commit_touches_is_an_unresolvable_app(self):
        self.cu.gh = lambda path: []
        app = {"id": "x.y", "repo": "o/registry", "ref": "main", "path": "registry/gone"}
        with self.assertRaises(subprocess.CalledProcessError):
            self.cu.resolve(app)

    def test_the_claude_entry_is_scoped_to_its_registry_directory(self):
        import yaml
        apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
        entry = next(a for a in apps if a["id"] == "com.anthropic.ClaudeDesktop")
        self.assertEqual(entry["repo"], "flatpark/flatpark")
        self.assertEqual(entry["path"], "registry/com.anthropic.ClaudeDesktop")
        self.assertTrue(entry["manifest"].startswith(entry["path"] + "/"))
        self.assertFalse(entry["default"])

    def test_the_antigravity_entry_is_scoped_to_its_registry_directory(self):
        import yaml
        apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
        entry = next(a for a in apps if a["id"] == "com.google.AntigravityIDE")
        self.assertEqual(entry["repo"], "flatpark/flatpark")
        self.assertEqual(entry["path"], "registry/com.google.AntigravityIDE")
        self.assertTrue(entry["manifest"].startswith(entry["path"] + "/"))
        self.assertFalse(entry["default"])


class SdkExtensionPointTest(unittest.TestCase):
    base = "[Runtime]\nname=org.fedoraproject.Sdk\nruntime=org.fedoraproject.Platform/x86_64/f45\n"

    def test_each_mirrored_sdk_extension_has_a_point_with_its_branch(self):
        names = build_layered.sdk_extension_names()
        text = build_layered.sdk_extension_points(self.base, names)
        for name in ("rust-stable", "llvm22", "mono6", "golang"):
            self.assertIn(name, names)
        # flatpak-builder reads `version`, not `versions`, from the point named after the extension
        self.assertIn("[Extension org.fedoraproject.Sdk.Extension.rust-stable]\ndirectory=lib/sdk/rust-stable\nversion=f45\n",
                      text)
        self.assertEqual(text.count("\nversion=f45\n"), len(names))


class OverlayTest(unittest.TestCase):
    def setUp(self):
        import importlib.util, tempfile
        spec = importlib.util.spec_from_file_location("retarget", ROOT / "scripts" / "retarget-manifest.py")
        self.rt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.rt)
        self.dir = pathlib.Path(tempfile.mkdtemp())

    def manifest(self, **kw):
        return {"app-id": "x.y", "runtime": "io.elementary.Platform", "runtime-version": "8.2", "sdk": "io.elementary.Sdk",
                "sdk-extensions": ["org.freedesktop.Sdk.Extension.rust-stable"],
                "modules": [{"name": "lib", "sources": []}, {"name": "x.y", "modules": [{"name": "inner", "config-opts": ["-a"]}]}], **kw}

    def test_added_modules_find_their_files_next_to_the_overlay(self):
        (self.dir / "x.y.yml").write_text(
            "add-modules:\n  - name: helper\n    sources:\n      - {type: file, path: helper.sh}\n"
            "      - {type: git, url: 'https://x/y', tag: v1}\n")
        out, _ = self.rt.build(self.manifest(), "27.0", "x.y", self.dir)
        added = out["modules"][0]
        self.assertEqual(added["name"], "helper")
        self.assertEqual(added["sources"][0]["path"], str((self.dir / "x.y" / "helper.sh").resolve()))
        self.assertNotIn("path", added["sources"][1])

    def test_appended_modules_come_last_and_find_their_source_lists(self):
        (self.dir / "x.y").mkdir(exist_ok=True)
        (self.dir / "x.y" / "crates.json").write_text("[]")
        (self.dir / "x.y.yml").write_text("append-modules:\n  - name: tool\n    sources: [crates.json]\n")
        out, _ = self.rt.build(self.manifest(), "27.0", "x.y", self.dir)
        self.assertEqual(out["modules"][-1]["name"], "tool")
        self.assertEqual(out["modules"][-1]["sources"], [str((self.dir / "x.y" / "crates.json").resolve())])

    def test_nothing_is_skipped_automatically(self):
        for version in ("5", "6", "7.1", "8.2"):
            out, reason = self.rt.build(self.manifest(**{"runtime-version": version}), "27.0", overlays_dir=self.dir)
            self.assertIsNone(reason)
            self.assertEqual((out["runtime"], out["sdk"], out["runtime-version"]), (self.rt.PLATFORM, self.rt.SDK, "27.0"))
            self.assertEqual(out["sdk-extensions"], ["org.fedoraproject.Sdk.Extension.rust-stable"])

    def test_fedora_extensions_a_manifest_declares_are_kept(self):
        rust = ["org.fedoraproject.Sdk.Extension.rust-stable"]
        out, _ = self.rt.build(self.manifest(**{"sdk-extensions": rust}), "27.0", overlays_dir=self.dir)
        self.assertEqual(out["sdk-extensions"], rust)

    def test_sdk_extensions_without_a_fedora_one_are_dropped(self):
        out, _ = self.rt.build(self.manifest(**{"sdk-extensions": [
            "org.freedesktop.Sdk.Extension.toolchain-i386", "org.freedesktop.Sdk.Extension.openjdk17"]}), "27.0",
            overlays_dir=self.dir)
        self.assertNotIn("sdk-extensions", out)

    def test_replace_overwrites_module_keys_outright(self):
        (self.dir / "x.y.yml").write_text("""
modules:
  lib:
    replace: {buildsystem: meson, sources: [{type: archive, url: new.tar.xz}]}
""")
        m = self.manifest()
        m["modules"][0]["sources"] = [{"type": "archive", "url": "old.tar.gz"}]
        out, _ = self.rt.build(m, "27.0", "x.y", self.dir)
        lib = out["modules"][0]
        self.assertEqual(lib["sources"], [{"type": "archive", "url": "new.tar.xz"}])
        self.assertEqual(lib["buildsystem"], "meson")

    def test_included_module_files_are_inlined_so_overlays_can_edit_them(self):
        (self.dir / "sub").mkdir()
        (self.dir / "sub" / "inc.yml").write_text("name: inc\nsources:\n  - {type: file, path: a.txt}\n")
        mods = self.rt.inline_includes(["sub/inc.yml", {"name": "own"}], self.dir)
        self.assertEqual([m["name"] for m in mods], ["inc", "own"])
        self.assertEqual(mods[0]["sources"][0]["path"], str((self.dir / "sub" / "a.txt").resolve()))

    def test_replace_sources_swaps_matching_sources_whatever_the_version(self):
        (self.dir / "x.y.yml").write_text("""
modules:
  lib:
    replace-sources:
      - match: "lxml-"
        with: {type: file, url: new/lxml-6.tar.gz}
""")
        m = self.manifest()
        m["modules"][0]["sources"] = [{"type": "file", "url": "a/lxml-4.7.1.tar.gz"}, {"type": "file", "url": "a/other.whl"}]
        out, _ = self.rt.build(m, "27.0", "x.y", self.dir)
        self.assertEqual([s["url"] for s in out["modules"][0]["sources"]], ["new/lxml-6.tar.gz", "a/other.whl"])

    def test_keep_bundled_opts_a_module_out_of_the_fedora_replacement(self):
        (self.dir / "x.y.yml").write_text("keep-bundled: [lib]\n")
        m = self.manifest()
        m["modules"][0]["sources"] = [{"type": "archive", "url": "a/lib-1.2.tar.gz"}]
        versions = {"libfedora": (1, 4, 0)}
        orig = self.rt.load_overlay
        self.rt.load_overlay = lambda path: ({"lib": [{"packages": ["libfedora"]}]} if path.name == "fedora-modules.yml" else orig(path))
        try:
            out, _ = self.rt.build(m, "27.0", "x.y", self.dir, versions=versions)
        finally:
            self.rt.load_overlay = orig
        self.assertIn("lib", [mod["name"] for mod in out["modules"]])

    def test_default_and_app_overlays_merge(self):
        (self.dir / "_default.yml").write_text("set: {build-options: {env: {A: '1'}}}\n")
        (self.dir / "x.y.yml").write_text("""
set: {build-options: {env: {B: '2'}}, finish-args: [--share=network]}
modules:
  lib: {remove: true}
  inner: {config-opts: [-b], patches: [fix.patch]}
add-modules: [{name: extra}]
""")
        out, reason = self.rt.build(self.manifest(), "27.0", "x.y", self.dir)
        self.assertIsNone(reason)
        self.assertEqual(out["build-options"]["env"], {"A": "1", "B": "2"})
        self.assertEqual(out["finish-args"], ["--share=network"])
        names = [m["name"] for m in out["modules"]]
        self.assertEqual(names, ["extra", "x.y"])
        inner = out["modules"][1]["modules"][0]
        self.assertEqual(inner["config-opts"], ["-a", "-b"])
        self.assertTrue(inner["sources"][0]["path"].endswith("x.y/fix.patch"))

    def test_config_opts_can_be_removed(self):
        (self.dir / "x.y.yml").write_text("modules:\n  inner: {remove-config-opts: ['-a'], config-opts: ['-c']}\n")
        out, _ = self.rt.build(self.manifest(), "27.0", "x.y", self.dir)
        self.assertEqual(out["modules"][1]["modules"][0]["config-opts"], ["-c"])

    def versions(self, **pkgs):
        return {k.replace("_", "-"): self.rt.version_tuple(v) for k, v in pkgs.items()}

    def lib_manifest(self, tag):
        m = self.manifest()
        m["modules"] = [{"name": "libical", "sources": [{"type": "git", "url": "https://x/libical", "tag": tag}]}] + m["modules"]
        return m

    def test_any_version_option_replaces_an_unversioned_source(self):
        mapping = {"a": [{"packages": ["foo"], "any-version": True}], "b": [{"packages": ["foo"]}]}
        def mod(name):
            return {"name": name, "sources": [{"type": "git", "url": "https://x/foo.git", "commit": "abc"}]}
        found = self.rt.fedora_replacements([mod("a"), mod("b")], mapping, self.versions(foo="0.30"))
        self.assertIn("a", found)
        self.assertNotIn("b", found)

    def test_same_minor_option_accepts_an_older_patch_level(self):
        import tempfile, pathlib
        mapping = {"eds": [{"packages": ["evolution-data-server"], "same-minor": True}],
                   "strict": [{"packages": ["evolution-data-server"]}]}
        def mod(name, tag):
            return {"name": name, "sources": [{"type": "archive", "url": f"https://x/{name}-{tag}.tar.xz"}]}
        v = self.versions(evolution_data_server="3.62.1")
        found = self.rt.fedora_replacements([mod("eds", "3.62.2"), mod("strict", "3.62.2")], mapping, v)
        self.assertIn("eds", found)
        self.assertNotIn("strict", found)
        self.assertNotIn("eds", self.rt.fedora_replacements([mod("eds", "3.64.0")], mapping, v))

    def test_bundled_library_replaced_by_same_or_newer_fedora_one(self):
        v = self.versions(libical="3.0.20", libical_devel="3.0.20", libical_glib="3.0.20", libical_glib_devel="3.0.20")
        out, _ = self.rt.build(self.lib_manifest("v3.0.16"), "27.0", overlays_dir=self.dir, versions=v)
        self.assertNotIn("libical", [m["name"] for m in out["modules"]])
        out, _ = self.rt.build(self.lib_manifest("v3.0.20"), "27.0", overlays_dir=self.dir, versions=v)  # same version
        self.assertNotIn("libical", [m["name"] for m in out["modules"]])

    def test_bundled_library_kept_when_fedora_is_older_other_major_or_absent(self):
        v = self.versions(libical="3.0.20", libical_devel="3.0.20", libical_glib="3.0.20", libical_glib_devel="3.0.20")
        for tag, ver in (("v3.1.0", v), ("v2.0.0", v), ("v4.0.0", v), ("v3.0.16", self.versions(libical="3.0.20"))):
            out, _ = self.rt.build(self.lib_manifest(tag), "27.0", overlays_dir=self.dir, versions=ver)
            self.assertIn("libical", [m["name"] for m in out["modules"]], tag)

    def test_unpinned_module_is_kept(self):
        m = self.lib_manifest("v3.0.16")
        m["modules"][0]["sources"] = [{"type": "git", "url": "https://x/libical", "branch": "master"}]
        v = self.versions(libical="3.0.20", libical_devel="3.0.20", libical_glib="3.0.20", libical_glib_devel="3.0.20")
        out, _ = self.rt.build(m, "27.0", overlays_dir=self.dir, versions=v)
        self.assertIn("libical", [mod["name"] for mod in out["modules"]])

    def test_explicit_skip(self):
        (self.dir / "x.y.yml").write_text("skip: needs rust nightly\n")
        out, reason = self.rt.build(self.manifest(), "27.0", "x.y", self.dir)
        self.assertEqual((out, reason), (None, "needs rust nightly"))


class SharedOverlayFilesTest(unittest.TestCase):
    """Overlay sources fall back to apps/overlays/_shared/ when the app's own directory does not have them."""

    def test_a_source_missing_from_the_app_directory_resolves_to_the_shared_file(self):
        retarget = load_path("retarget_shared", ROOT / "scripts" / "retarget-manifest.py")
        module = {"name": "m", "sources": [{"type": "file", "path": "oculus-host-exec"}]}
        retarget.absolutize_sources(module, ROOT / "apps" / "overlays" / "com.example.NoSuchApp")
        self.assertEqual(module["sources"][0]["path"], str(retarget.SHARED / "oculus-host-exec"))

    def test_the_apps_own_file_wins(self):
        import tempfile
        retarget = load_path("retarget_shared2", ROOT / "scripts" / "retarget-manifest.py")
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "oculus-host-exec").write_text("own")
            module = {"name": "m", "sources": [{"type": "file", "path": "oculus-host-exec"}]}
            retarget.absolutize_sources(module, pathlib.Path(tmp))
            self.assertEqual(module["sources"][0]["path"], str(pathlib.Path(tmp).resolve() / "oculus-host-exec"))

    def test_the_claude_overlay_resolves_the_shared_helper(self):
        retarget = load_path("retarget_shared3", ROOT / "scripts" / "retarget-manifest.py")
        module = {"name": "oculus-host-exec", "sources": [{"type": "file", "path": "oculus-host-exec"}]}
        retarget.absolutize_sources(module, ROOT / "apps" / "overlays" / "com.anthropic.ClaudeDesktop")
        self.assertTrue(pathlib.Path(module["sources"][0]["path"]).is_file())

    def test_the_antigravity_overlay_resolves_the_shared_helper(self):
        retarget = load_path("retarget_shared4", ROOT / "scripts" / "retarget-manifest.py")
        module = {"name": "oculus-host-exec", "sources": [{"type": "file", "path": "oculus-host-exec"}]}
        retarget.absolutize_sources(module, ROOT / "apps" / "overlays" / "com.google.AntigravityIDE")
        self.assertTrue(pathlib.Path(module["sources"][0]["path"]).is_file())

class OverlayHashSwitchesTest(unittest.TestCase):
    """apps.yml build switches (file_exec, native, ...) rebuild the app; plain fields such as notes do not."""

    def hashes(self, entry):
        import tempfile
        import yaml
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "apps").mkdir()
            (root / "scripts").mkdir()
            (root / "scripts" / "file-exec.py").write_text("x")
            (root / "apps" / "apps.yml").write_text(yaml.safe_dump({"apps": [dict(id="a", repo="o/a", **entry)]}))
            old = check.ROOT
            check.ROOT = root
            try:
                return check.overlay_hash("a")
            finally:
                check.ROOT = old

    def test_switch_changes_hash_but_notes_do_not(self):
        base = self.hashes({})
        self.assertEqual(base, self.hashes({"notes": "anything", "default": True}))
        self.assertNotEqual(base, self.hashes({"file_exec": True}))


class PublishRaceTest(unittest.TestCase):
    """Push and scheduled runs overlap: none may publish something older over what another run published."""

    PUBLISHING = ("pipeline", "android-images", "extensions", "extra-codecs", "fedora-apps", "nvidia-gl", "proton-ge")

    def workflow(self, name):
        import yaml
        return yaml.safe_load((ROOT / ".github" / "workflows" / f"{name}.yml").read_text())

    def test_no_job_uses_the_commit_that_queued_the_run(self):
        for name in self.PUBLISHING:
            for job_name, job in self.workflow(name)["jobs"].items():
                for step in job.get("steps", []):
                    with_ = step.get("with") or {}
                    if step.get("uses", "").startswith("actions/checkout@") and "repository" not in with_:
                        self.assertIn(with_.get("ref"), ("${{ github.ref }}", "main"), f"{name}.yml: {job_name}")

    def test_publishing_jobs_take_turns_and_none_is_dropped(self):
        jobs = self.workflow("pipeline")["jobs"]
        groups = {"runtime": "publish-runtime-${{ matrix.kind }}", "i386": "publish-i386", "publish": "publish-apps",
                  "service-apps": "publish-service-apps"}
        self.assertEqual({n for n, j in jobs.items() if j.get("environment") == "publish"}, set(groups))
        for name, group in groups.items():
            self.assertEqual(jobs[name]["concurrency"], {"group": group, "queue": "max"}, name)

    def test_an_app_plan_says_when_it_was_started(self):
        now = [1000]

        def decide(*args, **kwargs):
            now[0] += 500  # resolving the apps takes a while
            return {"runtime_content": "c", "apps": []}

        out = io.StringIO()
        with mock.patch.object(check, "decide", decide), mock.patch.object(check, "load_apps", lambda: []), \
                mock.patch.object(check, "platform_libs", lambda: {}), \
                mock.patch.object(check.time, "time", lambda: now[0]), contextlib.redirect_stdout(out):
            check.main(["check-upstream.py", "apps"])
        self.assertEqual(json.loads(out.getvalue())["planned_at"], 1000)

    def test_publish_records_are_committed_with_the_signatures(self):
        import shutil, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            env = {"PATH": os.environ["PATH"], "HOME": str(tmp), "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}

            def git(*args, cwd=tmp / "work"):
                return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout

            git("init", "-q", "--bare", "-b", "main", str(tmp / "origin"), cwd=tmp)
            git("clone", "-q", str(tmp / "origin"), str(tmp / "work"), cwd=tmp)
            (tmp / "work" / "scripts").mkdir()
            shutil.copy(ROOT / "scripts" / "commit-signatures.sh", tmp / "work" / "scripts")
            git("add", "scripts")
            git("commit", "-qm", "init")
            git("push", "-q", "origin", "HEAD:main")
            # No signing key here, so there are records and no signatures
            (tmp / "work" / "state" / "published").mkdir(parents=True)
            (tmp / "work" / "state" / "published" / "x.y").write_text("100\n")
            subprocess.run([str(tmp / "work" / "scripts" / "commit-signatures.sh")], env=env, check=True)
            self.assertEqual(git("show", "main:state/published/x.y", cwd=tmp / "origin"), "100\n")


if __name__ == "__main__":
    unittest.main()
