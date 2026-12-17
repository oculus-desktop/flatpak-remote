"""The Wine, Mono, VLC, GTK 2 and Java extensions (wine/, mono/, vlc/, gtk2/, java/): package lists, the Adoptium key pin, when each is rebuilt."""
import json
import pathlib
import shutil
import subprocess
import unittest

from test_pipeline import CFG, ROOT, gen_index, load, check

resolve = load("resolve_rpm_bundle", "resolve-rpm-bundle.py")
JAVA = [(kind, n) for kind in ("jre", "jdk") for n in (8, 17, 21, 25)]
NAMES = ("wine", "mono", "vlc", "gtk2", *(f"{kind}{n}" for kind, n in JAVA))


def folder(name):
    return ROOT / ("java" if name[:3] in ("jre", "jdk") else name)


def package_list(name):
    return folder(name) / (f"{name}.txt" if name[:3] in ("jre", "jdk") else "packages.txt")


def env(path):
    return dict(line.split("=", 1) for line in pathlib.Path(path).read_text().splitlines()
                if line.strip() and not line.startswith("#"))


class PackageListTest(unittest.TestCase):
    def test_every_extension_has_its_files(self):
        for name in NAMES:
            for f in (package_list(name), folder(name) / "build.sh"):
                self.assertTrue(f.is_file(), str(f))
            self.assertTrue((folder(name) / "build.sh").stat().st_mode & 0o111, f"{name}: build.sh is not executable")

    def test_lists_parse(self):
        for name in NAMES:
            wanted, excluded, noarch = resolve.read_list(package_list(name), "x86_64")
            self.assertTrue(wanted.get("x86_64"), name)
        wanted, _, noarch = resolve.read_list(ROOT / "wine" / "packages.txt", "x86_64")
        self.assertTrue(noarch, "wine needs its noarch packages (wine-common, wine-mono, Gecko, winetricks)")

    def test_a_list_without_noarch_skips_them(self):
        # compat-i386 relies on this: its lock must not change when the resolver learned about noarch
        _, _, noarch = resolve.read_list(ROOT / "compat-i386" / "packages.txt", "i686")
        self.assertFalse(noarch)

    def test_wine_has_what_the_plan_asks_for(self):
        wanted = resolve.read_list(ROOT / "wine" / "packages.txt", "x86_64")[0]["x86_64"]
        for pkg in ("wine-core", "wine-common", "wine-mono", "wine-pulseaudio", "winetricks", "cabextract",
                    "mingw32-wine-gecko", "mingw64-wine-gecko"):
            self.assertIn(pkg, wanted)
        self.assertIn("wine-core", resolve.read_list(ROOT / "wine" / "packages-i386.txt", "i686")[0]["i686"])

    def test_the_runtime_extensions_hold_their_library(self):
        for name, pkg in (("mono", "mono-core"), ("vlc", "vlc-libs"), ("gtk2", "gtk2")):
            self.assertIn(pkg, resolve.read_list(ROOT / name / "packages.txt", "x86_64")[0]["x86_64"])

    def test_each_runtime_extension_has_a_smoke_test_and_readme(self):
        for name in ("wine", "mono", "vlc", "gtk2"):
            self.assertTrue((ROOT / name / "smoke-test.sh").stat().st_mode & 0o111, name)
            self.assertTrue((ROOT / name / "README.md").is_file(), name)

    def test_each_java_extension_is_one_java(self):
        for kind, n in JAVA:
            wanted = resolve.read_list(package_list(f"{kind}{n}"), "x86_64")[0]["x86_64"]
            self.assertEqual(sorted(wanted), [f"temurin-{n}-{kind}"])


class AdoptiumKeyTest(unittest.TestCase):
    pinned = env(ROOT / "java" / "adoptium.env")["ADOPTIUM_KEY_FINGERPRINT"]

    def test_the_pin_is_a_full_fingerprint(self):
        self.assertRegex(self.pinned, r"^[0-9A-F]{40}$")

    @unittest.skipUnless(shutil.which("gpg"), "gpg not installed")
    def test_the_committed_key_is_the_pinned_one(self):
        out = subprocess.run(["gpg", "--show-keys", "--with-colons", str(ROOT / "java" / "adoptium-key.asc")],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(sum(l.startswith("pub:") for l in out.splitlines()), 1)
        self.assertEqual(next(l.split(":")[9] for l in out.splitlines() if l.startswith("fpr:")), self.pinned)

    def test_the_repository_is_checked_and_pinned(self):
        script = (ROOT / "java" / "repo.sh").read_text()
        self.assertIn("gpgcheck=1", script)
        self.assertNotIn("gpgcheck=0", script)
        self.assertIn("ADOPTIUM_KEY_FINGERPRINT", script)
        self.assertIn("https://packages.adoptium.net/", (ROOT / "java" / "adoptium.env").read_text())


class RebuildTest(unittest.TestCase):
    def test_an_extension_follows_its_packages(self):
        for name in NAMES:
            self.assertEqual(check.extension_fingerprint(name, "a"), check.extension_fingerprint(name, "a"))
            self.assertNotEqual(check.extension_fingerprint(name, "a"), check.extension_fingerprint(name, "b"))

    def test_extensions_do_not_share_a_fingerprint(self):
        self.assertEqual(len({check.extension_fingerprint(name, "a") for name in NAMES}), len(NAMES))

    def test_every_extension_is_in_the_index(self):
        names = gen_index.image_names(CFG)
        for name in NAMES:
            self.assertIn(f"com.oculusdesktop.platform.{name}", names)

    def test_the_workflow_builds_and_publishes_each(self):
        wf = (ROOT / ".github" / "workflows" / "extensions.yml").read_text()
        self.assertIn(f"ext: [{', '.join(NAMES)}]", wf)
        self.assertIn("com.oculusdesktop.Platform.$name", wf)


if __name__ == "__main__":
    unittest.main()
