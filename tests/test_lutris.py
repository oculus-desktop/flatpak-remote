"""Lutris on the Oculus remote (docs/adr/0015): the retargeted manifest keeps the narrowed sandbox, the shims talk to the
bridges, and Flathub changing its permissions cannot widen the app unnoticed."""
import copy
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

import yaml

from test_pipeline import ROOT, load, retarget

APP = "net.lutris.Lutris"
# Modules Flathub builds from PyPI, which Fedora's python3-* packages replace (apps/rpm-bundles/net.lutris.Lutris.txt)
PYTHON_FROM_FEDORA = ("python-evdev", "python-yaml", "python-magic", "python-lxml", "python-pillow", "python-pypresence",
                      "python-setproctitle", "python-protobuf", "soupsieve", "beautifulsoup4", "python-moddb", "python-requests",
                      "python-six", "python-xlib", "python-ninja", "python-meson", "python-flit-core", "maturin", "python-dbus")
OVERLAY = ROOT / "apps" / "overlays" / f"{APP}.yml"
SHIM = ROOT / "apps" / "overlays" / APP / "oculus-bridge-shim"
PATCHES = sorted((ROOT / "apps" / "patches" / APP / "lutris").glob("*.patch"))
contract_check = load("check_contract", "check-contract.py")
resolve = load("resolve_rpm_bundle", "resolve-rpm-bundle.py")

# The only places Lutris may read or write outside its own data; anything else goes through the file chooser portal
FILESYSTEMS = {
    "~/Games:create", "/run/media", "/media", "/var/mnt:ro", "xdg-download:ro", "xdg-data/applications:create", "xdg-data/icons:create",
    "~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps:ro",
    "xdg-run/gamescope-0:ro", "~/.config/MangoHud:ro", "~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps:ro",
    "xdg-run/app/com.discordapp.Discord:create", "xdg-run/app/com.discordapp.DiscordCanary:create",
}
BRIDGES = {"com.oculusdesktop.terminal.Launcher", "com.oculusdesktop.AppBridge"}
TALK_NAMES = BRIDGES | {"org.gnome.Mutter.DisplayConfig", "org.kde.StatusNotifierWatcher"}


def upstream():
    """Flathub's manifest: the real one when LUTRIS_UPSTREAM_MANIFEST points at a checkout's file, else a stand-in made
    of what the contract recorded and what the overlay says it removes."""
    real = os.environ.get("LUTRIS_UPSTREAM_MANIFEST")
    if real:
        manifest = contract_check.load(real)
        return manifest
    contract = yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())
    overlay = yaml.safe_load(OVERLAY.read_text())
    expect = contract["expect"]
    return {
        "id": APP, "sdk": "org.gnome.Sdk", "runtime": "org.gnome.Platform", "runtime-version": "51", "command": "lutris",
        "base": "org.winehq.Wine", "base-version": "stable-26.08", "sdk-extensions": expect["sdk-extensions"],
        "inherit-extensions": ["org.winehq.Wine.gecko", "org.winehq.Wine.mono"],
        "finish-args": [*expect["permissions"], *(a for a in overlay["remove-items"]["finish-args"] if a.startswith("--env="))],
        "add-extensions": {name: {"directory": "x"} for name in expect["add-extensions"]},
        "cleanup-commands": ["python3 -m compileall /app/lib", *overlay["remove-items"]["cleanup-commands"]],
        "modules": [{"name": n, "buildsystem": "simple", "sources": []} for n in expect["modules"]],
    }


def retargeted(manifest=None):
    out, reason = retarget.build(manifest or upstream(), "27.0", APP)
    assert reason is None
    return out


def finish_args(manifest, prefix):
    return [a[len(prefix):] for a in manifest["finish-args"] if a.startswith(prefix)]


