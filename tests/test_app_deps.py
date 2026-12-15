import importlib.util
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


app_deps = load("app_deps", "scripts/app-deps.py")
list_libs = load("list_libs", "runtime/list-libs.py")
publish = load("publish_lanes", "scripts/publish-lanes.py")


class AppDeps(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_links_of_a_real_binary_minus_what_the_app_brings(self):
        python = pathlib.Path(sys.executable).resolve()
        names = app_deps.needed(python)
        self.assertTrue(any(n.startswith(("libc.so", "libpython")) for n in names), names)
        (self.tmp / "bin").mkdir()
        shutil.copy(python, self.tmp / "bin" / "tool")
        (self.tmp / "lib").mkdir()
        (self.tmp / "lib" / names[0]).write_text("the app's own")
        self.assertEqual(app_deps.app_deps(self.tmp), sorted(set(names) - {names[0]}))

    def test_python_modules_tie_an_app_to_that_python(self):
        (self.tmp / "lib" / "python3.15" / "site-packages").mkdir(parents=True)
        self.assertEqual(app_deps.app_deps(self.tmp), ["libpython3.15.so.1.0"])

    def test_runtime_libraries_are_followed_through_links(self):
        lib64 = self.tmp / "lib64"
        lib64.mkdir()
        (lib64 / "libx.so.1.2").write_bytes(b"\x7fELF\x02 one")
        os.symlink("libx.so.1.2", lib64 / "libx.so.1")
        os.symlink("/usr/lib64/libx.so.1", lib64 / "libx.so")
        (lib64 / "script.so").write_text("GROUP ( libx.so.1 )")
        found = list_libs.libraries(str(self.tmp))
        self.assertEqual(sorted(found), ["libx.so", "libx.so.1", "libx.so.1.2"])
        self.assertEqual(len(set(found.values())), 1)

    def test_only_plain_library_names_are_taken_from_a_lane(self):
        source, target = self.tmp / "in", self.tmp / "out"
        for bad in ('{"a": 1}', '["../x"]', '[1]', "nonsense"):
            source.write_text(bad)
            publish.copy_deps(source, target)
            self.assertFalse(target.exists(), bad)
        source.write_text('["libc.so.6"]')
        publish.copy_deps(source, target)
        self.assertEqual(json.loads(target.read_text()), ["libc.so.6"])


if __name__ == "__main__":
    unittest.main()
