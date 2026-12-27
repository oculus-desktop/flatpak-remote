"""The Wine, Mono, VLC, GTK 2, Qt 6 and Java extensions (wine/, mono/, vlc/, gtk2/, qt6/, java/): package lists, the Adoptium key pin, when each is rebuilt."""
import hashlib
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from test_pipeline import CFG, ROOT, gen_index, load, load_path, check

resolve = load("resolve_rpm_bundle", "resolve-rpm-bundle.py")
JAVA = [(kind, n) for kind in ("jre", "jdk") for n in (8, 17, 21, 25)]
NAMES = ("wine", "mono", "vlc", "gtk2", "qt6", "cef", *(f"{kind}{n}" for kind, n in JAVA))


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
        for name, pkg in (("mono", "mono-core"), ("vlc", "vlc-libs"), ("gtk2", "gtk2"), ("qt6", "qt6-qtbase"), ("cef", "cef")):
            self.assertIn(pkg, resolve.read_list(ROOT / name / "packages.txt", "x86_64")[0]["x86_64"])

    def test_each_runtime_extension_has_a_smoke_test_and_readme(self):
        for name in ("wine", "mono", "vlc", "gtk2", "qt6", "cef"):
            self.assertTrue((ROOT / name / "smoke-test.sh").stat().st_mode & 0o111, name)
            self.assertTrue((ROOT / name / "README.md").is_file(), name)

    def test_each_java_extension_is_one_java(self):
        for kind, n in JAVA:
            wanted = resolve.read_list(package_list(f"{kind}{n}"), "x86_64")[0]["x86_64"]
            self.assertEqual(sorted(wanted), [f"temurin-{n}-{kind}"])


class Qt6Test(unittest.TestCase):
    """qt6/ is two images, to run apps and to build them, at a branch that names the Qt minor"""

    def test_the_sdk_half_adds_headers_and_no_other_librarys_devel_packages(self):
        wanted, excluded, _ = resolve.read_list(ROOT / "qt6" / "packages-devel.txt", "x86_64")
        for pkg in ("qt6-qtbase-devel", "qt6-qtbase-private-devel"):
            self.assertIn(pkg, wanted["x86_64"])
        self.assertIn("*-devel", excluded)

    def test_the_sdk_declares_the_extension_at_the_branch_the_extension_is_published_at(self):
        layered = load_path("build_layered_qt", ROOT / "runtime" / "build-layered.py")
        qt = env(ROOT / "runtime" / "qt-branch.env")["QT_BRANCH"]
        points = layered.own_sdk_extension_points("27.0")
        self.assertIn("[Extension com.oculusdesktop.Sdk.Extension.qt6]", points)
        self.assertIn("directory=lib/sdk/qt6", points)
        self.assertIn(f"version=27.0-{qt}", points)


class CefTest(unittest.TestCase):
    def test_the_sdk_declares_the_extension_at_its_branch(self):
        layered = load_path("build_layered_cef", ROOT / "runtime" / "build-layered.py")
        cef = env(ROOT / "runtime" / "cef-branch.env")["CEF_BRANCH"]
        points = layered.own_sdk_extension_points("27.0")
        self.assertIn("[Extension com.oculusdesktop.Sdk.Extension.cef]\ndirectory=lib/sdk/cef\n"
                      f"version=27.0-{cef}", points)


class UmuTest(unittest.TestCase):
    """umu/ is upstream's release, not Fedora packages: it follows umu-launcher's latest one"""
    resolve = load_path("umu_resolve", ROOT / "umu" / "resolve.py")

    def release(self, tag="1.4.4", digest="sha256:" + "a" * 64, prerelease=False):
        name = f"umu-launcher-{tag}-zipapp.tar"
        url = f"https://github.com/Open-Wine-Components/umu-launcher/releases/download/{tag}/{name}"
        return {"tag_name": tag, "prerelease": prerelease,
                "assets": [{"name": name, "digest": digest, "browser_download_url": url}]}

    def test_the_lock_is_the_releases_zipapp(self):
        lock = self.resolve.zipapp(self.release("1.5.0"))
        self.assertEqual((lock["tag"], lock["sha256"]), ("1.5.0", "a" * 64))

    def test_no_checksum_or_a_prerelease_is_refused(self):
        for bad in (self.release(digest=None), self.release(prerelease=True), self.release(tag="nightly")):
            with self.assertRaises(SystemExit):
                self.resolve.zipapp(bad)

    def test_it_is_published_under_gaming_and_listed(self):
        self.assertIn("com.oculusdesktop.gaming.umu", gen_index.image_names(CFG))
        self.assertIn("umu", check.EXTENSIONS)


class ProtonToolTest(unittest.TestCase):
    """The tool folder a launcher gets: at the same path in and out of Steam's container, wherever GE-Proton is."""

    def test_it_runs_the_shared_proton(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            extension = tmp / "ext"
            (extension / "extra" / "files").mkdir(parents=True)
            for name in ("toolmanifest.vdf", "compatibilitytool.vdf", "version", "proton"):
                (extension / "extra" / name).write_text(name)
            (extension / "extra" / "proton").chmod(0o755)
            (extension / "oculus-tool").write_bytes((ROOT / "proton-ge" / "oculus-tool").read_bytes())
            tool = tmp / "data" / "GE-Proton"
            for _ in range(2):  # every start of the launcher refreshes it
                subprocess.run(["sh", str(extension / "oculus-tool"), str(tool)], check=True)
            self.assertEqual((tool / "toolmanifest.vdf").read_text(), "toolmanifest.vdf")
            self.assertEqual((tool / "files").resolve(), (extension / "extra" / "files").resolve())
            self.assertIn("/run/parent/app /app", (tool / "proton").read_text())


class ProtonGeTest(unittest.TestCase):
    build = load_path("proton_ge_build", ROOT / "proton-ge" / "build.py")

    def release(self, tag="GE-Proton11-20", suffix="-x86_64", prerelease=False):
        base = f"https://github.com/GloriousEggroll/proton-ge-custom/releases/download/{tag}/{tag}{suffix}"
        return {"tag_name": tag, "prerelease": prerelease,
                "assets": [{"name": f"{tag}{suffix}{ext}", "browser_download_url": base + ext}
                           for ext in (".tar.gz", ".sha512sum")]}

    def test_the_latest_release_is_taken(self):
        for suffix in ("-x86_64", ""):
            tag, tarball, checksum = self.build.release_assets(self.release(suffix=suffix))
            self.assertEqual(tag, "GE-Proton11-20")
            self.assertTrue(tarball.endswith(f"{suffix}.tar.gz") and checksum.endswith(".sha512sum"))

    def test_a_prerelease_or_a_release_without_a_checksum_is_refused(self):
        lone = self.release()
        lone["assets"] = lone["assets"][:1]
        for bad in (self.release(prerelease=True), self.release(tag="nightly"), lone):
            with self.assertRaises(SystemExit):
                self.build.release_assets(bad)

    def test_a_download_that_does_not_match_its_checksum_is_refused(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"proton")
            f.flush()
            url = pathlib.Path(f.name).as_uri()
            self.assertEqual(self.build.measure(url, hashlib.sha512(b"proton").hexdigest())[1], 6)
            with self.assertRaises(SystemExit):
                self.build.measure(url, "0" * 128)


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
        self.assertIn(f"ext: [{', '.join(NAMES)}, umu]", wf)
        self.assertIn("com.oculusdesktop.$group.$name", wf)


if __name__ == "__main__":
    unittest.main()
