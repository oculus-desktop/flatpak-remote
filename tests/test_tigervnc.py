"""TigerVNC Viewer: Flathub's package, with FLTK and PAM from Fedora instead of built from source."""
import unittest

import yaml

from test_pipeline import ROOT, load, retarget

APP = "org.tigervnc.vncviewer"
bundle = load("resolve_rpm_bundle", "resolve-rpm-bundle.py")

PNG_FLAG = "-DCMAKE_CXX_FLAGS=-lpng16"


def upstream():
    """The shape of Flathub's manifest."""
    return {"app-id": APP, "runtime": "org.freedesktop.Platform", "sdk": "org.freedesktop.Sdk",
            "finish-args": ["--persist=vnc", "--share=ipc", "--share=network", "--socket=x11"], "modules": [
                {"name": "fltk", "buildsystem": "cmake-ninja"}, {"name": "pam", "buildsystem": "meson"},
                {"name": "vncviewer", "buildsystem": "cmake-ninja", "config-opts": [PNG_FLAG]}]}


class TigerVncTest(unittest.TestCase):
    def test_only_the_viewer_is_built_from_source(self):
        manifest = retarget.build(upstream(), "27.0", APP)[0]
        self.assertEqual([m["name"] for m in manifest["modules"]], ["vncviewer"])
        self.assertNotIn(PNG_FLAG, manifest["modules"][0]["config-opts"])
        self.assertEqual(manifest["finish-args"], upstream()["finish-args"])

    def test_fltk_and_pam_come_from_fedora(self):
        wanted, _, _ = bundle.read_list(ROOT / "apps" / "rpm-bundles" / f"{APP}.txt", "x86_64")
        self.assertEqual(wanted, {"x86_64": ["fltk1.3", "fltk1.3-devel", "pam-devel"]})

    def test_it_is_not_preinstalled_and_follows_flathub(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertEqual(apps[APP]["repo"], f"flathub/{APP}")
        self.assertEqual(apps[APP]["ref"], "master")
        self.assertTrue(apps[APP]["rpm_bundle"])
        self.assertFalse(apps[APP]["default"])

    def test_its_contract_watches_the_permissions(self):
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
        self.assertTrue(contract["watch-finish-args"])
        self.assertIn("vncviewer", contract["watch-modules"])


if __name__ == "__main__":
    unittest.main()
