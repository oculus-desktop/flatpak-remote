"""What Steam added to the pipeline: strict overlays, extra data, package bundles, the extra images and the checks."""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_pipeline import CFG, ROOT, check, gen_index, load, retarget

APP = "com.valvesoftware.Steam"


class StrictOverlayTest(unittest.TestCase):
    manifest = {"add-extensions": {"a.b": {}}, "modules": [{"name": "steam", "sources": []}]}

    def test_everything_named_exists(self):
        retarget.check_strict(self.manifest, {"modules": {"steam": {}}, "remove-keys": ["add-extensions/a.b", "base"]})

    def test_a_module_or_extension_upstream_dropped_fails(self):
        for overlay, name in (({"modules": {"gone": {}}}, "gone"), ({"extra-data": {"gone": {}}}, "gone"),
                              ({"remove-keys": ["add-extensions/c.d"]}, "c.d")):
            with self.assertRaisesRegex(SystemExit, name):
                retarget.check_strict(self.manifest, overlay)

    def test_remove_keys_takes_one_entry_out_of_a_mapping(self):
        out = retarget.apply_overlay({"add-extensions": {"a": 1, "b": 2}}, {"remove-keys": ["add-extensions/a"]},
                                     pathlib.Path("."))
        self.assertEqual(out["add-extensions"], {"b": 2})


class ExtraDataTest(unittest.TestCase):
    def modules(self):
        return [{"name": "steam", "sources": [{"type": "archive", "url": "https://x.invalid/s.tgz", "sha256": "ab"},
                                              {"type": "file", "path": "p"}]}]

    def test_download_moves_to_the_users_machine(self):
        modules = self.modules()
        retarget.add_extra_data(modules, {"steam": {"filename": "s.tgz", "drop-source": True}}, lambda url: 42)
        sources = modules[0]["sources"]
        self.assertEqual([s["type"] for s in sources], ["file", "extra-data"])
        self.assertEqual(sources[1], {"type": "extra-data", "filename": "s.tgz", "url": "https://x.invalid/s.tgz",
                                      "sha256": "ab", "size": 42})

    def test_a_module_without_a_download_fails(self):
        with self.assertRaises(SystemExit):
            retarget.add_extra_data([{"name": "steam", "sources": []}], {"steam": {"filename": "s"}}, lambda url: 1)


class BundleTest(unittest.TestCase):
    apps = [{"id": "s", "ref": "master", "rpm_bundle": True}]

    def decide(self, state, bundles):
        return check.decide(self.apps, state, lambda a: ("v", "sha"), "c1", overlay=lambda i: "o", bundles=bundles)["apps"]

    def test_a_new_fedora_package_rebuilds_the_app(self):
        state = {"runtime_content": "c1", "apps": {"s": "sha:o:b1"}}
        self.assertEqual(self.decide(state, {"s": "b1"}), [])
        self.assertEqual([a["key"] for a in self.decide(state, {"s": "b2"})], ["sha:o:b2"])

    def test_without_a_lock_the_app_is_not_built(self):
        self.assertEqual(self.decide({"runtime_content": "c1"}, None), [])

    def test_the_i386_extension_follows_its_packages(self):
        self.assertEqual(check.compat_fingerprint("a"), check.compat_fingerprint("a"))
        self.assertNotEqual(check.compat_fingerprint("a"), check.compat_fingerprint("b"))


class IndexTest(unittest.TestCase):
    def test_steams_extensions_are_listed(self):
        names = gen_index.image_names(CFG)
        for name in ("com.valvesoftware.steam", "com.oculusdesktop.platform.compat.i386", "extra-codecs-i386-ext",
                     "openh264-i386-ext", "proton-ge-ext", "com.oculusdesktop.gaming.proton-ge"):
            self.assertIn(name, names)

    def test_every_nvidia_version_has_a_32_bit_image(self):
        names = gen_index.image_names(CFG)
        versions = json.loads((ROOT / "state" / "nvidia-gl.json").read_text())["versions"]
        for version in versions:
            self.assertIn(gen_index.nvidia_gl_image(version, bits=32), names)


@unittest.skipUnless(shutil.which("readelf"), "binutils not installed")
class ElfCheckTest(unittest.TestCase):
    def test_a_missing_library_is_reported(self):
        elf = load("check_elf", "check-elf-deps.py")
        binary = pathlib.Path(sys.executable).resolve()
        bits = elf.elf_class(binary)
        needed = elf.needed(binary)
        self.assertTrue(needed)
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(binary, pathlib.Path(tmp) / "program")
            self.assertEqual(sorted(lib for _, lib in elf.missing(tmp, [], bits)), sorted(needed))
            self.assertEqual(elf.missing(tmp, [], bits, allow=needed), [])


class AppCheckTest(unittest.TestCase):
    def run_check(self, ld_conf):
        with tempfile.TemporaryDirectory() as tmp:
            app = pathlib.Path(tmp)
            (app / "files" / "etc").mkdir(parents=True)
            (app / "files" / "etc" / "ld.so.conf").write_text(ld_conf)
            (app / "metadata").write_text("[Application]\n")
            names = app / "names"
            names.write_text("libc.so.6\n")
            return subprocess.run([str(ROOT / "apps" / "checks" / f"{APP}.sh"), tmp],
                                  env={"I386_SONAMES": str(names), "PATH": "/usr/bin:/bin"}, capture_output=True).returncode

    def test_freedesktop_paths_fail_the_build(self):
        self.assertEqual(self.run_check("/app/lib/i386-linux-gnu\n"), 0)
        self.assertNotEqual(self.run_check("/app/lib/x86_64-linux-gnu\n"), 0)


if __name__ == "__main__":
    unittest.main()
