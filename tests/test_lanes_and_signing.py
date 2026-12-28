"""Build lanes, `git:` sources, the checks on what lanes upload, exclusions and image signing."""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from test_pipeline import CFG, ROOT, check, gen_index, load

lane = load("build_lane", "build-lane.py")
publisher = load("publish_lanes", "publish-lanes.py")
signing = load("sign_image", "sign-image.py")

SHA = "ab" * 20


def apps(*ids):
    return [{"id": i, "repo": "a/b", "manifest": "auto", "sha": SHA, "key": f"key-{i}"} for i in ids]


class SplitTest(unittest.TestCase):
    def test_at_most_twenty_lanes_of_nearly_equal_size(self):
        for count in (0, 1, 19, 20, 21, 300):
            items = list(range(count))
            lanes = check.split_lanes(items)
            self.assertEqual(len(lanes), min(20, count))
            self.assertEqual(sorted(x for part in lanes for x in part), items)
            if lanes:
                sizes = [len(part) for part in lanes]
                self.assertLessEqual(max(sizes) - min(sizes), 1)

    def test_no_app_is_cut_from_a_long_list(self):
        many = [{"id": f"io.github.a.app{n}", "repo": "a/b", "ref": SHA} for n in range(300)]
        with mock.patch.object(check.yaml, "safe_load", side_effect=[{"apps": many}, {"include_reviewed": False}, {}]):
            self.assertEqual(len(check.load_apps()), 300)

    def test_ids_differing_only_in_case_do_not_replace_each_other(self):
        two = [{"id": "io.github.a.App", "repo": "a/b"}, {"id": "io.github.a.app", "repo": "c/d"}]
        with mock.patch.object(check.yaml, "safe_load", side_effect=[{"apps": two}, {"include_reviewed": False}, {}]):
            self.assertEqual([a["repo"] for a in check.load_apps()], ["a/b"])


class PendingTest(unittest.TestCase):
    def test_apps_without_a_result_are_pending_and_built_next_time(self):
        plan = {"runtime_content": "new", "apps": apps("x.y.built", "x.y.failed", "x.y.lost")}
        state = {"apps": {"x.y.lost": "key-x.y.lost"}, "runtime_content": "new"}
        check.record(state, plan, {"x.y.built"}, {"x.y.failed"})
        self.assertEqual(state["pending"], ["x.y.lost"])
        self.assertEqual(state["apps"]["x.y.built"], "key-x.y.built")
        self.assertEqual(state["failed"]["x.y.failed"], {"key": "key-x.y.failed", "fp": "new"})
        # The runtime content is already recorded, so only the pending list gets it rebuilt
        todo = check.decide([{"id": "x.y.lost", "pinned": "1", "ref": "key"}], state, None, "new", overlay=lambda i: i)
        self.assertEqual([a["id"] for a in todo["apps"]], ["x.y.lost"])

    def test_a_result_for_an_app_the_plan_did_not_have_is_ignored(self):
        state = check.record({}, {"runtime_content": "c", "apps": []}, {"x.y.intruder"}, set())
        self.assertNotIn("x.y.intruder", state.get("apps", {}))


