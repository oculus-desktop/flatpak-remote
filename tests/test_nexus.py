"""Nexus Launcher on the Oculus remote: the recipe keeps its narrow sandbox, and its pins agree with each other."""
import json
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
        self.assertEqual(filesystems, {"~/Games/Xodus Nexus:create", "/run/media", "/media", "/var/mnt:ro",
                                       "xdg-data/applications:create", "xdg-desktop"})
        talk = {a.split("=", 1)[1] for a in self.args if a.startswith("--talk-name=")}
        self.assertEqual(talk, {"org.freedesktop.secrets", "org.freedesktop.Notifications",
                                "org.kde.StatusNotifierWatcher", "com.oculusdesktop.AppBridge"})
        self.assertFalse([a for a in self.args if a.startswith(("--socket=session-bus", "--socket=system-bus"))])

    def test_the_bundled_backend_describes_the_source_that_is_built(self):
        info = json.loads((RECIPE / "bundled.json").read_text())
        source = self.git("nexus-backend")
        self.assertEqual(source["commit"], info["commit"])
        self.assertEqual(source["tag"], f"backend-v{info['version']}")

    def test_the_metainfo_names_the_release_that_is_built(self):
        metainfo = (RECIPE / f"{APP}.metainfo.xml").read_text()
        newest = re.search(r'<release version="([^"]+)"', metainfo).group(1)
        self.assertEqual(self.git("nexus")["tag"], f"v{newest}")

    def test_the_generated_sources_are_included(self):
        self.assertIn("cargo-sources.json", self.modules["nexus-backend"]["sources"])
        self.assertIn("npm-sources.json", self.modules["nexus"]["sources"])

    def test_the_shared_proton_is_offered_where_the_launcher_looks(self):
        self.assertEqual(self.manifest["add-extensions"]["com.oculusdesktop.Gaming.Proton-GE"]["directory"], "share/proton-ge")
        self.assertIn("/app/share/compatibilitytools.d/GE-Proton", " ".join(self.manifest["cleanup-commands"]))
        self.assertIn("NEXUS_SHARED_PROTON=/app/share/compatibilitytools.d/GE-Proton\n", (RECIPE / "nexus-launcher.sh").read_text())
        self.assertIn({"type": "patch", "path": "shared-proton.patch"}, self.modules["nexus"]["sources"])

    def test_it_is_offered_not_preinstalled(self):
        apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
        entry = next(a for a in apps if a["id"] == APP)
        self.assertFalse(entry["default"])
        self.assertTrue(entry["rpm_bundle"])
        self.assertEqual(entry["manifest"], f"apps/recipes/{APP}/{APP}.yml")


if __name__ == "__main__":
    unittest.main()
