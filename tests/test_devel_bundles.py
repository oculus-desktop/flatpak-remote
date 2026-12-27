"""The unpacker VLC and OBS share: Fedora's -devel packages moved from /usr into /app."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_pipeline import ROOT

SCRIPTS = [ROOT / "apps" / "rpm-bundles" / f"{i}.sh" for i in ("org.videolan.VLC", "com.obsproject.Studio")]


def body(path):
    return [line for line in path.read_text().splitlines() if line and not line.startswith("#")]


class DevelBundleTest(unittest.TestCase):
    def test_both_apps_unpack_alike(self):
        self.assertEqual(body(SCRIPTS[0]), body(SCRIPTS[1]))

    def test_paths_links_and_swig_are_moved_into_app(self):
        if not shutil.which("bsdtar"):
            self.skipTest("needs bsdtar")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            usr = tmp / "pkg" / "usr"
            (usr / "lib64" / "pkgconfig").mkdir(parents=True)
            (usr / "share" / "swig" / "4.3.0").mkdir(parents=True)
            (usr / "share" / "swig" / "4.3.0" / "swig.swg").write_text("x")
            (usr / "lib64" / "pkgconfig" / "a.pc").write_text(
                "prefix=/usr\nlibdir=/usr/lib64\nCflags: -I/usr/include/a\nLibs: -L/usr/lib64 -la\n")
            os.symlink("libplatform.so.1", usr / "lib64" / "libplatform.so")
            (usr / "lib64" / "libown.so").write_text("x")
            (usr / "lib64" / "cmake" / "own").mkdir(parents=True)
            (usr / "lib64" / "cmake" / "own" / "ownTargets.cmake").write_text(
                'IMPORTED_LOCATION "/usr/lib64/libown.so"\nLINK "/usr/lib64/libssl.so;/usr/lib64/libown.so"\n'
                'IMPORTED_LOCATION "${_IMPORT_PREFIX}/lib64/libown.so"\n')
            work = tmp / "work"
            work.mkdir()
            # bsdtar reads a tar archive as it reads an RPM
            subprocess.run(["bsdtar", "-cf", str(work / "a.x86_64.rpm"), "-C", str(tmp / "pkg"), "usr"], check=True)
            app = tmp / "app"
            subprocess.run(["bash", str(SCRIPTS[0])], cwd=work, check=True, env={**os.environ, "APP": str(app)})
            pc = (app / "lib" / "pkgconfig" / "a.pc").read_text()
            self.assertEqual(pc, f"prefix={app}\nlibdir={app}/lib64\nCflags: -I{app}/include/a\nLibs: -L{app}/lib -la\n")
            self.assertEqual(os.readlink(app / "lib" / "libplatform.so"), "/usr/lib64/libplatform.so.1")
            self.assertTrue((app / "share" / "swig" / "lib" / "swig.swg").is_file())
            # The library that moved is followed; the Platform's stays where it is
            self.assertEqual((app / "lib" / "cmake" / "own" / "ownTargets.cmake").read_text(),
                             f'IMPORTED_LOCATION "{app}/lib/libown.so"\nLINK "/usr/lib64/libssl.so;{app}/lib/libown.so"\n'
                             'IMPORTED_LOCATION "${_IMPORT_PREFIX}/lib/libown.so"\n')


if __name__ == "__main__":
    unittest.main()
