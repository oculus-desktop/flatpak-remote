"""Quadra: Flathub's package, built from source, started through a script that picks the GPU."""
import os
import subprocess
import tempfile
import unittest

import yaml

from test_pipeline import ROOT, retarget

QUADRA = "org.quadrahq.Quadra"
WRAPPER = ROOT / "apps" / "overlays" / QUADRA / "oculus-quadra"


def quadra():
    """The shape of Flathub's manifest."""
    return {"app-id": QUADRA, "runtime": "org.gnome.Platform", "sdk": "org.gnome.Sdk", "command": "quadra",
            "sdk-extensions": ["org.freedesktop.Sdk.Extension.rust-stable", "org.freedesktop.Sdk.Extension.llvm23"],
            "finish-args": ["--share=network"],
            "modules": [{"name": "quadra", "buildsystem": "simple", "build-commands": ["cargo build"]}]}


class QuadraTest(unittest.TestCase):
    def test_built_on_the_oculus_sdk_with_fedoras_toolchains(self):
        manifest = retarget.build(quadra(), "27.0", QUADRA)[0]
        self.assertEqual(manifest["sdk"], "com.oculusdesktop.Sdk")
        self.assertEqual(manifest["sdk-extensions"], ["org.fedoraproject.Sdk.Extension.rust-stable",
                                                      "org.fedoraproject.Sdk.Extension.llvm23"])
        self.assertEqual(manifest["finish-args"], ["--share=network"])

    def test_starts_through_the_wrapper(self):
        manifest = retarget.build(quadra(), "27.0", QUADRA)[0]
        self.assertEqual(manifest["command"], "oculus-quadra")
        self.assertEqual([m["name"] for m in manifest["modules"]], ["oculus-quadra", "quadra"])
        commands = manifest["modules"][1]["build-commands"]
        self.assertEqual(commands[0], "cargo build")
        self.assertIn("Exec=oculus-quadra", commands[1])
        self.assertIn("PrefersNonDefaultGPU", commands[2])
        self.assertTrue(os.access(WRAPPER, os.X_OK))

    def run_wrapper(self, chosen_for):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "oculus-gpu.env"), "w") as f:
                f.write("GPU_SET=discrete\nGPU_UNSET\n")
            with open(os.path.join(tmp, "quadra"), "w") as f:
                f.write('#!/bin/sh\necho "${GPU_SET-none} ${GPU_UNSET-none} $*"\n')
            os.chmod(os.path.join(tmp, "quadra"), 0o755)
            env = {"PATH": f"{tmp}:{os.environ['PATH']}", "XDG_CONFIG_HOME": tmp, "GPU_UNSET": "left-over",
                   "OCULUS_GPU_APP": chosen_for}
            return subprocess.run(["sh", str(WRAPPER), "--roblox"], env=env, check=True, capture_output=True,
                                  text=True).stdout.strip()

    def test_a_link_uses_the_written_choice(self):
        self.assertEqual(self.run_wrapper(""), "discrete none --roblox")
        self.assertEqual(self.run_wrapper("some.other.App"), "discrete none --roblox")

    def test_a_choice_made_at_launch_is_kept(self):
        self.assertEqual(self.run_wrapper(QUADRA), "none left-over --roblox")

    def test_listed_but_not_preinstalled_and_follows_flathub(self):
        app = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}[QUADRA]
        self.assertEqual(app["repo"], f"flathub/{QUADRA}")
        self.assertEqual(app["ref"], "master")
        self.assertFalse(app["default"])


if __name__ == "__main__":
    unittest.main()
