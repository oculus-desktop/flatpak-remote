"""openbnet on the Oculus remote: a narrow sandbox, the shared Proton-GE and umu, and a recipe that follows upstream's head."""
import contextlib
import io
import json
import pathlib
import subprocess
import tempfile
import unittest

import yaml

from test_pipeline import ROOT, check, load_path

APP = "io.github.gloriouseggroll.openbnet"
RECIPE = ROOT / "apps" / "recipes" / APP
cargo_sources = load_path("cargo_sources", RECIPE / "cargo-sources.py")
add_translations = load_path("add_translations", RECIPE / "add-translations.py")


class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.manifest = yaml.safe_load((RECIPE / f"{APP}.yml").read_text())
        self.args = self.manifest["finish-args"]

    def values(self, flag):
        return {a.split("=", 1)[1] for a in self.args if a.startswith(f"{flag}=")}

    def test_no_home_and_no_way_to_the_host(self):
        self.assertEqual(self.values("--filesystem"), {"~/Games:create", "/run/media", "/media", "/var/mnt:ro",
                                                       "xdg-data/applications:create", "xdg-desktop"})
        self.assertEqual(self.values("--talk-name"), {"org.freedesktop.secrets", "org.freedesktop.Notifications",
                                                      "org.kde.StatusNotifierWatcher",
                                                      "com.oculusdesktop.AppBridge"})
        self.assertFalse(self.values("--own-name"))

    def test_proton_and_umu_are_the_shared_extensions(self):
        extensions = self.manifest["add-extensions"]
        self.assertEqual(extensions["com.oculusdesktop.Gaming.Proton-GE"]["directory"], "share/proton-ge")
        self.assertEqual(extensions["com.oculusdesktop.Gaming.Umu"]["directory"], "share/umu")
        commands = " ".join(self.manifest["cleanup-commands"])
        for directory in ("/app/share/proton-ge", "/app/share/umu"):
            self.assertIn(directory, commands)

    def test_games_are_given_a_proton_their_container_sees(self):
        launcher = (RECIPE / "openbnet-launcher").read_text()
        self.assertIn('oculus-tool "$tools/GE-Proton"', launcher)
        self.assertNotIn("compatibilitytools.d", " ".join(self.args))

    def test_the_sources_it_names_exist(self):
        for module in self.manifest["modules"]:
            for source in module.get("sources", []):
                path = source if isinstance(source, str) else source.get("path")
                if path and path != "cargo-sources.json":  # written by prepare.sh
                    self.assertTrue((RECIPE / path).resolve().is_file(), path)

    def test_it_is_offered_not_preinstalled_and_follows_upstream(self):
        apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
        entry = next(a for a in apps if a["id"] == APP)
        self.assertFalse(entry["default"])
        self.assertEqual((entry["upstream"], entry["upstream_ref"]), ("GloriousEggroll/openbnet", "main"))


class TrackingTest(unittest.TestCase):
    app = {"id": APP, "repo": "o/remote", "path": "apps/recipes/x", "ref": "main", "upstream": "G/openbnet",
           "upstream_ref": "main"}

    def decide(self, state, head, fail=False):
        def resolver(app):
            if app["repo"] == "G/openbnet":
                if fail:
                    raise subprocess.CalledProcessError(1, "gh")
                return "main", head
            return "main", "recipe"
        with contextlib.redirect_stderr(io.StringIO()):
            return check.decide([self.app], state, resolver, "c1", overlay=lambda i: "o1")["apps"]

    def test_a_new_upstream_commit_rebuilds(self):
        state = {"runtime_content": "c1", "apps": {APP: "recipe:o1:one"}}
        self.assertEqual(self.decide(state, "one"), [])
        todo = self.decide(state, "two")
        self.assertEqual((todo[0]["upstream_sha"], todo[0]["key"]), ("two", "recipe:o1:two"))

    def test_an_unreachable_upstream_is_skipped(self):
        self.assertEqual(self.decide({}, "one", fail=True), [])


class TranslationsTest(unittest.TestCase):
    def test_ours_are_added_and_upstreams_win(self):
        with tempfile.TemporaryDirectory() as tmp:
            lang = pathlib.Path(tmp)
            (lang / "deDE.json").write_text('{"Play": "Spielen", "New": "Neu"}')
            add_translations.add({"New": {"deDE": "Unseres"}, "Allow": {"deDE": "Erlauben"}}, lang)
            self.assertEqual(json.loads((lang / "deDE.json").read_text()),
                             {"Play": "Spielen", "New": "Neu", "Allow": "Erlauben"})

    def test_every_text_is_in_the_same_languages(self):
        ours = json.loads((RECIPE / "translations.json").read_text())
        self.assertEqual(len({tuple(sorted(languages)) for languages in ours.values()}), 1)


class CargoSourcesTest(unittest.TestCase):
    def lock(self, **package):
        return {"package": [{"name": "a", "version": "1.0.0", **package}]}

    def test_each_crate_is_vendored_with_its_checksum(self):
        out = cargo_sources.sources(self.lock(source=cargo_sources.REGISTRY, checksum="abc"))
        self.assertEqual((out[0]["sha256"], out[0]["dest"]), ("abc", "cargo/vendor/a-1.0.0"))
        self.assertEqual(json.loads(out[1]["contents"])["package"], "abc")

    def test_the_workspaces_own_crates_are_left_alone(self):
        self.assertEqual(len(cargo_sources.sources(self.lock())), 1)

    def test_anything_but_crates_io_is_refused(self):
        with self.assertRaises(SystemExit):
            cargo_sources.sources(self.lock(source="git+https://example.org/a"))


if __name__ == "__main__":
    unittest.main()