class GitSourceTest(unittest.TestCase):
    REFS = {"refs/tags/v1.9.0": "1" * 40, "refs/tags/v1.10.0": "2" * 40, "refs/tags/v1.10.0^{}": "3" * 40,
            "refs/tags/v2.0.0-beta": "4" * 40, "refs/tags/nightly": "5" * 40}

    def test_the_highest_version_tag_wins_and_annotated_tags_are_peeled(self):
        self.assertEqual(check.newest_version_tag(self.REFS), ("v1.10.0", "3" * 40))
        self.assertIsNone(check.newest_version_tag({"refs/tags/nightly": SHA}))

    def test_release_uses_tags_of_the_named_repository(self):
        app = {"id": "x.y.z", "git": "https://codeberg.org/a/b.git", "ref": "release"}
        with mock.patch.object(check, "ls_remote", return_value=self.REFS):
            self.assertEqual(check.resolve(app), ("v1.10.0", "3" * 40))

    def test_only_https_urls(self):
        for url in ("git@host:a/b", "ssh://host/a/b", "file:///etc", "https://user@host/a", "--upload-pack=x",
                    "ext::sh -c id"):
            with self.assertRaises(subprocess.CalledProcessError, msg=url):
                check.resolve({"id": "x.y.z", "git": url, "ref": "main"})

    def test_reviewed_apps_from_any_host_are_built(self):
        info = {"commit": SHA, "version": "1.0", "source": "https://gitlab.com/a/b.git"}
        self.assertEqual(check.reviewed_app("io.github.a.b", info)["git"], info["source"])
        info["source"] = "https://github.com/a/b.git"
        self.assertEqual(check.reviewed_app("io.github.a.b", info)["repo"], "a/b")

    def test_third_party_review_files_cannot_take_oculus_names_or_odd_values(self):
        info = {"commit": SHA, "source": "https://github.com/a/b"}
        self.assertIsNone(check.reviewed_app("com.oculusdesktop.Sdk", info))
        self.assertIsNone(check.reviewed_app("x.y.z;rm", info))
        self.assertIsNone(check.reviewed_app("x.y.z", {**info, "commit": "--force"}))


class LaneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def build_lane(self, build, ids, app_seconds=100, lane_seconds=1000, clock=lambda: 0):
        return lane.build_lane(apps(*ids), self.tmp / "work", self.tmp / "out", {}, app_seconds, lane_seconds,
                               build=build, clock=clock)

    def markers(self):
        return sorted(p.name for p in (self.tmp / "out").iterdir())

    def test_one_failure_does_not_stop_the_lane(self):
        def build(app, work, out, env, deadline):
            if app["id"] == "x.y.bad":
                (out / "x.y.bad.oci").mkdir()
                raise subprocess.CalledProcessError(1, "flatpak-builder")

        self.assertEqual(self.build_lane(build, ["x.y.bad", "x.y.good"]), ["x.y.bad"])
        self.assertEqual(self.markers(), ["built-x.y.good", "failed-x.y.bad"])

    def test_an_app_that_takes_too_long_fails(self):
        def build(*args):
            raise subprocess.TimeoutExpired("flatpak-builder", 100)

        self.assertEqual(self.build_lane(build, ["x.y.slow"]), ["x.y.slow"])

    def test_the_lanes_own_time_limit_leaves_apps_pending(self):
        def build(*args):
            raise subprocess.TimeoutExpired("flatpak-builder", 5)

        self.assertEqual(self.build_lane(build, ["x.y.cut"], app_seconds=100, lane_seconds=5), [])
        self.assertEqual(self.markers(), [])
        self.assertEqual(self.build_lane(build, ["x.y.never"], lane_seconds=0), [])

    def test_source_and_steps(self):
        calls = []

        def runner(cmd, env, timeout):
            calls.append(cmd)
            if cmd[0].endswith("prepare-app.sh"):
                src = pathlib.Path(cmd[-1])
                src.mkdir()
                (src / ".oculus-manifest-path").write_text("data/oculus-manifest.json\n")
            return 0

        app = {"id": "x.y.z", "git": "https://example.org/a/b", "manifest": "auto", "sha": SHA}
        self.assertTrue(lane.build_app(app, self.tmp, self.tmp, {}, 10, runner=runner, clock=lambda: 0))
        self.assertEqual(calls[0][2], "https://example.org/a/b")
        self.assertIn("--install-deps-from=oculus", calls[1])
        # package-app.sh looks for the app under this ref
        self.assertIn("--default-branch=stable", calls[1])
        self.assertIn("--arch=x86_64", calls[1])
        self.assertTrue(calls[1][-1].endswith("src/data/oculus-manifest.json"))
        self.assertTrue(calls[2][0].endswith("package-app.sh"))


