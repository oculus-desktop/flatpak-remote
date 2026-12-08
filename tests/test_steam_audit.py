"""The audit library that lets our loader find the Steam runtimes' libraries (apps/overlays)."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_pipeline import ROOT

SOURCE = ROOT / "apps" / "overlays" / "com.valvesoftware.Steam" / "multiarch-audit.c"


@unittest.skipUnless(shutil.which("gcc"), "needs a C compiler")
class MultiarchAuditTest(unittest.TestCase):
    """A library in a directory the loader does not search stands in for one the shared ld.so.cache has lost."""

    def test_found_only_with_the_audit_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            hidden = tmp / "runtime"
            hidden.mkdir()
            (tmp / "lib.c").write_text("int answer(void) { return 0; }\n")
            (tmp / "main.c").write_text("int answer(void); int main(void) { return answer(); }\n")

            def gcc(*args):
                subprocess.run(["gcc", *map(str, args)], check=True)

            gcc("-shared", "-fPIC", "-o", hidden / "liboculustest.so", tmp / "lib.c")
            gcc("-o", tmp / "main", tmp / "main.c", "-L", hidden, "-loculustest")
            gcc("-Wall", "-Werror", "-shared", "-fPIC", f'-DLIBRARY_DIR="{hidden}"', "-o", tmp / "audit.so", SOURCE)

            env = {k: v for k, v in os.environ.items() if k not in ("LD_LIBRARY_PATH", "LD_AUDIT")}
            run = lambda **extra: subprocess.run([str(tmp / "main")], env={**env, **extra}, capture_output=True)
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual(run(LD_AUDIT=str(tmp / "audit.so")).returncode, 0)
