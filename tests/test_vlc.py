"""VLC: Flathub's package on Qt 6, with its libraries from Fedora and no patent-encumbered codecs."""
import os
import pathlib
import subprocess
import tempfile
import unittest

import yaml

from test_pipeline import ROOT, load, retarget

APP = "org.videolan.VLC"
bundle = load("resolve_rpm_bundle", "resolve-rpm-bundle.py")
CHECK = ROOT / "apps" / "checks" / f"{APP}.sh"
BUILT = ["bin/vlc", "bin/vlc.bin", "lib/vlc/plugins/gui/libqt_plugin.so", "lib/vlc/plugins/codec/libavcodec_plugin.so",
         "share/applications/org.videolan.VLC.desktop"]


def overlay():
    return yaml.safe_load((ROOT / "apps" / "overlays" / f"{APP}.yml").read_text())


def upstream():
    """The shape of Flathub's manifest, with every module the overlay removes."""
    removed = [n for n, e in overlay()["modules"].items() if e.get("remove")]
    return {"app-id": APP, "runtime": "org.kde.Platform", "sdk": "org.kde.Sdk",
            "finish-args": ["--socket=x11", "--filesystem=host"],
            "add-extensions": {"org.videolan.VLC.Plugin": {"directory": "share/vlc/extra"}},
            "modules": [{"name": n} for n in removed] + [{"name": "vlc", "config-opts": ["--disable-a52"]}]}


def run_check(files):
    with tempfile.TemporaryDirectory() as tmp:
        for name in files:
            path = pathlib.Path(tmp) / "files" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        return subprocess.run([str(CHECK), tmp], capture_output=True, text=True)


class VlcTest(unittest.TestCase):
    def build(self):
        return retarget.build(upstream(), "27.0", APP)[0]

    def test_only_vlc_is_built_from_source(self):
        modules = self.build()["modules"]
        # The first only writes where Qt is for VLC's configure; nothing is compiled
        self.assertEqual([m["name"] for m in modules], ["qt6-pkgconfig", "vlc"])
        self.assertEqual(modules[0]["buildsystem"], "simple")

    def test_no_patent_encumbered_codecs_are_built(self):
        opts = self.build()["modules"][-1]["config-opts"]
        for opt in ("--disable-x264", "--disable-x265", "--disable-x26410b", "--disable-a52"):
            self.assertIn(opt, opts)
        removed = {n for n, e in overlay()["modules"].items() if e.get("remove")}
        self.assertLessEqual({"x264", "x265", "ffmpeg", "libdvdcss"}, removed)

    def test_qt_comes_from_the_extension_with_the_oculus_theme(self):
        manifest = self.build()
        self.assertEqual(manifest["sdk-extensions"], ["com.oculusdesktop.Sdk.Extension.qt6"])
        self.assertEqual(list(manifest["add-extensions"]), ["com.oculusdesktop.Platform.Qt6"])
        self.assertIn("--env=QT_QPA_PLATFORMTHEME=oculus", manifest["finish-args"])
        self.assertIn("--filesystem=host", manifest["finish-args"])

    def test_the_libraries_and_patches_are_there(self):
        wanted, _, _ = bundle.read_list(ROOT / "apps" / "rpm-bundles" / f"{APP}.txt", "x86_64")
        self.assertFalse([n for n in wanted["x86_64"] if "x264" in n or "x265" in n or "dvdcss" in n])
        for patch in overlay()["modules"]["vlc"]["patches"]:
            self.assertTrue((ROOT / "apps" / "overlays" / APP / patch).is_file(), patch)

    def test_the_check_passes_a_complete_app(self):
        self.assertEqual(run_check(BUILT).returncode, 0)

    def test_the_check_refuses_a_missing_window_or_a_codec(self):
        self.assertIn("libqt_plugin", run_check([f for f in BUILT if "qt" not in f]).stderr)
        self.assertIn("libx264", run_check(BUILT + ["lib/libx264.so.165"]).stderr)

    def test_it_is_not_preinstalled_and_follows_flathub(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertEqual((apps[APP]["repo"], apps[APP]["ref"]), (f"flathub/{APP}", "master"))
        self.assertTrue(apps[APP]["rpm_bundle"])
        self.assertFalse(apps[APP]["default"])
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
        self.assertTrue(contract["watch-finish-args"])


if __name__ == "__main__":
    unittest.main()
