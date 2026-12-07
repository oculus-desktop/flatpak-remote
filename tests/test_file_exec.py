"""scripts/file-exec.py: launchers that pass files (%F), so online-account files reach the sandbox via the portal."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "file-exec.py"
LAUNCHER = "[Desktop Entry]\nExec=app %U\n\n[Desktop Action New]\nExec=app --new %U\n"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], capture_output=True, text=True)


class FileExecTest(unittest.TestCase):
    def test_source_launcher_is_rewritten_but_not_its_actions(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d, "data")
            f.mkdir()
            (f / "app.desktop.in").write_text(LAUNCHER)
            self.assertEqual(run(d, "app").returncode, 0)
            text = (f / "app.desktop.in").read_text()
            self.assertIn("Exec=app %F\n", text)
            self.assertIn("Exec=app --new %U", text)

    def test_lowercase_u_becomes_lowercase_f(self):
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "a.desktop").write_text("[Desktop Entry]\nExec=viewer %u\n")
            self.assertEqual(run(d, "a").returncode, 0)
            self.assertIn("Exec=viewer %f", pathlib.Path(d, "a.desktop").read_text())

    def test_tarball_apps_get_a_module_that_edits_the_installed_launcher(self):
        with tempfile.TemporaryDirectory() as d:
            m = pathlib.Path(d, "m.json")
            m.write_text(json.dumps({"modules": [{"name": "x"}]}))
            self.assertEqual(run(d, "org.gnome.X", m).returncode, 0)
            last = json.loads(m.read_text())["modules"][-1]
            self.assertEqual(last["name"], "file-exec")
            self.assertIn("/app/share/applications/org.gnome.X.desktop", last["build-commands"][0])

    def test_dbus_activation_is_dropped_because_it_sends_raw_uris(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d, "a.desktop")
            f.write_text("[Desktop Entry]\nExec=app %U\nDBusActivatable=true\n")
            self.assertEqual(run(d, "a").returncode, 0)
            self.assertNotIn("DBusActivatable", f.read_text())
        awk = [c for c in json.loads(self.module_manifest())["modules"][-1]["build-commands"] if c.startswith("awk")][0]
        out = subprocess.run(["sh", "-c", awk.split(" > ")[0].replace("/app/share/applications/org.gnome.X.desktop", "/dev/stdin")],
                             input="[Desktop Entry]\nExec=app %u\nDBusActivatable=true\n", capture_output=True, text=True).stdout
        self.assertEqual(out, "[Desktop Entry]\nExec=app %f\n")

    def module_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            m = pathlib.Path(d, "m.json")
            m.write_text(json.dumps({"modules": []}))
            run(d, "org.gnome.X", m)
            return m.read_text()

    def test_fails_when_nothing_matches(self):
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "a.desktop").write_text("[Desktop Entry]\nExec=app\n")
            self.assertNotEqual(run(d, "a").returncode, 0)


if __name__ == "__main__":
    unittest.main()
