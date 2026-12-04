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

    def test_runtime_change_rebuilds_everything(self):
        state = {"runtime": "old", "apps": {"a": "sha-a", "b": "sha-b"}}
        todo = check.decide(self.apps, state, self.resolver, "fp")
        self.assertTrue(todo["runtime"])
        self.assertEqual(len(todo["apps"]), 2)


class FingerprintTest(unittest.TestCase):
    def test_fingerprint_covers_nested_runtime_files(self):
        # runtime/ contains directories (overlay/), which must not break hashing
        self.assertEqual(len(check.runtime_fingerprint()), 64)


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
