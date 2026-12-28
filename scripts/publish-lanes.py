#!/usr/bin/env python3
"""Publish what the build lanes produced.

usage: publish-lanes.py <apps-plan.json> <artifacts dir> <results dir> [services]
With `services`, the only lane is the plan's host-service apps, which sign-service.py has signed.
<artifacts dir>/lane-<n>/ is what lane n uploaded. Build jobs run third-party code, so nothing they upload is
taken on trust: a lane may only publish and report the apps the plan gave it, and an image's Flatpak ref must be
that app's. Accepted images go to publish-oci.sh; their markers are copied to <results dir>.
state/published/<app id> holds the plan time of what was last pushed. Runs overlap, so an image from an earlier plan
than that one is left out, and the app stays pending.
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
SONAME = re.compile(r"(pkgconfig:)?[A-Za-z0-9_+.-]{1,128}")


def blob(oci, digest):
    """A blob's JSON, only if its content is what its name says."""
    if not DIGEST.fullmatch(digest):
        raise ValueError(f"bad digest {digest!r}")
    data = (oci / "blobs" / "sha256" / digest.split(":")[1]).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest.split(":")[1]:
        raise ValueError(f"blob {digest} doesn't match its content")
    return json.loads(data)


def check_image(oci, app_id):
    """Raise unless the OCI layout holds exactly one image, of app_id."""
    manifests = json.loads((oci / "index.json").read_text())["manifests"]
    if len(manifests) != 1:
        raise ValueError(f"{len(manifests)} images in one bundle")
    manifest = blob(oci, manifests[0]["digest"])
    labels = blob(oci, manifest["config"]["digest"])["config"]["Labels"]
    want = f"app/{app_id}/x86_64/stable"
    # The ref is also read from annotations: none of them may name something else
    refs = [labels.get("org.flatpak.ref")]
    for annotated in (manifest, manifests[0]):
        refs.append((annotated.get("annotations") or {}).get("org.flatpak.ref", want))
    for found in refs:
        if found != want:
            raise ValueError(f"image is {found!r}, not {want!r}")


def copy_deps(source, target):
    """The app's library names, if the lane reported a list of plain names. Without one the app is simply rebuilt
    on any platform change."""
    try:
        names = json.loads(source.read_text())
    except (OSError, ValueError):
        return
    if isinstance(names, list) and len(names) <= 2000 and all(isinstance(n, str) and SONAME.fullmatch(n) for n in names):
        target.write_text(json.dumps(names))


def publish_oci(oci, app_id):
    subprocess.run([str(ROOT / "scripts" / "publish-oci.sh"), str(oci), app_id], check=True)


def publish_debug(archive):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "publish-debug.py"), str(archive)], check=True)


def published_at(record):
    try:
        return int(record.read_text())
    except (OSError, ValueError):
        return 0


def publish(plan, artifacts, results, push=publish_oci, symbols=publish_debug, published=ROOT / "state" / "published"):
    """Returns the list of problems."""
    results.mkdir(parents=True, exist_ok=True)
    published.mkdir(parents=True, exist_ok=True)
    planned = plan.get("planned_at", 0)
    problems = []
    for number, apps in enumerate(plan["lanes"]):
        lane = artifacts / f"lane-{number}"
        for app in apps:
            app_id = app["id"]
            if (lane / f"failed-{app_id}").exists():
                (results / f"failed-{app_id}").touch()
            if not (lane / f"built-{app_id}").exists():
                continue
            oci = lane / f"{app_id}.oci"
            try:
                if oci.is_dir():  # absent for an approved skip
                    check_image(oci, app_id)
                    record = published / app_id  # app_id is the plan's, and check_image has matched the image to it
                    if published_at(record) > planned:
                        print(f"::notice::{app_id}: a later run has published it, so this build is left out")
                        continue
                    # Symbols first: an app that is out can always be debugged
                    if (lane / f"debug-{app_id}.tar").is_file():
                        symbols(lane / f"debug-{app_id}.tar")
                    # Before the push: one that fails half way may still have replaced the image
                    record.write_text(f"{planned}\n")
                    push(oci, app_id)
            except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as e:
                problems.append(f"{app_id}: {e}")
                continue  # no marker: it stays pending and is built again
            copy_deps(lane / f"deps-{app_id}", results / f"deps-{app_id}")
            (results / f"built-{app_id}").touch()
    return problems


def main(argv):
    if len(argv) not in (4, 5) or argv[4:] not in ([], ["services"]):
        print(__doc__, file=sys.stderr)
        return 2
    plan = json.loads(pathlib.Path(argv[1]).read_text())
    if argv[4:]:
        plan["lanes"] = [plan["service_apps"]]
    problems = publish(plan, pathlib.Path(argv[2]), pathlib.Path(argv[3]))
    for p in problems:
        print(f"::error::not published: {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