def oci_bundle(path, ref, annotation=None):
    blobs = path / "blobs" / "sha256"
    blobs.mkdir(parents=True)

    def put(data):
        raw = json.dumps(data).encode()
        digest = hashlib.sha256(raw).hexdigest()
        (blobs / digest).write_bytes(raw)
        return f"sha256:{digest}"

    manifest = {"config": {"digest": put({"config": {"Labels": {"org.flatpak.ref": ref}}})}}
    if annotation:
        manifest["annotations"] = {"org.flatpak.ref": annotation}
    (path / "index.json").write_text(json.dumps({"manifests": [{"digest": put(manifest)}]}))


class PublishLanesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.pushed = []
        self.plan = {"lanes": [apps("x.y.a"), apps("x.y.b")]}

    def lane(self, number, app_id, ref=None, **kw):
        directory = self.tmp / "in" / f"lane-{number}"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"built-{app_id}").touch()
        oci_bundle(directory / f"{app_id}.oci", ref or f"app/{app_id}/x86_64/stable", **kw)

    def publish(self, symbols=None):
        return publisher.publish(self.plan, self.tmp / "in", self.tmp / "results",
                                 push=lambda oci, app_id: self.pushed.append(app_id),
                                 symbols=symbols or (lambda archive: self.pushed.append(archive.name)),
                                 published=self.tmp / "published")

    def results(self):
        return sorted(p.name for p in (self.tmp / "results").iterdir())

    def test_each_lanes_apps_are_published(self):
        self.lane(0, "x.y.a")
        self.lane(1, "x.y.b")
        self.assertEqual(self.publish(), [])
        self.assertEqual(self.pushed, ["x.y.a", "x.y.b"])
        self.assertEqual(self.results(), ["built-x.y.a", "built-x.y.b"])

    def test_debug_symbols_go_out_before_the_app(self):
        self.lane(0, "x.y.a")
        (self.tmp / "in" / "lane-0" / "debug-x.y.a.tar").touch()
        self.assertEqual(self.publish(), [])
        self.assertEqual(self.pushed, ["debug-x.y.a.tar", "x.y.a"])

    def test_an_app_whose_symbols_cannot_be_published_stays_pending(self):
        self.lane(0, "x.y.a")
        (self.tmp / "in" / "lane-0" / "debug-x.y.a.tar").touch()

        def refuse(archive):
            raise subprocess.CalledProcessError(1, "publish-debug.py")

        self.assertEqual(len(self.publish(symbols=refuse)), 1)
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.results(), [])

    def test_a_lane_cannot_publish_another_lanes_app_or_the_sdk(self):
        self.lane(0, "x.y.b")
        self.lane(0, "com.oculusdesktop.Sdk")
        self.assertEqual(self.publish(), [])
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.results(), [])

    def test_an_image_of_something_else_is_refused(self):
        self.lane(0, "x.y.a", ref="runtime/com.oculusdesktop.Sdk/x86_64/27.0")
        self.lane(1, "x.y.b", annotation="app/x.y.other/x86_64/stable")
        self.assertEqual(len(self.publish()), 2)
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.results(), [])


    def test_an_older_runs_build_does_not_replace_a_later_one(self):
        self.lane(0, "x.y.a")
        self.plan["planned_at"] = 200
        self.assertEqual(self.publish(), [])
        self.plan["planned_at"] = 100  # a run planned earlier, or a re-run of its publish job, finishing afterwards
        self.pushed.clear()
        shutil.rmtree(self.tmp / "results")
        self.assertEqual(self.publish(), [])
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.results(), [])  # no marker: it stays pending
        self.assertEqual((self.tmp / "published" / "x.y.a").read_text(), "200\n")

    def test_the_same_or_a_later_plan_replaces_what_is_published(self):
        self.lane(0, "x.y.a")
        for planned in (100, 100, 200):
            self.plan["planned_at"] = planned
            self.assertEqual(self.publish(), [])
        self.assertEqual(self.pushed, ["x.y.a"] * 3)
        self.assertEqual((self.tmp / "published" / "x.y.a").read_text(), "200\n")


