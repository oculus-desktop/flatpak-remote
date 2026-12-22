"""The Epic Games Launcher: Flathub's package on the Oculus runtime, with Epic's .deb as extra data and games through the
shared umu and GE-Proton."""
import pathlib
import subprocess
import unittest

import yaml

from test_pipeline import ROOT, retarget

APP = "com.epicgames.launcher"
OVERLAY = ROOT / "apps" / "overlays" / APP
DEB = "https://content-download-egs.distro.on.epicgames.com/Builds/EGLv2/0.139.0/Linux/EpicGamesLauncher-x86_64.deb"


def upstream():
    """The shape of Flathub's manifest."""
    return {
        "id": APP, "runtime": "org.gnome.Platform", "runtime-version": "51", "sdk": "org.gnome.Sdk",
        "command": "EpicGamesLauncher",
        "add-extensions": {"org.freedesktop.Platform.Compat.i386": {}, "org.freedesktop.Platform.GL32": {},
                           "org.freedesktop.Platform.VAAPI.Intel.i386": {}},
        "finish-args": ["--share=network", "--filesystem=xdg-data/umu:create", "--env=EGL_DISABLE_SELF_UPDATE=1"],
        "modules": [
            {"name": "libappindicator", "sources": []},
            {"name": "EpicGamesLauncher", "buildsystem": "simple", "build-commands": ["true"], "sources": [
                {"type": "file", "url": DEB, "sha256": "ab", "dest-filename": "EpicGamesLauncher-x86_64.deb"},
                {"type": "file", "path": "com.epicgames.launcher.metainfo.xml"}]},
            {"name": "umu", "buildsystem": "simple", "build-commands": ["true"], "sources": [
                {"type": "file", "url": "https://x.invalid/umu.tar", "sha256": "cd"}]},
        ]}


class EpicTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, reason = retarget.build(upstream(), "27.0", APP, size_of=lambda url: 7)
        assert reason is None

    def modules(self):
        return {m["name"]: m for m in self.manifest["modules"]}

    def test_the_launcher_is_downloaded_on_the_users_machine(self):
        sources = self.modules()["EpicGamesLauncher"]["sources"]
        # the build fetches it too, for the menu icons (none are kept in the repository)
        self.assertEqual([s["type"] for s in sources], ["file", "file", "extra-data"])
        self.assertEqual(sources[2], {"type": "extra-data", "filename": "EpicGamesLauncher-x86_64.deb", "url": DEB,
                                      "sha256": "ab", "size": 7})
        # nothing of Epic's is kept here, and the .deb itself is not installed
        build = "\n".join(self.modules()["EpicGamesLauncher"]["build-commands"])
        self.assertIn("EpicGamesLauncher-x86_64.deb", build)
        self.assertNotIn("/app/extra", build)
        self.assertFalse(list(OVERLAY.glob("*.png")))

    def test_the_extensions_are_the_oculus_ones(self):
        extensions = set(self.manifest["add-extensions"])
        self.assertFalse({e for e in extensions if e.startswith("org.freedesktop.")})
        self.assertTrue({"com.oculusdesktop.Gaming.Umu", "com.oculusdesktop.Gaming.Proton-GE",
                         "com.oculusdesktop.Platform.Compat.i386", "org.fedoraproject.Platform.GL32"} <= extensions)

    def test_games_use_the_shared_umu_and_proton(self):
        extensions = self.manifest["add-extensions"]
        self.assertEqual(extensions["com.oculusdesktop.Gaming.Umu"]["directory"], "share/umu")
        self.assertEqual(extensions["com.oculusdesktop.Gaming.Proton-GE"]["directory"], "share/proton-ge")
        build = "\n".join(self.modules()["umu"]["build-commands"])
        self.assertIn("umu=/app/share/umu/umu-run", build)
        self.assertNotIn("zipapp.tar", str(self.modules()["umu"]["sources"]))
        self.assertEqual(self.modules()["umu"]["sources"][0]["commit"], "98a8fba298911915b7e98cb45018c41d1836603e")

    def test_no_drive_is_named_in_the_permissions(self):
        # A drive the user flags "Use For Games" is added by flatpak run itself (docs/adr/0025)
        args = self.manifest["finish-args"]
        filesystems = {a for a in args if a.startswith("--filesystem=")}
        self.assertEqual(filesystems, {"--filesystem=~/Games:create"})
        self.assertNotIn("--talk-name=com.oculusdesktop.AppBridge", args)
        self.assertNotIn("--filesystem=xdg-data/umu:create", args)

    def test_it_is_not_preinstalled_and_follows_flathub(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertEqual(apps[APP]["repo"], f"flathub/{APP}")
        self.assertEqual(apps[APP]["ref"], "master")
        self.assertFalse(apps[APP]["default"])

    def test_its_contract_watches_the_permissions_and_the_modules_it_replaces(self):
        contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
        self.assertTrue(contract["watch-finish-args"])
        self.assertEqual(set(contract["watch-modules"]), {"EpicGamesLauncher", "umu"})


class ScriptsTest(unittest.TestCase):
    def test_the_scripts_parse(self):
        for name in ("EpicGamesLauncher", "apply_extra.sh"):
            subprocess.run(["sh", "-n", str(OVERLAY / name)], check=True)
        subprocess.run(["bash", "-n", str(ROOT / "apps" / "checks" / f"{APP}.sh")], check=True)

    def test_the_wrapper_runs_games_through_the_shared_proton_and_the_gpu_choice(self):
        wrapper = (OVERLAY / "EpicGamesLauncher").read_text()
        for needle in ("/app/share/proton-ge/oculus-tool", "STEAM_EXTRA_COMPAT_TOOLS_PATHS", "PROTONPATH",
                       "oculus-gpu.env", "com.epicgames.launcher*", "umu-proton-hook --watch", "liboculus-multiarch.so",
                       "exec -a EpicGamesLauncher"):
            self.assertIn(needle, wrapper)

    def test_apply_extra_unpacks_a_deb(self):
        import io
        import os
        import tarfile
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w:xz") as tar:
                for name, body in (("./usr/bin/EpicGamesLauncher", b"x"), ("./usr/lib/epic-games-launcher/a/b.so", b"y"),
                                   ("./usr/share/other/file", b"z")):
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(body), 0o755
                    tar.addfile(info, io.BytesIO(body))
            blob = b"!<arch>\n"
            for name, body in (("debian-binary", b"2.0\n"), ("data.tar.xz", data.getvalue())):
                blob += (name + "/").ljust(16).encode() + b"0".ljust(12) + b"0".ljust(6) + b"0".ljust(6) + b"100644".ljust(8) \
                    + str(len(body)).ljust(10).encode() + b"`\n" + body + (b"\n" if len(body) % 2 else b"")
            extra = tmp / "extra"
            extra.mkdir()
            (extra / "EpicGamesLauncher-x86_64.deb").write_bytes(blob)
            script = tmp / "apply_extra.sh"
            script.write_text((OVERLAY / "apply_extra.sh").read_text().replace("/app/extra", str(extra)))
            subprocess.run(["sh", str(script)], cwd=extra, check=True)
            found = sorted(str(p.relative_to(extra)) for p in extra.rglob("*") if p.is_file())
            self.assertEqual(found, ["bin/EpicGamesLauncher", "lib/epic-games-launcher/a/b.so"])
            self.assertTrue(os.access(extra / "bin" / "EpicGamesLauncher", os.X_OK))


if __name__ == "__main__":
    unittest.main()
