"""Zoom: Flathub's package, which already downloads the program on the user's machine."""
import unittest

import yaml

from test_pipeline import ROOT, retarget

ZOOM = "us.zoom.Zoom"


def upstream():
    """The shape of Flathub's manifest."""
    return {"app-id": ZOOM, "base": "org.electronjs.Electron2.BaseApp", "finish-args": ["--share=network"], "modules": [
        {"name": "krb5"}, {"name": "glu"}, {"name": "media-keys"},
        {"name": "zoom", "sources": [{"type": "extra-data", "url": "https://x.invalid/zoom.tar.xz", "sha256": "a",
                                      "size": 1, "filename": "zoom.tar.xz"}]}]}


class ZoomTest(unittest.TestCase):
    def test_extra_data_stays_and_the_base_app_is_dropped(self):
        manifest = retarget.build(upstream(), "27.0", ZOOM)[0]
        self.assertNotIn("base", manifest)
        self.assertEqual([m["name"] for m in manifest["modules"]], ["glu", "media-keys", "zoom"])
        self.assertEqual(manifest["modules"][-1]["sources"], upstream()["modules"][-1]["sources"])

    def test_it_is_not_preinstalled_and_follows_flathub(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertEqual(apps[ZOOM]["repo"], f"flathub/{ZOOM}")
        self.assertEqual(apps[ZOOM]["ref"], "master")
        self.assertFalse(apps[ZOOM]["default"])

    def test_its_contract_watches_the_permissions(self):
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{ZOOM}.yml").read_text())
        self.assertTrue(contract["watch-finish-args"])
        self.assertIn("zoom", contract["watch-modules"])


if __name__ == "__main__":
    unittest.main()
