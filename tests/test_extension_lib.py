"""What every Fedora-package extension gets on the way out (scripts/extension-lib.sh)"""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class FinishExtensionTest(unittest.TestCase):
    def test_no_setuid_or_setgid_file_is_packed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "tree"
            (tree / "lib64").mkdir(parents=True)
            sandbox = tree / "lib64" / "chrome-sandbox"
            sandbox.write_text("x")
            sandbox.chmod(0o6755)
            # The packer is not under test: note the modes it would see
            fake = Path(tmp) / "bin"
            fake.mkdir()
            (fake / "python3").write_text('#!/bin/sh\nstat -c %a "$2/lib64/chrome-sandbox"\n')
            (fake / "python3").chmod(0o755)
            run = subprocess.run(
                ["bash", "-euc", '. "$ext_root/scripts/extension-lib.sh"; finish_extension "$1" org.example.Ext out 1',
                 "-", str(tree)],
                env={**os.environ, "ext_root": str(ROOT), "PATH": f"{fake}:{os.environ['PATH']}"},
                capture_output=True, text=True, check=True)
            self.assertEqual(run.stdout.splitlines()[0], "755")
            self.assertEqual(stat.S_IMODE(sandbox.stat().st_mode), 0o755)


if __name__ == "__main__":
    unittest.main()
