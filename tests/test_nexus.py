"""Nexus Launcher on the Oculus remote: the recipe keeps its narrow sandbox, and its pins agree with each other."""
import re
import unittest

import yaml

from test_pipeline import ROOT

APP = "org.xodusgaming.nexus"
RECIPE = ROOT / "apps" / "recipes" / APP


class NexusTest(unittest.TestCase):
    def setUp(self):
        self.manifest = yaml.safe_load((RECIPE / f"{APP}.yml").read_text())
        self.modules = {m["name"]: m for m in self.manifest["modules"]}
        self.args = self.manifest["finish-args"]

    def git(self, module):
        return next(s for s in self.modules[module]["sources"] if isinstance(s, dict) and s["type"] == "git")

    def test_no_home_and_no_way_to_the_host(self):
        filesystems = {a.split("=", 1)[1] for a in self.args if a.startswith("--filesystem=")}
        self.assertEqual(filesystems, {"~/Games/Xodus Nexus:create", "xdg-data/applications:create", "xdg-desktop"})
        talk = {a.split("=", 1)[1] for a in self.args if a.startswith("--talk-name=")}
        self.assertEqual(talk, {"org.freedesktop.Notifications", "org.kde.StatusNotifierWatcher"})
        self.assertFalse([a for a in self.args if a.startswith(("--socket=session-bus", "--socket=system-bus"))])

    def test_the_launcher_is_told_the_backend_that_is_built(self):
        patch = (RECIPE / "native-signin.patch").read_text()
        version = re.search(r'BACKEND_VERSION: &str = "([^"]+)"', patch).group(1)
        self.assertEqual(self.git("nexus-backend")["tag"], f"nexus-backend-v{version}")

    def test_the_metainfo_names_the_release_that_is_built(self):
        metainfo = (RECIPE / f"{APP}.metainfo.xml").read_text()
        newest = re.search(r'<release version="([^"]+)"', metainfo).group(1)
        self.assertEqual(self.git("nexus")["tag"], f"native-v{newest}")

    def test_the_generated_sources_are_included(self):
        self.assertIn("cargo-sources.json", self.modules["nexus-backend"]["sources"])
        self.assertIn("launcher-sources.json", self.modules["nexus"]["sources"])

    def test_the_sign_in_window_is_built_and_used(self):
        self.assertIn({"type": "file", "path": "signin/nexus-signin.vala"}, self.modules["nexus-signin"]["sources"])
        self.assertIn({"type": "patch", "path": "native-signin.patch"}, self.modules["nexus"]["sources"])
        self.assertIn('const SIGNIN: &str = "/app/bin/nexus-signin";', (RECIPE / "native-signin.patch").read_text())

    def test_the_sign_in_window_goes_nowhere_else(self):
        # The same hosts upstream trusts (core_auth_protocol.rs)
        source = (RECIPE / "signin" / "nexus-signin.vala").read_text()
        hosts = source.split("HOSTS = {", 1)[1].split("}", 1)[0]
        self.assertEqual(set(re.findall(r'"([^"]+)"', hosts)), {
            "login.live.com", "account.live.com", "login.microsoftonline.com", "login.microsoft.com",
            "account.microsoft.com", "sisu.xboxlive.com"})

    def test_it_is_offered_not_preinstalled(self):
        apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
        entry = next(a for a in apps if a["id"] == APP)
        self.assertFalse(entry["default"])
        self.assertTrue(entry["rpm_bundle"])
        self.assertEqual(entry["manifest"], f"apps/recipes/{APP}/{APP}.yml")


if __name__ == "__main__":
    unittest.main()