class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.manifest = retargeted()

    def test_the_flatpak_portal_is_gone(self):
        self.assertFalse([a for a in self.manifest["finish-args"] if "org.freedesktop.Flatpak" in a])

    def test_screen_saver_name_is_gone(self):
        self.assertFalse([a for a in self.manifest["finish-args"] if "ScreenSaver" in a])

    def test_no_home_or_host_filesystem(self):
        filesystems = set(finish_args(self.manifest, "--filesystem="))
        for wide in ("home", "host", "host-os", "host-etc", "~", "/"):
            self.assertNotIn(wide, filesystems)
        self.assertEqual(filesystems - FILESYSTEMS, set())

    def test_games_folder_is_made_when_missing(self):
        """a path that does not exist is not shared: the first installation would go to a temporary file system"""
        filesystems = finish_args(self.manifest, "--filesystem=")
        self.assertIn("~/Games:create", filesystems)
        self.assertNotIn("~/Games", filesystems)

    def test_umus_folders_are_the_apps_own(self):
        """Umu's folders in the host's ~/.local/share (xdg-data/umu) would put the Proton build where its container cannot see it"""
        self.assertFalse([f for f in finish_args(self.manifest, "--filesystem=") if "umu" in f or "Steam/compat" in f])

    def test_the_narrowed_filesystems_are_there(self):
        filesystems = set(finish_args(self.manifest, "--filesystem="))
        self.assertTrue({"~/Games:create", "/run/media", "/media", "/var/mnt:ro", "xdg-download:ro", "xdg-data/applications:create",
                         "xdg-data/icons:create"} <= filesystems)

    def test_only_the_steam_games_of_steams_data(self):
        steam = [f for f in finish_args(self.manifest, "--filesystem=") if "com.valvesoftware.Steam" in f]
        self.assertEqual(steam, ["~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps:ro"])

    def test_only_the_two_bridge_names(self):
        names = set(finish_args(self.manifest, "--talk-name="))
        self.assertEqual(names, TALK_NAMES)
        self.assertEqual({n for n in names if n.startswith("com.oculusdesktop.")}, BRIDGES)

    def test_no_app_owns_a_bus_name_it_could_hijack(self):
        self.assertFalse(finish_args(self.manifest, "--own-name="))
        self.assertFalse(finish_args(self.manifest, "--session-bus"))


