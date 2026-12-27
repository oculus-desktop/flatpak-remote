"""OBS Studio: upstream's manifest on the Qt 6 and CEF extensions, with Fedora's libraries and no x264."""
import pathlib
import subprocess
import tempfile
import unittest

import yaml

from test_pipeline import ROOT, load, retarget

APP = "com.obsproject.Studio"
bundle = load("resolve_rpm_bundle", "resolve-rpm-bundle.py")
CHECK = ROOT / "apps" / "checks" / f"{APP}.sh"
OVERLAY = ROOT / "apps" / "overlays" / APP
PREBUILT = ["obs-deps-buildstream-base", "obs-deps-buildstream-devel", "obs-deps-buildstream-devtools",
            "obs-deps-buildstream-qt", "cef"]
CORE = "lib/obs-modules/core"
BUILT = ["bin/obs-bin", f"{CORE}/obs-browser.so", f"{CORE}/obs-browser-page", f"{CORE}/linux-pipewire.so",
         f"{CORE}/obs-ffmpeg.so", "lib/obs-plugins/linux-vkcapture.so", "bin/obs-gamecapture"]


def upstream():
    """The shape of upstream's build-aux manifest."""
    return {"id": APP, "runtime": "org.freedesktop.Platform", "sdk": "org.freedesktop.Sdk", "command": "obs",
            "finish-args": ["--socket=wayland", "--filesystem=host"],
            "add-extensions": {"com.obsproject.Studio.Plugin": {"directory": "plugins"},
                               "org.freedesktop.LinuxAudio.Plugins": {"directory": "extensions/Plugins"}},
            "modules": [{"name": n, "buildsystem": "simple"} for n in PREBUILT] + [
                {"name": "obs", "buildsystem": "cmake-ninja", "config-opts": ["-DCEF_ROOT_DIR=/app/cef"],
                 "secret-opts": ["-DTWITCH_HASH=$TWITCH_HASH"]}]}


def run_check(files, launcher="exec zypak-wrapper /app/bin/obs-bin"):
    with tempfile.TemporaryDirectory() as tmp:
        for name in [*files, "bin/obs"]:
            path = pathlib.Path(tmp) / "files" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(launcher if name == "bin/obs" else "x")
        return subprocess.run([str(CHECK), tmp], capture_output=True, text=True)


class ObsTest(unittest.TestCase):
    def build(self):
        return retarget.build(upstream(), "27.0", APP)[0]

    def test_nothing_prebuilt_is_unpacked(self):
        self.assertEqual([m["name"] for m in self.build()["modules"]], ["obs", "obs-vkcapture", "oculus-launcher"])

    def test_the_build_options_replace_upstreams(self):
        obs = self.build()["modules"][0]
        self.assertIn("-DENABLE_BROWSER=ON", obs["config-opts"])
        self.assertNotIn("-DCEF_ROOT_DIR=/app/cef", obs["config-opts"])
        self.assertEqual(obs["secret-opts"], [])

    def test_it_builds_against_the_extensions_cef_api(self):
        major = (ROOT / "runtime" / "cef-branch.env").read_text().split("CEF_BRANCH=")[1].split()[0]
        self.assertIn(f"-DCEF_API_VERSION={major}00", self.build()["modules"][0]["config-opts"])

    def test_qt_and_cef_come_from_the_extensions(self):
        manifest = self.build()
        self.assertEqual(manifest["sdk-extensions"],
                         ["com.oculusdesktop.Sdk.Extension.qt6", "com.oculusdesktop.Sdk.Extension.cef"])
        self.assertEqual(set(manifest["add-extensions"]), {
            "org.freedesktop.LinuxAudio.Plugins", "com.oculusdesktop.Platform.Qt6", "com.oculusdesktop.Platform.Cef"})
        self.assertIn("--env=QT_QPA_PLATFORMTHEME=oculus", manifest["finish-args"])

    def test_openh264_stands_in_for_x264(self):
        overlay = yaml.safe_load((ROOT / "apps" / "overlays" / f"{APP}.yml").read_text())
        self.assertIn("openh264-fallback.patch", overlay["modules"]["obs"]["patches"])
        self.assertIn("SIMPLE_ENCODER_OPENH264", (OVERLAY / "openh264-fallback.patch").read_text())

    def test_the_system_theme_follows_the_desktop(self):
        self.assertIn("&QGuiApplication::paletteChanged", (OVERLAY / "oculus-theme.patch").read_text())

    def test_the_patches_and_launcher_are_there(self):
        overlay = yaml.safe_load((ROOT / "apps" / "overlays" / f"{APP}.yml").read_text())
        for patch in overlay["modules"]["obs"]["patches"]:
            self.assertTrue((OVERLAY / patch).is_file(), patch)
        launcher = (OVERLAY / "obs-oculus.sh").read_text()
        self.assertIn("ZYPAK_CEF_LIBRARY_PATH=/app/extensions/cef/lib64/libcef.so", launcher)
        self.assertIn("ZYPAK_ZYGOTE_STRATEGY_SPAWN=0", launcher)

    def test_the_browser_source_keeps_chromiums_sandbox(self):
        self.assertIn("+\tsettings.no_sandbox = false;", (OVERLAY / "cef-sandbox.patch").read_text())

    def test_no_x264_is_built_or_bundled(self):
        self.assertIn("-add_core_module(obs-x264)", (OVERLAY / "no-x264.patch").read_text())
        wanted, _, _ = bundle.read_list(ROOT / "apps" / "rpm-bundles" / f"{APP}.txt", "x86_64")
        self.assertFalse([n for n in wanted["x86_64"] if "x264" in n or "x265" in n])

    def test_the_check_passes_a_complete_app(self):
        self.assertEqual(run_check(BUILT).returncode, 0)

    def test_the_check_refuses_codecs_bundled_toolkits_and_no_sandbox(self):
        for extra in ("lib/obs-plugins/obs-x264.so", "lib/libcef.so", "lib/libQt6Core.so.6"):
            self.assertNotEqual(run_check(BUILT + [extra]).returncode, 0, extra)
        self.assertIn("zypak", run_check(BUILT, launcher="exec obs").stderr)
        self.assertNotEqual(run_check(BUILT[1:]).returncode, 0)

    def test_it_is_not_preinstalled_and_follows_releases(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertEqual((apps[APP]["repo"], apps[APP]["ref"]), ("obsproject/obs-studio", "release"))
        self.assertTrue(apps[APP]["rpm_bundle"])
        self.assertFalse(apps[APP]["default"])
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
        self.assertTrue(contract["watch-finish-args"])


if __name__ == "__main__":
    unittest.main()
