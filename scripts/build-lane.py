#!/usr/bin/env python3
"""Build one lane's apps, one after another, in the flatpak-builder CI container.

usage: build-lane.py <apps-plan.json> <lane number | services> <out dir>
Writes, per app: <out>/<id>.oci, <out>/deps-<id> (the platform libraries it uses) and an empty marker <out>/built-<id> (also for an approved skip) or
<out>/failed-<id>. An app with neither marker was never finished and stays pending (check-upstream.py record).
One app's failure doesn't stop the lane; the exit status is 1 when any app failed.
The environment may set SDK_VERSIONS, RPM_BUNDLES (directory of the rpm-bundles artifact), APP_MINUTES and
LANE_MINUTES.
"""
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIPPED = 3  # prepare-app.sh and package-app.sh: deliberately not built


def run(cmd, env, timeout):
    """Run in its own process group, so a timeout also ends what the command started."""
    proc = subprocess.Popen(cmd, env=env, start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        raise


def build_app(app, work, out, env, deadline, runner=run, clock=time.monotonic):
    """True when built, False when deliberately skipped. Raises on failure or timeout."""
    src, bundle = work / "src", env.get("RPM_BUNDLES")
    env = dict(env)
    if app.get("upstream_sha"):
        env["UPSTREAM_COMMIT"] = app["upstream_sha"]  # for the recipe's prepare.sh
    else:
        env.pop("UPSTREAM_COMMIT", None)
    if app.get("rpm_bundle") and bundle:
        env["RPM_BUNDLE_DIR"] = f"{bundle}/{app['id']}"
    if bundle:
        env["I386_SONAMES"] = f"{bundle}/i386-sonames.txt"

    def step(cmd):
        left = deadline - clock()
        if left <= 0:
            raise subprocess.TimeoutExpired(cmd, 0)
        code = runner(cmd, env, left)
        if code not in (0, SKIPPED):
            raise subprocess.CalledProcessError(code, cmd)
        return code

    source = app.get("git") or app["repo"]
    if step([str(ROOT / "scripts" / "prepare-app.sh"), app["id"], source, app["manifest"], app["sha"], str(src)]) == SKIPPED:
        return False
    manifest = src / (src / ".oculus-manifest-path").read_text().strip()
    # --keep-build-dirs: Meson's records stay for app-deps.py
    step(["xvfb-run", "--auto-servernum", "flatpak-builder", f"--repo={work / 'repo'}", "--disable-rofiles-fuse",
          "--install-deps-from=oculus", "--force-clean", "--keep-build-dirs", "--default-branch=stable", "--arch=x86_64",
          f"--state-dir={work / 'state'}", str(work / "build"), str(manifest)])
    package = [str(ROOT / "scripts" / "package-app.sh"), str(work / "repo"), app["id"], str(out / f"{app['id']}.oci"),
               str(work / "state")]
    return step(package) != SKIPPED


def build_lane(apps, work, out, env, app_seconds, lane_seconds, build=build_app, clock=time.monotonic):
    """Returns the IDs that failed. Stops starting apps when the lane's time is up."""
    out.mkdir(parents=True, exist_ok=True)
    end, failed = clock() + lane_seconds, []
    for app in apps:
        app_id, now = app["id"], clock()
        if now >= end:
            print(f"::warning::out of time before {app_id}; it stays pending", flush=True)
            continue
        print(f"::group::{app_id}", flush=True)
        # A deadline cut short by the lane's own end is not the app's fault
        deadline, cut_short = min(now + app_seconds, end), now + app_seconds > end
        mine = work / app_id
        shutil.rmtree(mine, ignore_errors=True)
        mine.mkdir(parents=True)
        problem = None
        try:
            if build(app, mine, out, env, deadline) is False:
                # Deliberately not built: nothing is published, so no platform change concerns it
                (out / f"deps-{app_id}").write_text("[]")
        except subprocess.TimeoutExpired:
            if cut_short:
                print(f"::warning::{app_id} was stopped at the lane's time limit; it stays pending")
            else:
                problem = "timed out"
        except (subprocess.CalledProcessError, OSError) as e:
            problem = str(e)
        else:
            (out / f"built-{app_id}").touch()
        finally:
            shutil.rmtree(mine, ignore_errors=True)  # runners have little disk
            print("::endgroup::", flush=True)
        if not (out / f"built-{app_id}").exists():
            shutil.rmtree(out / f"{app_id}.oci", ignore_errors=True)
        if problem:
            print(f"::error::{app_id} failed: {problem}", flush=True)
            (out / f"failed-{app_id}").touch()
            failed.append(app_id)
    return failed


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    plan = json.loads(pathlib.Path(argv[1]).read_text())
    apps = plan["service_apps"] if argv[2] == "services" else plan["lanes"][int(argv[2])]
    env = dict(os.environ)
    failed = build_lane(apps, pathlib.Path("lane-work").resolve(), pathlib.Path(argv[3]).resolve(), env,
                        int(env.get("APP_MINUTES", "90")) * 60, int(env.get("LANE_MINUTES", "330")) * 60)
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary and failed:
        with open(summary, "a") as f:
            f.write(f"### Lane {argv[2]}: failed\n" + "".join(f"- {i}\n" for i in failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