class RetargetTest(unittest.TestCase):
    def setUp(self):
        self.manifest = retargeted()
        self.names = {m["name"] for m in retarget.walk_modules(self.manifest["modules"])}

    def test_oculus_runtime_and_a_command_that_loads_the_audit_library(self):
        self.assertEqual((self.manifest["runtime"], self.manifest["sdk"]), ("com.oculusdesktop.Platform", "com.oculusdesktop.Sdk"))
        self.assertNotIn("base", self.manifest)
        self.assertNotIn("inherit-extensions", self.manifest)
        self.assertEqual(self.manifest["command"], "oculus-lutris")
        self.assertFalse([a for a in self.manifest["finish-args"] if "LD_AUDIT" in a])

    def test_extensions(self):
        ext = self.manifest["add-extensions"]
        for name in ("com.oculusdesktop.Platform.Compat.i386", "org.fedoraproject.Platform.GL32",
                     "com.oculusdesktop.Platform.openh264.i386", "com.oculusdesktop.Platform.Codecs.ExtraCodecs.i386",
                     "com.oculusdesktop.Platform.Wine", "com.oculusdesktop.Platform.Jre8", "com.oculusdesktop.Platform.Jre17",
                     "com.oculusdesktop.Platform.Jre21", "com.oculusdesktop.Platform.Jre25"):
            self.assertIn(name, ext)
        self.assertEqual([n for n in ext if n.startswith("org.freedesktop.") or n.startswith("org.gtk.")], [])
        self.assertEqual(ext["com.oculusdesktop.Platform.Wine"]["version"], "27.0")

    def test_proton_and_umu_are_the_shared_extensions(self):
        ext = self.manifest["add-extensions"]
        self.assertEqual(ext["com.oculusdesktop.Gaming.Proton-GE"]["directory"], "share/proton-ge")
        self.assertEqual(ext["com.oculusdesktop.Gaming.Umu"]["directory"], "share/umu")
        commands = " ".join(self.manifest["cleanup-commands"])
        for directory in ("/app/share/proton-ge", "/app/share/umu"):
            self.assertIn(directory, commands)
        # Games start in a container that has /app elsewhere: the tool they are given is in the app's own data
        launcher = (ROOT / "apps/overlays/net.lutris.Lutris/oculus-lutris").read_text()
        self.assertIn('oculus-tool "$tools/GE-Proton"', launcher)

    def test_extension_mount_points_are_made_after_cleanup(self):
        """cleanup removes empty directories, and /app is read-only when the app runs"""
        commands = " ".join(self.manifest["cleanup-commands"])
        mounts = {"com.oculusdesktop.Platform.Wine": "extensions/wine", "com.oculusdesktop.Platform.Mono": "extensions/mono",
                  "com.oculusdesktop.Platform.Vlc": "extensions/vlc", "com.oculusdesktop.Platform.Gtk2": "extensions/gtk2",
                  **{f"com.oculusdesktop.Platform.Jre{n}": f"extensions/java/lib/jvm/temurin-{n}" for n in (8, 17, 21, 25)}}
        for ext, directory in mounts.items():
            self.assertEqual(self.manifest["add-extensions"][ext]["directory"], directory)
        for directory in mounts.values():
            self.assertIn(f"/app/{directory}", commands)
        # Their libraries are found through the extension (add-ld-path), not an LD_LIBRARY_PATH
        for ext in ("Mono", "Vlc", "Gtk2"):
            self.assertEqual(self.manifest["add-extensions"][f"com.oculusdesktop.Platform.{ext}"]["add-ld-path"], "lib64")

    def test_environment_finds_the_extensions(self):
        env = dict(a.split("=", 1) for a in finish_args(self.manifest, "--env="))
        self.assertIn("extensions/mono/bin", env["PATH"])
        self.assertNotIn("VLC_PLUGIN_PATH", env)   # libvlc finds its plugins beside itself
        self.assertEqual(env["GTK_PATH"], "/app/extensions/gtk2/lib64/gtk-2.0")
        self.assertEqual(env["GTK_IM_MODULE_FILE"], "/app/extensions/gtk2/lib64/gtk-2.0/2.10.0/immodules.cache")

    def test_environment_for_java_and_mono(self):
        env = dict(a.split("=", 1) for a in finish_args(self.manifest, "--env="))
        self.assertTrue(env["JAVA_HOME"].endswith("temurin-21"))
        for path in ("wine/bin", "temurin-21/bin"):
            self.assertIn(path, env["PATH"])
        self.assertNotIn("/usr/lib/extensions/vulkan", env["PATH"])
        self.assertFalse([a for a in self.manifest["finish-args"] if a.startswith("--env=LD_LIBRARY_PATH=")])

    def test_modules_that_need_what_is_not_here_are_gone(self):
        for name in ("java17", "kitty", "gamemode", "gamemode-32bit", "qt5-15", "glu-32bit", "libpcap-32bit", "sdl12-compat-32bit", "ncurses-32bits", "libcapi20", "libcapi20-32bit", "sndio11-32bit", "sndio15-32bit", "python-dbus",
                     "glu", "OpenCL", "libxmu", "libspeechd", "v4l2-utils", "libcaca", "fluidsynth", "mesa-demos", "hwdata", "pciutils", "usbutils", "xrandr", "setxkbmap", "psmisc", "zenity", "vulkan-tools", "libpcap", "libgphoto2", "librsync", "libayatana-appindicator", "dbus-glib", "gconf", "sdl12-compat", "ncurses", "perl", "dosbox-staging",
                     "libbz2", "libvlc", "fluid-soundfont", "gnome-themes-extra", "gnome-desktop", "mono",
                     *PYTHON_FROM_FEDORA):
            self.assertNotIn(name, self.names)
        self.assertFalse([c for c in self.manifest["cleanup-commands"] if "Adwaita-dark" in c or "extensions/vulkan" in c])

    def test_what_does_not_match_the_platform_is_still_built(self):
        """libjpeg has a different soname from the Platform's, so Flathub's build stays; sndio builds against libbsd, which the Sdk lacks"""
        for name in ("libjpeg", "lutris", "libbsd", "sndio11", "sndio15"):
            self.assertIn(name, self.names)

    def test_python_modules_come_from_fedora(self):
        """Lutris's Python modules are Fedora's (apps/rpm-bundles), so each one must be in the bundle's list"""
        wanted = resolve.read_list(ROOT / "apps" / "rpm-bundles" / f"{APP}.txt", "x86_64")[0]["x86_64"]
        for pkg in ("python3-dbus", "python3-distro", "python3-evdev", "python3-pyyaml", "python3-magic", "python3-lxml",
                    "python3-pillow", "python3-pypresence", "python3-setproctitle", "python3-protobuf", "python3-soupsieve",
                    "python3-beautifulsoup4", "python3-requests", "python3-moddb", "python3-six", "python3-xlib",
                    "fluid-soundfont-gs"):
            self.assertIn(pkg, wanted)

    def test_python_dependencies_are_listed_by_name(self):
        """The bundle excludes python3*, which also drops dependencies: those of the modules above must be named"""
        wanted = resolve.read_list(ROOT / "apps" / "rpm-bundles" / f"{APP}.txt", "x86_64")[0]["x86_64"]
        for pkg in ("python3-certifi", "python3-urllib3", "python3-idna", "python3-charset-normalizer", "python3-typing-extensions",
                    "python3-html5lib", "python3-webencodings", "python3-olefile"):
            self.assertIn(pkg, wanted)

    def test_libbz2_keeps_its_old_name(self):
        """Programs built against Flathub's bzip2 ask for libbz2.so.1.0; the Platform has libbz2.so.1"""
        commands = " ".join(next(m for m in self.manifest["modules"] if m["name"] == "oculus-integration")["build-commands"])
        self.assertIn("/app/lib/libbz2.so.1.0", commands)

    def test_the_tools_that_replace_removed_modules_are_in_the_rpm_bundle(self):
        bundle = {l.strip() for l in (ROOT / "apps" / "rpm-bundles" / f"{APP}.txt").read_text().splitlines()}
        for rpm in ("pciutils", "usbutils", "xrandr", "setxkbmap", "psmisc", "zenity", "vulkan-tools", "libpcap", "libgphoto2",
                    "librsync", "dbus-glib", "GConf2", "sdl12-compat", "ncurses-compat-libs"):
            self.assertIn(rpm, bundle)

    def test_7za_is_in_the_bundle_and_answers_to_7z(self):
        """Lutris's runtime updater needs 7za before its own p7zip is downloaded, and looks for 7z first; Fedora's 7z loads its
        codecs from /usr/libexec/7zip, so only the standalone 7za is bundled"""
        bundle = {l.strip() for l in (ROOT / "apps" / "rpm-bundles" / f"{APP}.txt").read_text().splitlines()}
        self.assertIn("7zip-standalone", bundle)
        self.assertNotIn("7zip", bundle)
        self.assertIn("ln -sf 7za /app/bin/7z", (ROOT / "apps" / "rpm-bundles" / f"{APP}.sh").read_text())

    def test_the_bundle_script_extracts_without_owners_or_setid_bits(self):
        """as root, bsdtar restores them, and fails on lockdev's setgid bit when it cannot set the group"""
        script = (ROOT / "apps" / "rpm-bundles" / f"{APP}.sh").read_text()
        self.assertRegex(script, r"TAR_FLAGS=\([^)]*--no-same-owner[^)]*\)")
        self.assertRegex(script, r"TAR_FLAGS=\([^)]*--no-same-permissions[^)]*\)")
        extractions = [l for l in script.splitlines() if "bsdtar" in l and "-xf" in l]
        self.assertEqual(len(extractions), 2)
        for line in extractions:
            self.assertIn('"${TAR_FLAGS[@]}"', line)
        self.assertIn("-perm /6000", script)

    def test_every_bundle_script_extracts_without_owners_or_setid_bits(self):
        for script_path in sorted((ROOT / "apps" / "rpm-bundles").glob("*.sh")):
            with self.subTest(script=script_path.name):
                script = script_path.read_text()
                self.assertRegex(script, r"TAR_FLAGS=\([^)]*--no-same-owner[^)]*--no-same-permissions[^)]*\)")
                extractions = [l for l in script.splitlines() if "bsdtar" in l and "-xf" in l]
                self.assertTrue(extractions)
                for line in extractions:
                    self.assertIn('"${TAR_FLAGS[@]}"', line)
                self.assertIn("-perm /6000", script)

    def test_the_audit_library_is_built_from_the_shared_source(self):
        sources = [s["path"] for m in retarget.walk_modules(self.manifest["modules"])
                   if m["name"].startswith("multiarch-audit") for s in m["sources"]]
        self.assertTrue(sources)
        self.assertEqual({pathlib.Path(p) for p in sources}, {ROOT / "apps" / "overlays" / "_shared" / "multiarch-audit.c"})

    def test_lutris_is_patched_with_every_patch(self):
        lutris = next(m for m in retarget.walk_modules(self.manifest["modules"]) if m["name"] == "lutris")
        applied = sorted(pathlib.Path(s["path"]) for s in lutris["sources"] if s.get("type") == "patch")
        self.assertEqual(applied, PATCHES)
        self.assertEqual(len(PATCHES), 5)

    def test_the_games_folder_patch_names_no_path_and_asks_only_for_its_own_restart(self):
        patch = next(p for p in PATCHES if "games-folders" in p.name).read_text()
        # The folder is the user's choice in the daemon's dialog (ADR 0016): Lutris sends no parameters
        self.assertIn('"AddGamesFolder", None,', patch)
        self.assertIn('"RestartApp"', patch)
        # ... and the only arguments it restarts with are an install URL, never an option
        self.assertIn('args = ["lutris:install/%s" % installer.game_slug]', patch)
        self.assertNotIn("--filesystem", patch)

    def test_32_bit_modules_use_fedoras_gcc(self):
        for m in retarget.walk_modules(self.manifest["modules"]):
            if m["name"].endswith(("-32bit", "-32bits")) and "build-options" in m:
                self.assertNotIn("toolchain-i386", json.dumps(m["build-options"]), m["name"])

    def test_the_launcher_is_a_user_visible_entry_in_apps_yml(self):
        apps = {a["id"]: a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]}
        self.assertIs(apps[APP]["default"], False)
        self.assertEqual(apps[APP]["repo"], "flathub/net.lutris.Lutris")