class ExcludedTest(unittest.TestCase):
    def test_an_excluded_app_leaves_the_index_even_though_it_was_built(self):
        state = json.loads((ROOT / "state" / "versions.json").read_text())["apps"]
        victim = next(i for i in state if i.startswith("com.github."))
        real = gen_index.yaml.safe_load

        def fake(text):
            data = real(text)
            return {**data, "excluded": [victim]} if "include_reviewed" in data else data

        self.assertIn(victim.lower(), gen_index.image_names(CFG))
        with mock.patch.object(gen_index.yaml, "safe_load", side_effect=fake):
            self.assertNotIn(victim.lower(), gen_index.image_names(CFG))


class SignedIndexTest(unittest.TestCase):
    def entry(self, name, digest):
        return {"Name": name, "Images": [{"Digest": digest}]}

    def test_unsigned_builds_keep_the_published_one_or_are_left_out(self):
        signed = lambda name, digest: digest.startswith("signed")
        results = [self.entry("a", "signed-2"), self.entry("b", "unsigned-2"), self.entry("c", "unsigned-1")]
        out = gen_index.signed_entries(results, {"b": self.entry("b", "signed-1")}, signed)
        self.assertEqual([(e["Name"], e["Images"][0]["Digest"]) for e in out], [("a", "signed-2"), ("b", "signed-1")])

    def test_clients_check_signatures_only_once_enforced(self):
        root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        self.assertNotIn("GPGKey", gen_index.repo_file(CFG, root))
        (root / "signing").mkdir()
        (root / "signing" / "oculus.gpg").write_bytes(b"key")
        (root / "signing" / "enforce").touch()
        text = gen_index.repo_file(CFG, root)
        self.assertIn("GPGKey=a2V5\n", text)
        self.assertIn(f"SignatureLookaside={CFG['PAGES_URL']}/sigs\n", text)


@unittest.skipUnless(shutil.which("gpg"), "needs gpg")
class SignTest(unittest.TestCase):
    def test_both_names_are_signed_with_the_subkey(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        home = tmp / "gnupg"
        home.mkdir(mode=0o700)

        def gpg(*args, **kw):
            cmd = ["gpg", "--homedir", str(home), "--batch", "--no-tty", "--quiet", "--pinentry-mode", "loopback",
                   "--passphrase", "", *args]
            return subprocess.run(cmd, check=True, capture_output=True, **kw).stdout

        self.addCleanup(subprocess.run, ["gpgconf", "--homedir", str(home), "--kill", "all"], capture_output=True)
        gpg("--quick-generate-key", "Test <test@example.invalid>", "ed25519", "cert", "never")
        fpr = next(line.split(":")[9] for line in gpg("--with-colons", "--list-keys").decode().splitlines()
                   if line.startswith("fpr:"))
        gpg("--quick-add-key", fpr, "ed25519", "sign", "never")
        # What CI gets: the signing subkey without the primary's secret part
        secret = gpg("--armor", "--export-secret-subkeys", fpr).decode()
        digest = "sha256:" + "cd" * 32
        cfg = {**CFG, "PAGES_URL": "https://flatpakrepo.example.org"}
        signer = signing.Signer(secret)
        self.addCleanup(signer.close)
        signing.sign(signer, cfg, "oculus-desktop/flatpak/x.y.z", digest, root=tmp)
        out = tmp / "state" / "signatures" / ("oculus-desktop/flatpak/x.y.z@sha256=" + "cd" * 32)
        names = []
        for number in (1, 2):
            body = json.loads(gpg("--decrypt", str(out / f"signature-{number}")))
            self.assertEqual(body["critical"]["image"]["docker-manifest-digest"], digest)
            self.assertEqual(body["critical"]["type"], "atomic container signature")
            names.append(body["critical"]["identity"]["docker-reference"])
        self.assertEqual(names, ["ghcr.io/oculus-desktop/flatpak/x.y.z:latest",
                                 "flatpakrepo.example.org/oculus-desktop/flatpak/x.y.z:latest"])

    def test_odd_names_and_digests_are_refused(self):
        for repository, digest in (("../x", "sha256:" + "a" * 64), ("a/b", "sha256:zz")):
            with self.assertRaises(ValueError):
                signing.sign(None, CFG, repository, digest)


if __name__ == "__main__":
    unittest.main()
