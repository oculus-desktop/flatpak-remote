"""Discord: Flathub's package with every Discord file moved to extra data."""
import json
import struct
import tempfile
import unittest

from test_pipeline import ROOT, load, retarget

APP = "com.discordapp.Discord"
desktop_name = load("set_desktop_name", ROOT / "apps" / "overlays" / "_shared" / "set-desktop-name.py")


def upstream():
    """The shape of Flathub's manifest: a bootstrapper package, the app and its modules, and local files."""
    url = "https://x.invalid/distro/1.0.1"
    return {"id": APP, "base": "org.electronjs.Electron2.BaseApp", "finish-args": ["--share=network"], "modules": [
        {"name": "socat", "sources": [{"type": "archive", "url": "https://x.invalid/socat.tar.gz", "sha256": "s"}]},
        {"name": "discord", "buildsystem": "simple", "build-commands": ["brotli -cd discord.tar.br"],
         "post-install": ["patch-electron-desktop-filename x"], "sources": [
             {"type": "archive", "dest-filename": "discord.tar.gz", "url": f"{url}/discord.tar.gz", "sha256": "a"},
             {"type": "file", "dest-filename": "discord.tar.br", "url": f"{url}/full.distro", "sha256": "b"},
             {"type": "file", "dest-filename": "discord_voice_module.tar.br", "url": f"{url}/voice/full.distro",
              "sha256": "c"},
             {"type": "file", "path": "discord.sh"}]}]}


def built():
    return retarget.build(upstream(), "27.0", APP, size_of=lambda url: 7)[0]


def discord(manifest):
    return next(m for m in manifest["modules"] if m["name"] == "discord")


class OverlayTest(unittest.TestCase):
    def test_no_discord_file_is_built_into_the_image(self):
        sources = discord(built())["sources"]
        downloaded = [s["dest-filename"] for s in sources if s.get("url") and s["type"] != "extra-data"]
        self.assertEqual(downloaded, ["discord.tar.gz"])  # the bootstrapper, for its menu entry
        self.assertEqual({s["filename"]: s["sha256"] for s in sources if s["type"] == "extra-data"},
                         {"discord.tar.br": "b", "discord_voice_module.tar.br": "c"})
        self.assertTrue(all(s["size"] == 7 for s in sources if s["type"] == "extra-data"))

    def test_the_build_does_not_use_what_moved_to_the_users_machine(self):
        module = discord(built())
        commands = "\n".join(module["build-commands"] + module["post-install"])
        self.assertNotIn(".tar.br", commands)
        self.assertNotIn("patch-electron-desktop-filename", commands)

    def test_the_base_app_is_dropped_for_the_platforms_zypak(self):
        manifest = built()
        self.assertNotIn("base", manifest)
        self.assertNotIn("zypak", [m["name"] for m in manifest["modules"]])


class AllSourcesTest(unittest.TestCase):
    def convert(self, sources, **rule):
        retarget.add_extra_data([{"name": "m", "sources": sources}], {"m": {"all": True, **rule}}, lambda url: 1)

    def test_a_kept_source_upstream_dropped_fails(self):
        with self.assertRaisesRegex(SystemExit, "gone"):
            self.convert([{"url": "https://x.invalid/a", "sha256": "a"}], keep=["gone"])

    def test_two_sources_with_one_name_fail(self):
        with self.assertRaisesRegex(SystemExit, "full.distro"):
            self.convert([{"url": f"https://x.invalid/{n}/full.distro", "sha256": n} for n in "ab"])

    def test_a_source_without_a_checksum_fails(self):
        with self.assertRaisesRegex(SystemExit, "sha256"):
            self.convert([{"url": "https://x.invalid/a"}])


class DesktopNameTest(unittest.TestCase):
    def test_package_json_is_replaced_and_other_files_stay(self):
        package, other = json.dumps({"name": "discord"}).encode(), b"console.log(1)"
        index = {"files": {"bundle.js": {"offset": "0", "size": len(other)},
                           "package.json": {"offset": str(len(other)), "size": len(package),
                                            "integrity": {"blockSize": 4, "hash": "", "blocks": []}}}}
        data = desktop_name.write(index, other + package)
        new, body = desktop_name.read(desktop_name.set_desktop_name(data, "a.desktop"))
        entry = new["files"]["package.json"]
        start = int(entry["offset"])
        self.assertEqual(json.loads(body[start:start + entry["size"]]), {"name": "discord", "desktopName": "a.desktop"})
        self.assertEqual(body[:len(other)], other)
        self.assertEqual(len(entry["integrity"]["blocks"]), (entry["size"] + 3) // 4)


if __name__ == "__main__":
    unittest.main()