class FlathubDriftTest(unittest.TestCase):
    """A permission Flathub adds, or one the overlay removes coming back under another spelling, fails before it ships."""

    def contract(self):
        return yaml.safe_load((ROOT / "apps" / "contracts" / f"{APP}.yml").read_text())

    def snapshot(self, manifest):
        c = self.contract()
        return contract_check.snapshot(manifest, c["watch-env"], c["watch-modules"], c["watch-finish-args"])

    def test_unchanged_upstream_passes(self):
        now, expected = self.snapshot(upstream()), self.contract()["expect"]
        # (the stand-in has no module bodies, so no hashes)
        for key in ("permissions", "modules", "add-extensions"):
            self.assertEqual(now[key], expected[key])

    def test_a_new_permission_fails(self):
        for extra in ("--filesystem=host", "--talk-name=org.freedesktop.Flatpak", "--talk-name=org.freedesktop.secrets"):
            wider = copy.deepcopy(upstream())
            wider["finish-args"].append(extra)
            self.assertNotEqual(self.snapshot(wider), self.contract()["expect"], extra)

    def test_a_permission_the_overlay_removes_vanishing_fails_the_overlay(self):
        manifest = copy.deepcopy(upstream())
        manifest["finish-args"].remove("--talk-name=org.freedesktop.Flatpak")
        with self.assertRaisesRegex(SystemExit, "org.freedesktop.Flatpak"):
            retarget.check_strict(manifest, yaml.safe_load(OVERLAY.read_text()))

    def test_the_overlay_is_strict(self):
        self.assertIs(yaml.safe_load(OVERLAY.read_text())["strict"], True)


