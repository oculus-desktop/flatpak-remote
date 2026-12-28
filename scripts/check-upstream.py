#!/usr/bin/env python3
"""Work out which apps need rebuilding.

Writes a JSON object to stdout:
  {"runtime": bool, "apps": [{id, repo or git, manifest, tag, sha, default}, ...]}
The apps stage also splits them into at most MAX_LANES build lanes ("lanes": [[app, ...], ...]).
An apps.yml entry names its source with `repo` (GitHub owner/name) or `git` (any https clone URL).
An apps.yml entry may set `path`: the app lives in that directory of a multi-app repo, and only commits touching it count.
An app is rebuilt when its upstream tag/commit changed since state/versions.json, or when a platform library it
links to changed (state["deps"], from app-deps.py and list-libs.py); an app with no record of those yet is rebuilt on
any change to the runtime. The runtime is rebuilt when its inputs change: config.env,
runtime/*, the Pantheon repo image digest (PANTHEON_DIGEST), or the digests of Fedora's runtime and SDK
images (FEDORA_BASE_DIGESTS).
"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_LANES = 20
GIT_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9._~+/-]+")
APP_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z0-9_][A-Za-z0-9_-]*){2,}")
COMMIT = re.compile(r"[0-9a-f]{40}")


def gh(path):
    out = subprocess.run(["gh", "api", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def unresolvable(app, why):
    return subprocess.CalledProcessError(1, f"resolve {app['id']}", stderr=why)


def ls_remote(url, *refs):
    """{ref name: sha} of a remote repository, without cloning it."""
    out = subprocess.run(["git", "ls-remote", "--", url, *refs], check=True, capture_output=True, text=True,
                         env={**os.environ, "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}, timeout=120).stdout
    return {name: sha for sha, name in (line.split("\t", 1) for line in out.splitlines() if "\t" in line)}


def newest_version_tag(refs):
    """(tag, sha) of the highest plain version tag (1.2.3 or v1.2.3; pre-releases don't count). An annotated tag
    is listed twice, and its peeled "^{}" line is the commit."""
    versions = {}
    for name, sha in refs.items():
        m = re.fullmatch(r"refs/tags/(v?([0-9]+(?:\.[0-9]+)*))(\^\{\})?", name)
        if m:
            key = (tuple(int(n) for n in m.group(2).split(".")), m.group(1))
            if m.group(3) or key not in versions:
                versions[key] = sha
    if not versions:
        return None
    key = max(versions)
    return key[1], versions[key]


def resolve_git(app):
    """resolve() for a `git:` source on any host."""
    url, ref = app["git"], app["ref"]
    if not GIT_URL.fullmatch(url):
        raise unresolvable(app, f"not an https clone URL: {url}")
    if app.get("path"):
        raise unresolvable(app, "`path` works only with `repo`")
    if COMMIT.fullmatch(ref):
        return ref[:7], ref
    try:
        if ref == "release":
            newest = newest_version_tag(ls_remote(url, "refs/tags/*"))
            if not newest:
                raise unresolvable(app, "no version tag")
            return newest
        sha = ls_remote(url, f"refs/heads/{ref}").get(f"refs/heads/{ref}")
    except subprocess.TimeoutExpired:
        raise unresolvable(app, "git ls-remote timed out") from None
    if not sha:
        raise unresolvable(app, f"no branch {ref}")
    return ref, sha


def newest_green(repo, branch):
    """The newest commit of `branch` whose Test workflow passed on a push or a run by hand. Our own apps are only built
    from such a commit; pull request runs don't count. CalledProcessError when there is none."""
    runs = gh(f"repos/{repo}/actions/workflows/test.yml/runs?branch={branch}&status=success&per_page=100")["workflow_runs"]
    green = {r["head_sha"] for r in runs if r["event"] in ("push", "workflow_dispatch")
             and r["head_repository"]["full_name"].lower() == repo.lower()}
    for commit in gh(f"repos/{repo}/commits?sha={branch}&per_page=100"):
        if commit["sha"] in green:
            return commit["sha"]
    raise subprocess.CalledProcessError(1, f"green commit of {repo}", stderr=f"no commit of {branch} has passed its tests")


def needs_green(repo, ref):
    """Our own app repos, followed by branch. This repo's own recipes have no Test workflow."""
    owner, _, name = repo.partition("/")
    return owner == "oculus-desktop" and name != "flatpak-remote" and ref != "release" and not COMMIT.fullmatch(ref)


def resolve(app):
    """Return (tag, sha) of the upstream source to build."""
    if "git" in app:
        return resolve_git(app)
    repo = app["repo"]
    if app["ref"] == "release":
        tag = gh(f"repos/{repo}/releases/latest")["tag_name"]
        sha = gh(f"repos/{repo}/commits/{tag}")["sha"]
        return tag, sha
    if app.get("path"):
        # A repo that holds many apps (a registry): the app only changes when its own directory does, so rebuild on the
        # last commit that touched `path`, not on every commit to the branch
        commits = gh(f"repos/{repo}/commits?sha={app['ref']}&path={app['path']}&per_page=1")
        if not commits:
            raise subprocess.CalledProcessError(1, f"gh api commits path={app['path']}", stderr="no commit touches the path")
        return app["ref"], commits[0]["sha"]
    if needs_green(repo, app["ref"]):
        return app["ref"], newest_green(repo, app["ref"])
    sha = gh(f"repos/{repo}/commits/{app['ref']}")["sha"]
    return app["ref"], sha


def reviewed_apps(excluded):
    """Third-party apps elementary reviewed for its AppCenter: one JSON per app in appcenter-reviews
    ({source, commit, version}). The manifest is found in the source repo at build time (manifest: auto)."""
    apps = []
    for f in gh("repos/elementary/appcenter-reviews/contents/applications"):
        if not f["name"].endswith(".json"):
            continue
        app_id = f["name"][:-5]
        if app_id in excluded:
            continue
        try:
            info = json.loads(subprocess.run(["curl", "-fsSL", f["download_url"]], check=True,
                                             capture_output=True, text=True).stdout)
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
        app = reviewed_app(app_id, info)
        if app:
            apps.append(app)
    return apps


def reviewed_app(app_id, info):
    """The app entry for one appcenter-reviews file, or None when it can't or mustn't be built. Everything here is
    written by a third party: an ID may not take an Oculus name, and the commit must be a commit."""
    commit, source = str(info.get("commit", "")), str(info.get("source", ""))
    if not APP_ID.fullmatch(app_id) or app_id.lower().startswith("com.oculusdesktop.") or not COMMIT.fullmatch(commit):
        return None
    app = {"id": app_id, "manifest": "auto", "ref": commit, "pinned": str(info.get("version", commit[:7])),
           "default": False}
    github = re.fullmatch(r"https://github\.com/([^/]+/[^/]+?)(\.git)?/?", source)
    if github:
        return {**app, "repo": github.group(1)}
    return {**app, "git": source} if GIT_URL.fullmatch(source) else None


def runtime_fingerprint():
    h = hashlib.sha256()
    h.update((ROOT / "config.env").read_bytes())
    for p in sorted((ROOT / "runtime").rglob("*")):
        if p.is_file():
            h.update(p.relative_to(ROOT).as_posix().encode())
            h.update(p.read_bytes())
    # The runtime follows Fedora's base images and the Pantheon repo: a new digest of either means a rebuild
    h.update(os.environ.get("PANTHEON_DIGEST", "").encode())
    h.update(os.environ.get("FEDORA_BASE_DIGESTS", "").encode())
    # ...and the latest versions of the extra Fedora packages (and their dependencies) the runtimes install
    h.update(os.environ.get("FEDORA_RPMS_HASH", "").encode())
    return h.hexdigest()


PLAIN_KEYS = {"id", "repo", "git", "manifest", "ref", "default", "notes", "path", "upstream", "upstream_ref"}


def overlay_hash(app_id):
    """Hash of everything downstream that changes how an app is built: its overlays and patches, and its apps.yml
    build switches (native, file_exec, ... : not the plain id/repo/manifest/ref/notes fields, so those edits don't rebuild)."""
    h = hashlib.sha256()
    entry = next((a for a in yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"] if a["id"] == app_id), {})
    switches = {k: v for k, v in entry.items() if k not in PLAIN_KEYS}
    if switches:
        h.update(json.dumps(switches, sort_keys=True).encode())
        if switches.get("file_exec"):
            h.update((ROOT / "scripts" / "file-exec.py").read_bytes())
    paths = [ROOT / "apps" / "overlays" / "_default.yml", ROOT / "apps" / "overlays" / f"{app_id}.yml",
             ROOT / "apps" / "contracts" / f"{app_id}.yml"]
    paths += sorted((ROOT / "apps" / "rpm-bundles").glob(f"{app_id}.*"))
    for d in (ROOT / "apps" / "overlays" / app_id, ROOT / "apps" / "patches" / app_id):
        if d.is_dir():
            paths += sorted(q for q in d.rglob("*") if q.is_file())
    # Files shared between overlays (the host-exec helper) change the build of every app whose overlay uses them
    own = ROOT / "apps" / "overlays" / f"{app_id}.yml"
    own_text = own.read_text() if own.is_file() else ""
    for shared in sorted((ROOT / "apps" / "overlays" / "_shared").glob("*")):
        if shared.is_file() and shared.name in own_text:
            paths.append(shared)
    for q in paths:
        if q.is_file():
            h.update(q.relative_to(ROOT).as_posix().encode())
            h.update(q.read_bytes())
    return h.hexdigest()[:12]


def compat_fingerprint(lock_hash):
    """Everything the i386 extension is made of: which Fedora packages (their lock's hash) and how they are packed."""
    h = hashlib.sha256(lock_hash.encode())
    for p in [ROOT / "config.env", ROOT / "nvidia-gl" / "make-extension.py", ROOT / "runtime" / "build-layered.py",
              ROOT / "scripts" / "check-elf-deps.py", *sorted((ROOT / "compat-i386").glob("*"))]:
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


JAVA_EXTENSIONS = tuple(f"{kind}{n}" for kind in ("jre", "jdk") for n in (8, 17, 21, 25))
EXTENSIONS = ("wine", "mono", "vlc", "gtk2", "qt6", "cef", "umu", *JAVA_EXTENSIONS)


def extension_fingerprint(name, lock_hash):
    """Everything a package extension (wine/, mono/, vlc/, gtk2/, qt6/, cef/, java/) is made of: which packages (the hash of its locks) and how they
    are resolved and packed. Not the READMEs and tests: a change to those needs no rebuild."""
    h = hashlib.sha256(f"{name} {lock_hash}".encode())
    shared = [ROOT / "config.env", ROOT / "nvidia-gl" / "make-extension.py", ROOT / "runtime" / "build-layered.py",
              ROOT / "scripts" / "extension-lib.sh", ROOT / "scripts" / "resolve-extension.sh",
              ROOT / "scripts" / "resolve-rpm-bundle.py"]
    java = name in JAVA_EXTENSIONS
    own = [p for p in sorted((ROOT / ("java" if java else name)).glob("*"))
           # of Java's package lists, only this extension's
           if p.is_file() and p.suffix != ".md" and (not java or p.suffix != ".txt" or p.stem == name)]
    if name in ("qt6", "cef"):  # the branch, which the SDK reads too
        own.append(ROOT / "runtime" / f"{name.rstrip('6')}-branch.env")
    for p in [*shared, *own]:
        h.update(p.relative_to(ROOT).as_posix().encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def decide(apps, state, resolver, content, force=False, overlay=overlay_hash, bundles=None, libs=None):
    """An app is rebuilt when its upstream commit or our overlays/patches changed, or a platform library it was built
    with changed: state["deps"][id] = {name: hash} against `libs`, the platform's {name: hash}. Without that record
    (or without `libs`), any change of the runtime *content* (a hash of Fedora's base layers plus our layer) does.
    A build that failed is not retried until its source or the runtime content changes (state["failed"][id]).
    state["pending"] lists apps that were planned and never got a result (a lane ran out of time or died): the
    runtime content is recorded for the whole run, so only this list gets them built."""
    runtime_changed = force or state.get("runtime_content") != content
    todo = []
    for app in apps:
        try:
            tag, sha = (app["pinned"], app["ref"]) if "pinned" in app else resolver(app)
        except subprocess.CalledProcessError as e:
            # One app's upstream being unreachable must not stop the others from building
            print(f"warning: can't resolve {app['id']}: {e}", file=sys.stderr)
            continue
        key = f"{sha}:{overlay(app['id'])}"
        extra = {}
        if app.get("upstream"):
            # A recipe for a program without releases: a new commit of the program rebuilds it too
            try:
                _, head = resolver({"id": app["id"], "repo": app["upstream"], "ref": app["upstream_ref"]})
            except subprocess.CalledProcessError as e:
                print(f"warning: can't resolve the upstream of {app['id']}: {e}", file=sys.stderr)
                continue
            key += f":{head}"
            extra["upstream_sha"] = head
        if app.get("rpm_bundle"):
            # Fedora packages built into the app: a new version of one rebuilds it
            bundle = (bundles or {}).get(app["id"])
            if not bundle:
                print(f"warning: no package lock for {app['id']}, not building it", file=sys.stderr)
                continue
            key += f":{bundle}"
        failed = state.get("failed", {}).get(app["id"]) or {}
        known_failure = failed.get("key") == key and failed.get("fp") == content
        built = state.get("apps", {}).get(app["id"]) == key
        used = state.get("deps", {}).get(app["id"])
        if used is None or not libs:
            platform_changed = runtime_changed
        else:
            platform_changed = any(libs.get(name, "") != digest for name, digest in used.items())
        stale = not known_failure and (platform_changed or not built)
        if force or stale or app["id"] in state.get("pending", []):
            todo.append({**app, "tag": tag, "sha": sha, "key": key, **extra})
    return {"runtime_content": content, "apps": todo}


def split_lanes(apps, count=MAX_LANES):
    """At most `count` lanes whose sizes differ by no more than one, dealt round-robin."""
    n = min(count, len(apps))
    return [apps[i::n] for i in range(n)]


def record(state, plan, built, failed, used=None, libs=None):
    """Fold a run's results into the state. `built` and `failed` are app IDs; their keys come from the plan, never
    from what a build job uploaded. `used` is {app id: library names}, hashed here from the platform's `libs`."""
    keys = {a["id"]: a["key"] for a in plan["apps"]}
    for app_id in built & keys.keys():
        state.setdefault("apps", {})[app_id] = keys[app_id]
        state.get("failed", {}).pop(app_id, None)
        names = (used or {}).get(app_id)
        if names is None or not libs:
            state.get("deps", {}).pop(app_id, None)
        else:
            # A pkg-config name the SDK doesn't have is something the app's manifest builds itself
            state.setdefault("deps", {})[app_id] = {name: libs.get(name, "") for name in names
                                                    if name in libs or not name.startswith("pkgconfig:")}
    for app_id in (failed - built) & keys.keys():
        state.setdefault("failed", {})[app_id] = {"key": keys[app_id], "fp": plan["runtime_content"]}
    state["pending"] = sorted((set(state.get("pending", [])) | keys.keys()) - built - failed)
    return state


def platform_libs():
    """{name: hash} of what apps are built against: the platform's libraries and the SDK's pkg-config files, from this
    run's runtimes (PLATFORM_LIBS, SDK_LIBS), else the last recorded ones."""
    def read(variable, recorded):
        path = pathlib.Path(os.environ.get(variable) or ROOT / "state" / recorded)
        return json.loads(path.read_text()) if path.is_file() else {}

    libs = read("PLATFORM_LIBS", "platform-libs.json")
    if libs:
        sdk = read("SDK_LIBS", "sdk-libs.json")
        libs.update({name: digest for name, digest in sdk.items() if name.startswith("pkgconfig:")})
    return libs


def runtime_plan(state, fingerprint, force=False):
    """Stage 1: does the runtime need building? (its inputs changed: our files, the Pantheon repo, Fedora's base images)"""
    return {"runtime": force or state.get("runtime") != fingerprint, "fingerprint": fingerprint}


def with_source_ref(app):
    """An overlay's `source-ref: <branch>` builds the app from that branch's head instead of its pinned commit."""
    path = ROOT / "apps" / "overlays" / f"{app['id']}.yml"
    ref = (yaml.safe_load(path.read_text()) or {}).get("source-ref") if path.exists() else None
    if not ref:
        return app
    return {k: v for k, v in app.items() if k != "pinned"} | {"ref": ref}


def load_superseded():
    """{old app ID: the ID that replaces it}, from apps/superseded.yml."""
    listed = yaml.safe_load((ROOT / "apps" / "superseded.yml").read_text()) or {}
    return {old: new["to"] if isinstance(new, dict) else new for old, new in listed.items()}


def load_apps():
    apps = yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
    cfg = yaml.safe_load((ROOT / "apps" / "excluded.yml").read_text())
    excluded = set(cfg.get("excluded", []))
    apps = [a for a in apps if a["id"] not in excluded]
    if cfg.get("include_reviewed", True):
        have = {a["id"] for a in apps}
        # An elementary app rebuilt under its Oculus ID (com.oculusdesktop.X) is also the reviewed app io.elementary.X: don't
        # build that one a second time from its old reviewed commit
        have |= {"io.elementary." + a["id"].split(".", 2)[2] for a in apps if a["id"].startswith("com.oculusdesktop.")}
        apps += [a for a in reviewed_apps(excluded) if a["id"] not in have]
    # A renamed app is not built under its old ID, as long as we build the new one
    have = {a["id"] for a in apps}
    superseded = load_superseded()
    apps = [a for a in apps if superseded.get(a["id"]) not in have]
    # Images are named by the lowercased ID, so two IDs differing only in case would replace each other
    unique = {}
    for app in apps:
        if unique.setdefault(app["id"].lower(), app) is not app:
            print(f"warning: {app['id']} clashes with another app ID, not building it", file=sys.stderr)
    return [with_source_ref(a) for a in unique.values()]


def main(argv):
    """check-upstream.py runtime   -> {"runtime": bool, "fingerprint": ...}
    check-upstream.py apps      -> {"runtime_content": ..., "apps": [...]}   (RUNTIME_CONTENT = hash of the runtimes
                                    just built; unset when the runtime wasn't rebuilt, then the recorded one is used;
                                    RPM_BUNDLE_HASHES = {app id: lock hash} for apps with rpm_bundle)
    check-upstream.py green <owner/repo> <branch>  -> the newest commit of the branch that passed its tests
    check-upstream.py compat <lock hash>  -> {"compat": bool, "fingerprint": ...}   (rebuild the i386 extension?)
    check-upstream.py extension <wine|mono|vlc|gtk2|umu|jre<N>|jdk<N>> <lock hash>  -> {"changed": bool, "fingerprint": ...}   (rebuild that
                                    extension? compared with state/extension-<name>.json)
    check-upstream.py record <apps-plan.json> <results dir>   -> updates state/versions.json from the
                                    built-<id> and failed-<id> marker files in the results directory"""
    stage = argv[1] if len(argv) > 1 else ""
    state_file = ROOT / "state" / "versions.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    force = os.environ.get("FORCE_REBUILD") == "true"
    if stage == "green" and len(argv) == 4:
        print(newest_green(argv[2], argv[3]))
        return 0
    if stage == "runtime":
        out = runtime_plan(state, runtime_fingerprint(), force)
    elif stage == "apps":
        # Taken before anything is resolved: publish-lanes.py never replaces a later plan's image with this one's
        planned = int(time.time())
        content = os.environ.get("RUNTIME_CONTENT") or state.get("runtime_content", "")
        bundles = json.loads(os.environ.get("RPM_BUNDLE_HASHES") or "{}")
        out = decide(load_apps(), state, resolve, content, force, bundles=bundles, libs=platform_libs())
        # Apps with host services are built on their own, in the job that signs them
        out["planned_at"] = planned
        out["service_apps"] = [a for a in out["apps"] if a.get("host_service")]
        out["lanes"] = split_lanes([a for a in out["apps"] if not a.get("host_service")])
    elif stage == "compat" and len(argv) == 3:
        fingerprint = compat_fingerprint(argv[2])
        out = {"compat": force or state.get("compat_i386") != fingerprint, "fingerprint": fingerprint}
    elif stage == "extension" and len(argv) == 4 and argv[2] in EXTENSIONS:
        fingerprint = extension_fingerprint(argv[2], argv[3])
        recorded = ROOT / "state" / f"extension-{argv[2]}.json"
        old = json.loads(recorded.read_text()).get("fingerprint") if recorded.exists() else None
        out = {"changed": force or old != fingerprint, "fingerprint": fingerprint}
    elif stage == "record" and len(argv) == 4:
        plan, results = json.loads(pathlib.Path(argv[2]).read_text()), pathlib.Path(argv[3])
        ids = {kind: {p.name[len(kind) + 1:] for p in results.glob(f"{kind}-*")} for kind in ("built", "failed")}
        used = {p.name[len("deps-"):]: json.loads(p.read_text()) for p in results.glob("deps-*")}
        state = record(state, plan, ids["built"], ids["failed"], used, platform_libs())
        state_file.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
        return 0
    else:
        print(main.__doc__, file=sys.stderr)
        return 2
    json.dump(out, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
