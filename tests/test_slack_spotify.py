"""Slack and Spotify: Flathub's packages, which already download the program on the user's machine."""
import os
import subprocess
import unittest

import yaml

from test_pipeline import ROOT, retarget

SLACK = "com.slack.Slack"


def slack():
    """The shape of Flathub's manifest."""
    return {"app-id": SLACK, "base": "org.electronjs.Electron2.BaseApp", "finish-args": ["--share=network"], "modules": [
        {"name": "slack", "sources": [{"type": "extra-data", "url": "https://x.invalid/slack.snap", "sha256": "a",
                                       "size": 1, "filename": "slack.snap"}]}]}


class SlackTest(unittest.TestCase):
    def test_extra_data_stays_and_the_base_app_is_dropped(self):
        manifest = retarget.build(slack(), "27.0", SLACK)[0]
        self.assertNotIn("base", manifest)
        self.assertEqual([m["name"] for m in manifest["modules"]], ["oculus-desktop-name", "slack"])
        self.assertEqual(manifest["modules"][1]["sources"], slack()["modules"][0]["sources"])

    def test_the_stand_in_refuses_a_call_it_does_not_know(self):
        shim = ROOT / "apps" / "overlays" / SLACK / "patch-electron-desktop-filename"
        self.assertTrue(os.access(shim, os.X_OK))
        for args in ([], ["resources/app.asar"], ["--desktop-filename", "a", "--new-flag", "x.asar"]):
            self.assertEqual(subprocess.run([str(shim), *args], capture_output=True).returncode, 2, args)

    def test_neither_is_preinstalled_and_both_follow_flathub(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        for app_id in (SLACK, "com.spotify.Client"):
            self.assertEqual(apps[app_id]["repo"], f"flathub/{app_id}")
            self.assertEqual(apps[app_id]["ref"], "master")
            self.assertFalse(apps[app_id]["default"])


if __name__ == "__main__":
    unittest.main()