@unittest.skipUnless(os.environ.get("LUTRIS_SOURCE"), "set LUTRIS_SOURCE to a Lutris checkout at the manifest's pinned commit")
class PatchesApplyTest(unittest.TestCase):
    def test_apply_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "clone", "-q", os.environ["LUTRIS_SOURCE"], tmp], check=True)
            for patch in PATCHES:
                subprocess.run(["git", "-C", tmp, "apply", str(patch)], check=True)


FAKE_SERVICE = textwrap.dedent('''
    import json, os, sys
    import gi
    from gi.repository import Gio, GLib

    LOG = os.environ["FAKE_LOG"]
    XML = """<node>
      <interface name="com.oculusdesktop.terminal.Launcher">
        <method name="RunInApp"><arg type="as" name="argv" direction="in"/><arg type="u" name="handle" direction="out"/></method>
        <signal name="Exited"><arg type="u"/><arg type="i"/></signal>
      </interface>
      <interface name="com.oculusdesktop.AppBridge">
        <method name="ListApps"><arg type="a(sssss)" direction="out"/></method>
        <method name="Run"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="as" direction="in"/>
          <arg type="u" direction="out"/></method>
        <method name="SteamAccount"><arg type="(ss)" direction="out"/></method>
        <method name="Install"><arg type="s" direction="in"/></method>
        <signal name="Exited"><arg type="u"/><arg type="i"/></signal>
      </interface></node>"""
    TERMINAL = ("com.oculusdesktop.terminal.Launcher", "/com/oculusdesktop/terminal/Launcher")
    BRIDGE = ("com.oculusdesktop.AppBridge", "/com/oculusdesktop/AppBridge")
    nodes = Gio.DBusNodeInfo.new_for_xml(XML)
    state = {"handle": 0}

    def log(entry):
        with open(LOG, "a") as f:
            f.write(json.dumps(entry) + "\\n")

    def handler(conn, sender, path, iface, method, params, invocation, name):
        v = params.unpack()
        if method == "ListApps":
            invocation.return_value(GLib.Variant("(a(sssss))", ([("org.example.Game", "A Game", "1.0", "stable", "user")],)))
            return
        if method == "SteamAccount":
            invocation.return_value(GLib.Variant("((ss))", (("76561198000000000", "Persona"),)))
            return
        if method == "Install":
            log({"install": v[0]})
            invocation.return_value(None)
            return
        state["handle"] += 1
        handle = state["handle"]
        if method == "RunInApp":
            log({"run-in-app": v[0]})
            status = 7 if v[0][0].endswith("fail") else 0
        else:
            options = {k: x for k, x in v[1].items()}
            log({"run": [v[0], options, v[2]]})
            status = 3 if v[0] == "org.example.Fails" else 0
        invocation.return_value(GLib.Variant("(u)", (handle,)))
        GLib.timeout_add(50, lambda: conn.emit_signal(None, path, iface, "Exited", GLib.Variant("(ui)", (handle, status))) and False)

    loop = GLib.MainLoop()
    owned = []
    def bus_acquired(conn, name):
        (iface, (n, p)) = (nodes.interfaces[0], TERMINAL) if name == TERMINAL[0] else (nodes.interfaces[1], BRIDGE)
        conn.register_object(p, iface, lambda *a: handler(*a, name), None, None)
    def name_acquired(conn, name):
        owned.append(name)
        if len(owned) == 2:
            print("ready", flush=True)
    for name in (TERMINAL[0], BRIDGE[0]):
        Gio.bus_own_name(Gio.BusType.SESSION, name, Gio.BusNameOwnerFlags.NONE, bus_acquired, name_acquired, None)
    loop.run()
''')

