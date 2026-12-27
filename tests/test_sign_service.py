"""Apps that install services on the host: the checks, the signature and the signed image."""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


signing = load("sign_service", "sign-service.py")
APP = "com.example.App"
NATIVE = {"id": APP, "native": True, "host_service": True}
OURS = {**NATIVE, "repo": "oculus-desktop/app"}
THEIRS = {**NATIVE, "git": "https://example.com/app.git"}
PLAIN = {"id": APP}
TOOL = os.environ.get("OCULUS_APP_ACCESS") or shutil.which("oculus-app-access")


class AppDir(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = pathlib.Path(temp.name)
        self.app = self.dir / "app"
        (self.app / "files").mkdir(parents=True)
        self.metadata()

    def metadata(self, session="", system=""):
        (self.app / "metadata").write_text(
            f"[Application]\nname={APP}\nruntime=org.test.Platform/x86_64/1\nsdk=org.test.Sdk/x86_64/1\n"
            f"[Context]\nshared=ipc;\n[Session Bus Policy]\n{session}\n[System Bus Policy]\n{system}\n")

    def policy(self):
        service = self.app / "files" / "share" / "oculus-service"
        service.mkdir(parents=True)
        (service / "policy.ini").write_text(
            f"[Manifest]\nApp={APP}\n[Service sync]\nType=user\nActivation=persistent\nExec=libexec/sync\n")
        program = self.app / "files" / "libexec" / "sync"
        program.parent.mkdir()
        program.write_text("#!/bin/sh\n")
        program.chmod(0o755)


OVERLAY_APP = {"id": APP, "host_service": True, "service_overlay": True, "repo": "flathub/com.example.App"}


class OverlayService(AppDir):
    """An upstream rebuild whose service files are the overlay's own"""

    def setUp(self):
        super().setUp()
        self.overlay = ROOT / "apps" / "overlays" / APP / "oculus-service"
        self.addCleanup(shutil.rmtree, ROOT / "apps" / "overlays" / APP, True)
        self.overlay.mkdir(parents=True)
        self.policy()
        (self.overlay / "policy.ini").write_bytes((self.app / "files/share/oculus-service/policy.ini").read_bytes())
        (self.overlay / "sync").write_bytes((self.app / "files/libexec/sync").read_bytes())

    def test_the_overlays_own_files_pass(self):
        signing.check(APP, self.app, OVERLAY_APP)

    def test_it_needs_host_service(self):
        with self.assertRaisesRegex(signing.Refused, "without host_service"):
            signing.check(APP, self.app, {"id": APP, "service_overlay": True})

    def test_a_rebuild_without_the_flag_is_still_refused(self):
        with self.assertRaisesRegex(signing.Refused, "service_overlay"):
            signing.check(APP, self.app, {"id": APP, "host_service": True, "repo": "flathub/x"})

    def test_a_policy_that_upstream_changed_is_refused(self):
        (self.app / "files/share/oculus-service/policy.ini").write_text("[Manifest]\nApp=%s\n" % APP)
        with self.assertRaisesRegex(signing.Refused, "not the one in apps/overlays"):
            signing.check(APP, self.app, OVERLAY_APP)

    def test_a_program_that_upstream_changed_is_refused(self):
        (self.app / "files/libexec/sync").write_text("#!/bin/sh\necho changed\n")
        with self.assertRaisesRegex(signing.Refused, "not the one in apps/overlays"):
            signing.check(APP, self.app, OVERLAY_APP)

    def test_more_files_than_the_policy_are_refused(self):
        (self.app / "files/share/oculus-service/extra.sh").write_text("x")
        with self.assertRaisesRegex(signing.Refused, "more than policy.ini"):
            signing.check(APP, self.app, OVERLAY_APP)

    def test_it_is_reviewed_like_a_third_partys(self):
        self.assertFalse(signing.is_ours(OVERLAY_APP))


class Checks(AppDir):
    def test_an_ordinary_app_passes(self):
        self.metadata("org.freedesktop.Notifications=talk")
        signing.check(APP, self.app, PLAIN)

    def test_only_declared_apps_ship_services(self):
        self.policy()
        with self.assertRaisesRegex(signing.Refused, "without host_service"):
            signing.check(APP, self.app, PLAIN)

    def test_only_native_apps_may_be_declared(self):
        with self.assertRaisesRegex(signing.Refused, "native"):
            signing.check(APP, self.app, {"id": APP, "host_service": True})

    def test_an_app_reaches_only_its_own_services(self):
        self.policy()
        self.metadata(f"com.oculusdesktop.Services.{APP}.sync=talk\ncom.oculusdesktop.AppSchedules=talk")
        signing.check(APP, self.app, NATIVE)
        for line in ("com.oculusdesktop.Services.com.other.App.sync=talk", "com.oculusdesktop.AppServices=talk",
                     f"com.oculusdesktop.Services.{APP}.sync=own", "com.oculusdesktop.*=talk",
                     "com.oculusdesktop.Services.*=talk"):
            self.metadata(line)
            with self.assertRaises(signing.Refused, msg=line):
                signing.check(APP, self.app, NATIVE)
            self.metadata(system=line)
            with self.assertRaises(signing.Refused, msg=line):
                signing.check(APP, self.app, NATIVE)

    def test_an_app_that_asks_who_is_calling_may_talk_to_the_host(self):
        self.policy()
        policy = self.app / "files" / "share" / "oculus-service" / "policy.ini"
        for line in ("IdentifyCallers=yes", "VerifyUser=yes"):
            policy.write_text(f"[Manifest]\nApp={APP}\n{line}\n")
            self.metadata(system="com.oculusdesktop.AppFeatures=talk")
            signing.check(APP, self.app, OURS)
        # Only talking, and only where the policy asks for it
        self.metadata(system="com.oculusdesktop.AppFeatures=own")
        with self.assertRaisesRegex(signing.Refused, "may not have"):
            signing.check(APP, self.app, OURS)
        policy.write_text(f"[Manifest]\nApp={APP}\nVerifyUser=no\n")
        self.metadata(system="com.oculusdesktop.AppFeatures=talk")
        with self.assertRaisesRegex(signing.Refused, "may not have"):
            signing.check(APP, self.app, OURS)
        # Never the service that manages what is allowed
        policy.write_text(f"[Manifest]\nApp={APP}\nVerifyUser=yes\n")
        self.metadata(system="com.oculusdesktop.AppServices=talk")
        with self.assertRaisesRegex(signing.Refused, "may not have"):
            signing.check(APP, self.app, OURS)

    def test_an_app_with_a_panel_indicator_may_talk_to_the_panel(self):
        self.policy()
        policy = self.app / "files" / "share" / "oculus-service" / "policy.ini"
        policy.write_text(f"[Manifest]\nApp={APP}\nPanelIndicator=yes\n")
        self.metadata(f"com.oculusdesktop.PanelIndicators=talk")
        signing.check(APP, self.app, OURS)
        # An indicator is no reason to reach what answers who is calling
        self.metadata(system="com.oculusdesktop.AppFeatures=talk")
        with self.assertRaisesRegex(signing.Refused, "may not have"):
            signing.check(APP, self.app, OURS)
        policy.write_text(f"[Manifest]\nApp={APP}\nVerifyUser=yes\n")
        self.metadata(f"com.oculusdesktop.PanelIndicators=talk")
        with self.assertRaisesRegex(signing.Refused, "may not have"):
            signing.check(APP, self.app, OURS)

    def test_an_ordinary_app_reaches_no_services(self):
        self.metadata(f"com.oculusdesktop.Services.{APP}.sync=talk")
        with self.assertRaises(signing.Refused):
            signing.check(APP, self.app, PLAIN)

    def test_only_our_own_repositories_go_unreviewed(self):
        self.assertTrue(signing.is_ours(OURS))
        for app in (THEIRS, NATIVE, {**OURS, "git": "https://example.com/x.git"},
                    {**NATIVE, "repo": "oculus-desktop-fake/app"}, {**NATIVE, "repo": "someone/app"}, {}):
            self.assertFalse(signing.is_ours(app), app)

    def test_a_failed_signing_publishes_nothing(self):
        (self.dir / f"built-{APP}").touch()
        (self.dir / f"{APP}.oci").mkdir()
        self.assertEqual(signing.sign({"service_apps": [NATIVE]}, self.dir, ""), [APP])
        self.assertTrue((self.dir / f"failed-{APP}").exists())
        self.assertFalse((self.dir / f"built-{APP}").exists())
        self.assertFalse((self.dir / f"{APP}.oci").exists())


@unittest.skipUnless(TOOL and shutil.which("gpg"), "needs oculus-app-access (OCULUS_APP_ACCESS) and gpg")
class Signature(AppDir):
    def test_the_signature_covers_the_policy_and_its_programs(self):
        self.policy()
        os.environ["OCULUS_APP_ACCESS"] = TOOL
        home = self.dir / "gnupg"
        home.mkdir(mode=0o700)
        gpg = ["gpg", "--homedir", str(home), "--batch", "--quiet", "--passphrase", "", "--pinentry-mode", "loopback"]
        self.addCleanup(subprocess.run, ["gpgconf", "--homedir", str(home), "--kill", "all"])
        subprocess.run([*gpg, "--quick-generate-key", "test@example.com", "rsa2048", "sign", "never"], check=True,
                       capture_output=True)
        key = subprocess.run([*gpg, "--armor", "--export-secret-keys"], check=True, capture_output=True, text=True)
        public = self.dir / "public.gpg"
        public.write_bytes(subprocess.run([*gpg, "--export"], check=True, capture_output=True).stdout)

        files = self.app / "files"
        # A third party's services are signed only as reviewed
        with self.assertRaisesRegex(signing.Refused, "reviewed_services"):
            signing.add_signature(THEIRS, files, key.stdout)
        self.assertFalse((files / "share" / "oculus-service" / "files.sig").exists())
        reviewed = {**THEIRS, "reviewed_services": signing.reviewed_value(signing.listing_of(APP, files))}
        signing.add_signature(reviewed, files, key.stdout)
        for changed in ("libexec/sync", "share/oculus-service/policy.ini"):
            original = (files / changed).read_text()
            (files / changed).write_text(original + "# changed\n")
            with self.assertRaises(signing.Refused, msg=changed):
                signing.add_signature(reviewed, files, key.stdout)
            (files / changed).write_text(original)

        signing.add_signature(OURS, files, key.stdout)
        service = files / "share" / "oculus-service"
        subprocess.run(["gpgv", "--keyring", str(public), str(service / "files.sig"), str(service / "files.sha256")],
                       check=True, capture_output=True)
        subprocess.run(["sha256sum", "--check", "--quiet", str(service / "files.sha256")], cwd=files, check=True)
        listed = [line.split("  ")[1] for line in (service / "files.sha256").read_text().splitlines()]
        self.assertEqual(listed, ["share/oculus-service/policy.ini", "libexec/sync"])
        facts = json.loads(signing.access_tool("facts", APP, files))
        self.assertFalse(facts["needs-administrator"])


class Requirements(AppDir):
    """Held against the list of what a release has."""

    def setUp(self):
        super().setUp()
        self.policy()
        os.environ["OCULUS_APP_ACCESS"] = TOOL
        lists = self.dir / "provides"
        lists.mkdir()
        os.environ["OCULUS_PROVIDES"] = str(lists)
        self.addCleanup(os.environ.pop, "OCULUS_PROVIDES", None)
        self.release = lists / "latest"
        self.release.write_text("version 27.0\nlibrary libc.so.6\nprogram /usr/bin/sh\n")

    def declare(self, lines):
        path = self.app / "files" / "share" / "oculus-service" / "policy.ini"
        path.write_text(path.read_text() + lines + "\n")

    def listing(self):
        return signing.listing_of(APP, self.app / "files")

    def test_what_the_release_has_is_enough(self):
        (self.app / "files" / "libexec" / "sync").write_text("#!/bin/sh\n")
        self.assertIn("libexec/sync", self.listing())

    def test_a_missing_interpreter_or_program_is_refused(self):
        (self.app / "files" / "libexec" / "sync").write_text("#!/usr/bin/env python3\n")
        with self.assertRaisesRegex(signing.Refused, "program /usr/bin/python3"):
            self.listing()
        (self.app / "files" / "libexec" / "sync").write_text("#!/bin/sh\n")
        self.declare("NeedsPrograms=/usr/bin/pw-record;")
        with self.assertRaisesRegex(signing.Refused, "program /usr/bin/pw-record"):
            self.listing()

    def test_an_optional_service_may_be_left_out(self):
        self.declare("NeedsLibraries=libgone.so.1;\nRequired=no")
        self.listing()

    def test_a_release_that_does_not_exist_cannot_be_checked(self):
        self.declare("MinPlatform=28.0")
        with self.assertRaisesRegex(signing.Refused, "newer Oculus release"):
            self.listing()

    def test_compiled_programs_declare_what_they_load(self):
        shutil.copy(shutil.which("gpg"), self.app / "files" / "libexec" / "sync")
        with self.assertRaisesRegex(signing.Refused, "NeedsLibraries"):
            self.listing()


if __name__ == "__main__":
    unittest.main()
