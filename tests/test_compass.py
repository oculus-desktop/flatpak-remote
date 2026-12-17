"""MongoDB Compass: Flathub's package, built on the Oculus runtime in place of the Electron BaseApp."""
import pathlib
import subprocess
import tempfile
import unittest

import yaml

from test_pipeline import ROOT, load, retarget

APP = "com.mongodb.Compass"
CHECK = ROOT / "apps" / "checks" / f"{APP}.sh"
contract_check = load("check_contract", "check-contract.py")

LAUNCHER = "zypak-wrapper '/app/main/MongoDB Compass' \"$@\""


def compass():
    """The shape of Flathub's manifest"""
    return {"app-id": APP, "base": "org.electronjs.Electron2.BaseApp", "base-version": "26.08",
            "runtime": "org.freedesktop.Platform", "runtime-version": "26.08", "sdk": "org.freedesktop.Sdk",
            "sdk-extensions": ["org.freedesktop.Sdk.Extension.node24"], "command": "run.sh",
            "finish-args": ["--share=network", "--filesystem=home", "--talk-name=org.freedesktop.secrets"],
            "modules": [{"name": "run", "buildsystem": "simple", "build-commands": ["install -Dm755 -t /app/bin/ run.sh"],
                         "sources": [{"type": "script", "dest-filename": "run.sh", "commands": [LAUNCHER]}]},
                        {"name": "compass", "buildsystem": "simple", "build-commands": ["mkdir /app/main"],
                         "sources": [{"type": "archive", "url": "https://x.invalid/compass.tar.gz", "sha256": "a"}]}]}


class CompassTest(unittest.TestCase):
    def test_the_base_app_is_dropped_and_the_modules_stay(self):
        manifest = retarget.build(compass(), "27.0", APP)[0]
        self.assertNotIn("base", manifest)
        self.assertEqual(manifest["runtime"], "com.oculusdesktop.Platform")
        self.assertEqual(manifest["runtime-version"], "27.0")
        self.assertEqual([m["name"] for m in manifest["modules"]], ["run", "compass"])
        self.assertEqual(manifest["modules"][0]["sources"], compass()["modules"][0]["sources"])

    def test_it_follows_flathub_and_is_not_preinstalled(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertEqual(apps[APP]["repo"], f"flathub/{APP}")
        self.assertEqual(apps[APP]["manifest"], f"{APP}.json")
        self.assertEqual(apps[APP]["ref"], "master")
        self.assertFalse(apps[APP]["default"])

    def test_the_contract_matches_the_shape_it_watches(self):
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
        self.assertTrue(contract["watch-finish-args"])
        self.assertEqual(contract["watch-modules"], ["run", "compass"])
        self.assertEqual(contract["expect"]["modules"], ["run", "compass"])

    def test_a_new_permission_upstream_fails_the_contract(self):
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
        manifest = compass()
        recorded = contract_check.snapshot(manifest, [], ["run", "compass"], True)
        self.assertEqual(recorded["modules"], contract["expect"]["modules"])
        widened = compass()
        widened["finish-args"].append("--device=all")
        self.assertNotEqual(contract_check.snapshot(widened, [], ["run", "compass"], True)["permissions"],
                            recorded["permissions"])


class CheckTest(unittest.TestCase):
    def run_check(self, launcher="exec " + LAUNCHER, program=True):
        with tempfile.TemporaryDirectory() as tmp:
            files = pathlib.Path(tmp) / "files"
            (files / "bin").mkdir(parents=True)
            (files / "main").mkdir()
            (files / "bin" / "run.sh").write_text(f"#!/bin/sh\n{launcher}\n")
            if program:
                path = files / "main" / "MongoDB Compass"
                path.write_text("#!/bin/sh\n")
                path.chmod(0o755)
            return subprocess.run([str(CHECK), tmp], capture_output=True, text=True)

    def test_the_built_app_passes(self):
        self.assertEqual(self.run_check(launcher=LAUNCHER).returncode, 0)

    def test_a_launcher_that_skips_zypak_fails(self):
        result = self.run_check(launcher="'/app/main/MongoDB Compass' \"$@\"")
        self.assertEqual(result.returncode, 1)
        self.assertIn("zypak", result.stderr)

    def test_a_missing_program_fails(self):
        result = self.run_check(launcher=LAUNCHER, program=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("/app/main/MongoDB Compass", result.stderr)


if __name__ == "__main__":
    unittest.main()