DRIVER = textwrap.dedent('''
    import json, os, subprocess, sys
    service = subprocess.Popen([sys.executable, os.environ["FAKE_SERVICE"]], stdout=subprocess.PIPE, text=True)
    assert service.stdout.readline().strip() == "ready"
    shim = os.environ["SHIM"]
    def run(name, *args, env=None):
        link = os.path.join(os.environ["LINKS"], name)
        if not os.path.exists(link):
            os.symlink(shim, link)
        return subprocess.run([sys.executable, link, *args], capture_output=True, text=True, env=env)
    out = {}
    out["list"] = run("oculus-flatpak", "list", "--columns=name,application,version,branch,arch,origin,installation").stdout
    out["run"] = run("oculus-flatpak", "run", "--arch=x86_64", "--branch=stable", "--filesystem=/tmp:rw", "org.example.Game", "--fullscreen", "a b").returncode
    out["run-status"] = run("oculus-flatpak", "run", "org.example.Fails").returncode
    out["command"] = run("oculus-flatpak", "run", "--command=sh", "org.example.Game").returncode
    out["uninstall"] = run("oculus-flatpak", "uninstall", "org.example.Game").returncode
    out["install"] = run("oculus-flatpak", "install", "--user", "flathub", "org.example.Game").returncode
    out["terminal"] = run("pantheon-terminal", "-e", "/tmp/script.sh").returncode
    out["terminal-status"] = run("pantheon-terminal", "-e", "/tmp/fail").returncode
    service.kill()
    # With no service on the bus the shims answer 127
    out["absent-terminal"] = run("pantheon-terminal", "-e", "/tmp/script.sh").returncode
    out["absent-flatpak"] = run("oculus-flatpak", "run", "org.example.Game").returncode
    print(json.dumps(out))
''')


@unittest.skipUnless(shutil.which("dbus-run-session"), "needs dbus-run-session")
class ShimTest(unittest.TestCase):
    """The shims against a fake service on a private session bus."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("needs PyGObject")
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        tmp = pathlib.Path(cls.tmp.name)
        (tmp / "service.py").write_text(FAKE_SERVICE)
        (tmp / "driver.py").write_text(DRIVER)
        (tmp / "links").mkdir()
        (tmp / "runtime").mkdir(mode=0o700)
        # Services the private bus activates must not share the live runtime directory: a second document portal
        # mounts over /run/user/UID/doc and takes the live mount with it, and Flatpak apps stop opening
        env = {**os.environ, "FAKE_LOG": str(tmp / "log"), "FAKE_SERVICE": str(tmp / "service.py"),
               "SHIM": str(SHIM), "LINKS": str(tmp / "links"),
               "XDG_RUNTIME_DIR": str(tmp / "runtime"), "XDG_DATA_HOME": str(tmp / "data")}
        # No activatable services: where the Oculus services are installed (an Oculus Desktop machine), the private bus
        # would otherwise start the real ones, and "no service" could not be tested
        (tmp / "bus.conf").write_text(
            '<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
            '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">'
            '<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><auth>EXTERNAL</auth>'
            '<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/>'
            '<allow own="*"/></policy></busconfig>')
        proc = subprocess.run(["dbus-run-session", f"--config-file={tmp / 'bus.conf'}", "--", sys.executable,
                               str(tmp / "driver.py")], env=env,
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise AssertionError(proc.stdout + proc.stderr)
        cls.out = json.loads(proc.stdout.strip().splitlines()[-1])
        cls.log = [json.loads(line) for line in (tmp / "log").read_text().splitlines()]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_list_in_lutris_columns(self):
        fields = self.out["list"].rstrip("\n").split("\t")
        self.assertEqual(len(fields), 7)
        self.assertEqual((fields[0], fields[1], fields[2], fields[3], fields[6]), ("A Game", "org.example.Game", "1.0", "stable", "user"))

    def test_run_passes_the_app_arguments_and_the_three_options_only(self):
        self.assertEqual(self.out["run"], 0)
        run = next(e["run"] for e in self.log if "run" in e and e["run"][0] == "org.example.Game")
        self.assertEqual(run[2], ["--fullscreen", "a b"])
        self.assertEqual(run[1], {"arch": "x86_64", "branch": "stable"})

    def test_run_returns_the_exit_status(self):
        self.assertEqual(self.out["run-status"], 3)
        self.assertEqual(self.out["terminal-status"], 7)

    def test_command_is_refused_and_never_sent(self):
        self.assertEqual(self.out["command"], 2)
        self.assertEqual([e for e in self.log if "run" in e and e["run"][0] == "org.example.Game" and e["run"][2] == []], [])

    def test_uninstall_is_not_offered(self):
        self.assertEqual(self.out["uninstall"], 2)

    def test_install_asks_the_bridge(self):
        self.assertEqual(self.out["install"], 0)
        self.assertIn({"install": "org.example.Game"}, self.log)

    def test_terminal_runs_the_script_through_the_launcher(self):
        self.assertEqual(self.out["terminal"], 0)
        self.assertIn({"run-in-app": ["/tmp/script.sh"]}, self.log)

    def test_without_the_service_they_exit_127(self):
        self.assertEqual(self.out["absent-terminal"], 127)
        self.assertEqual(self.out["absent-flatpak"], 127)


class OverlayFilesTest(unittest.TestCase):
    def test_launcher_loads_the_audit_library_for_itself_only(self):
        text = (ROOT / "apps" / "overlays" / APP / "oculus-lutris").read_text()
        self.assertIn("liboculus-multiarch.so", text)
        self.assertIn("OCULUS_MULTIARCH_AUDIT", text)

    def test_launcher_points_umu_at_the_apps_data_folder(self):
        """with the real path of the data folder, as the container Umu starts looks it up; one already set is kept"""
        script = ROOT / "apps" / "overlays" / APP / "oculus-lutris"
        with tempfile.TemporaryDirectory() as tmp:
            real = pathlib.Path(tmp, "real", "data")
            real.mkdir(parents=True)
            link = pathlib.Path(tmp, "link")
            link.symlink_to(real)
            lutris = pathlib.Path(tmp, "bin", "lutris")
            lutris.parent.mkdir()
            lutris.write_text('#!/bin/sh\necho "${UMU_FOLDERS_PATH-unset}"\n')
            lutris.chmod(0o755)
            env = {"PATH": f"{lutris.parent}:/usr/bin:/bin", "OCULUS_MULTIARCH_AUDIT": "0"}

            def run(**extra):
                done = subprocess.run(["sh", str(script)], env={**env, **extra}, capture_output=True, text=True, check=True)
                return done.stdout.strip()

            self.assertEqual(run(XDG_DATA_HOME=str(link)), str(real))
            self.assertEqual(run(XDG_DATA_HOME=str(link), UMU_FOLDERS_PATH="/elsewhere"), "/elsewhere")
            self.assertEqual(run(), "unset")

    def test_the_audit_source_moved_to_shared(self):
        self.assertTrue((ROOT / "apps" / "overlays" / "_shared" / "multiarch-audit.c").is_file())
        self.assertFalse((ROOT / "apps" / "overlays" / "com.valvesoftware.Steam" / "multiarch-audit.c").exists())

    def test_the_overlay_names_its_shared_file_so_a_change_rebuilds_the_app(self):
        self.assertIn("multiarch-audit.c", OVERLAY.read_text())

    def test_shell_scripts_parse(self):
        for script in (ROOT / "apps" / "overlays" / APP / "oculus-lutris", ROOT / "apps" / "rpm-bundles" / f"{APP}.sh"):
            subprocess.run(["sh" if script.name == "oculus-lutris" else "bash", "-n", str(script)], check=True)


if __name__ == "__main__":
    unittest.main()
