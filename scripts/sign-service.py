#!/usr/bin/env python3
"""Check, and sign, the apps that install their own services on Oculus (apps.yml `host_service: true`).

usage: sign-service.py check <app-id> <app dir>              run by package-app.sh for every app
       sign-service.py sign <apps-plan.json> <lane dir>      run by the publishing job, which holds the key
       sign-service.py review <app-id> <app dir>             for a reviewer: the value of `reviewed_services`

Such an app ships share/oculus-service/policy.ini (its services and what they may do as root). The host installs none
of it without Oculus's signature over the policy and every program it names. `sign` adds that signature to what was
built, exports the image and puts the access into its AppStream data for Oculus Software.

A third party's policy and programs are signed only while they are the ones reviewed: apps.yml `reviewed_services`.

OCULUS_PROVIDES names a folder of the lists of what each release has; with it, an app that a release it claims could
not run is not signed.

`sign` needs OCULUS_SERVICE_KEY (the armored private key, used for nothing else) and oculus-app-access, which is built
from oculus-app-services so that the policy is read by the same parser the host uses.
"""
import configparser
import hashlib
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile

import yaml

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SERVICE_DIR = "share/oculus-service"
APPSTREAM_KEY = "com.oculusdesktop.services"
SERVICE_NAMES = "com.oculusdesktop.Services."
SCHEDULES = "com.oculusdesktop.AppSchedules"
EXECUTOR = "com.oculusdesktop.AppServices"
# Where an app asks who is calling it (`IdentifyCallers=`, `VerifyUser=`)
FEATURES = "com.oculusdesktop.AppFeatures"
# Where an app puts its indicator in the panel (`PanelIndicator=`)
PANEL = "com.oculusdesktop.PanelIndicators"
# What every OS image has for a compiled program to load. Anything else a service has to declare (NeedsLibraries=),
# so that a computer without it is told apart, and each release is checked to have it.
HOST_LIBRARIES = {
    "libc.so.6", "libm.so.6", "libgcc_s.so.1", "libstdc++.so.6", "libglib-2.0.so.0", "libgobject-2.0.so.0",
    "libgio-2.0.so.0", "libjson-glib-1.0.so.0", "ld-linux-x86-64.so.2",
}


class Refused(Exception):
    pass


def entry(app_id, apps=None):
    apps = apps if apps is not None else yaml.safe_load((ROOT / "apps" / "apps.yml").read_text())["apps"]
    return next((a for a in apps if a["id"] == app_id), {})


def is_service_app(app):
    if app.get("service_overlay") and not app.get("host_service"):
        raise Refused("service_overlay is set without host_service")
    if app.get("host_service") and not (app.get("native") or app.get("service_overlay")):
        raise Refused("host_service needs native: true (an app submitted here with its own recipe, not an AppCenter rebuild) "
                      "or service_overlay: true (the service is a file of this repository's overlay)")
    return bool(app.get("host_service"))


def overlay_service(app_id):
    return ROOT / "apps" / "overlays" / app_id / "oculus-service"


def bus_names(metadata):
    """(name, policy) for both buses."""
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=False)
    parser.optionxform = str
    parser.read_string(metadata)
    for section in ("Session Bus Policy", "System Bus Policy"):
        if parser.has_section(section):
            yield from ((n, p) for n, p in parser.items(section) if p != "none")


FEATURE_KEYS = {"IdentifyCallers": "identify-callers", "VerifyUser": "verify-user", "PanelIndicator": "panel-indicator"}


def features(policy):
    """What the policy asks the host to do for the app itself (`[Manifest] IdentifyCallers=`, `VerifyUser=`, `PanelIndicator=`)."""
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=False)
    parser.optionxform = str
    parser.read_string(policy.read_text())
    return [name for key, name in FEATURE_KEYS.items() if parser.get("Manifest", key, fallback="no").strip() == "yes"]


def check(app_id, app_dir, app):
    app_dir = pathlib.Path(app_dir)
    flagged = is_service_app(app)
    service_dir = app_dir / "files" / SERVICE_DIR
    if not flagged and (service_dir.exists() or service_dir.is_symlink()):
        raise Refused(f"ships {SERVICE_DIR} without host_service in apps.yml")
    if flagged and not (service_dir / "policy.ini").is_file():
        raise Refused(f"host_service is set but there is no {SERVICE_DIR}/policy.ini")
    if flagged and app.get("service_overlay"):
        # The overlay is the only source: whatever upstream put there would be signed as ours. The policy, and each program
        # it names, must be the overlay's own file (oculus-service/policy.ini, and oculus-service/<program>)
        overlay = overlay_service(app_id)
        if {path.name for path in service_dir.iterdir()} - {"policy.ini", "files.sha256", "files.sig"}:
            raise Refused(f"{SERVICE_DIR} holds more than policy.ini: an overlay service ships only the overlay's own files")
        pairs = [(service_dir / "policy.ini", overlay / "policy.ini")]
        pairs += [(app_dir / "files" / "libexec" / path.name, path) for path in overlay.iterdir() if path.name != "policy.ini"]
        for built, wanted in pairs:
            if built.is_symlink() or not built.is_file() or built.read_bytes() != wanted.read_bytes():
                raise Refused(f"{built.relative_to(app_dir / 'files')} is not the one in apps/overlays/{app_id}/oculus-service/")
    asks = features(service_dir / "policy.ini") if flagged else []
    for name, policy in bus_names((app_dir / "metadata").read_text()):
        if name.endswith(".*"):
            prefix = name[:-1]
            covers = any(target.startswith(prefix) for target in (SERVICE_NAMES, SCHEDULES, EXECUTOR, FEATURES, PANEL))
        else:
            covers = name in (EXECUTOR, FEATURES, PANEL) or name == SCHEDULES or name.startswith(SERVICE_NAMES)
        if not covers:
            continue
        own = flagged and policy == "talk" and (
            name == SCHEDULES or (name.startswith(f"{SERVICE_NAMES}{app_id}.") and not name.endswith(".*"))
            or (name == FEATURES and bool(set(asks) - {"panel-indicator"}))
            or (name == PANEL and "panel-indicator" in asks))
        if not own:
            raise Refused(f"may not have {policy} access to {name}: an app reaches only its own services")


def access_tool(command, app_id, files):
    tool = os.environ.get("OCULUS_APP_ACCESS", "oculus-app-access")
    result = subprocess.run([tool, command, app_id, str(files)], capture_output=True, text=True)
    if result.returncode != 0:
        raise Refused(result.stderr.strip() or f"oculus-app-access {command} failed")
    return result.stdout


def needed_libraries(program):
    """A compiled program runs on the host, so it can only use what the host has."""
    with open(program, "rb") as handle:
        if handle.read(4) != b"\x7fELF":
            return set()
    dynamic = subprocess.run(["readelf", "-d", str(program)], capture_output=True, text=True, check=True).stdout
    return {line.split("[", 1)[1].rstrip("]") for line in dynamic.splitlines() if "(NEEDED)" in line}


def interpreters(program):
    """What a script is run by, on the host."""
    with open(program, "rb") as handle:
        if handle.read(2) != b"#!":
            return set()
        words = handle.readline(256).decode(errors="replace").split()
    if not words:
        return set()
    first = "/usr" + words[0] if words[0].startswith("/bin/") else words[0]
    return {first, f"/usr/bin/{words[1]}"} if first == "/usr/bin/env" and len(words) > 1 else {first}


def releases():
    """(version, lines) of every list in OCULUS_PROVIDES: what each Oculus release has (`oculus-app-access provides`)."""
    directory = os.environ.get("OCULUS_PROVIDES")
    found = []
    for path in sorted(pathlib.Path(directory).iterdir()) if directory else []:
        lines = set(path.read_text().splitlines())
        version = next((line[8:] for line in lines if line.startswith("version ")), None)
        if not version:
            raise Refused(f"{path.name} is not a list of what a release provides")
        found.append((version, lines))
    return found


def version_key(version):
    parts = [int(part) for part in version.split(".")]
    return tuple(parts + [0] * (3 - len(parts)))


def needs(service, facts):
    """The lines a release's list must hold for `service` to run."""
    buses = {bus for block in facts.get("devices", []) if block["name"] in service.get("devices", [])
             for bus in block["buses"]}
    return ({f"library {name}" for name in service.get("needs-libraries", [])}
            | {f"program {path}" for path in service.get("needs-programs", [])} | {f"bus {bus}" for bus in buses})


def check_requirements(app_id, files, programs):
    """Every compiled program declares what it loads beyond the base, and each release the app claims has all of it."""
    facts = json.loads(access_tool("facts", app_id, files))
    services = facts.get("services", [])
    declared = {name for s in services for name in s.get("needs-libraries", [])}
    used = set()
    for name in programs:
        needed = needed_libraries(files / name)
        undeclared = sorted(needed - HOST_LIBRARIES - declared)
        if undeclared:
            raise Refused(f"{pathlib.Path(name).name} needs libraries the host may not have: {', '.join(undeclared)} "
                          "(declare them in NeedsLibraries=)")
        used |= {f"library {soname}" for soname in needed}
        used |= {f"program {path}" for path in interpreters(files / name)}
    found = releases()
    if not found:
        return
    required = [s for s in services if s.get("required", True)]
    optional = [s for s in services if not s.get("required", True)]
    oldest = max((version_key(s["min-platform"]) for s in required if s.get("min-platform")), default=(0, 0, 0))
    claimed = [(version, lines) for version, lines in found if version_key(version) >= oldest]
    if not claimed:
        raise Refused("needs a newer Oculus release than any published")
    # What only an optional service declares may be missing: that service is left out there
    for_required = set().union(*(needs(s, facts) for s in required)) if required else set()
    only_optional = set().union(*(needs(s, facts) for s in optional)) - for_required if optional else set()
    wanted = {f"feature {name}" for name in FEATURE_KEYS.values() if facts.get(name)}
    for version, lines in claimed:
        missing = sorted(((for_required | used) - only_optional | wanted) - lines)
        if missing:
            raise Refused(f"needs what Oculus {version} does not have: {', '.join(missing)}")
        for service in optional:
            without = sorted(needs(service, facts) - lines)
            if without:
                print(f"::warning::{app_id}: {service['name']} will not run on Oculus {version}: {', '.join(without)}")


def gpg(home, *args, data=None):
    return subprocess.run(["gpg", "--homedir", home, "--batch", "--no-tty", "--quiet", *args], input=data,
                          capture_output=True, check=True).stdout


def is_ours(app):
    """Built from the Oculus organization's own repositories, where changes are reviewed already."""
    return str(app.get("repo", "")).startswith("oculus-desktop/") and "git" not in app


def listing_of(app_id, files):
    """files.sha256: the policy and every program it names."""
    programs = access_tool("programs", app_id, files).split()
    check_requirements(app_id, files, programs)
    return "".join(f"{hashlib.sha256((files / name).read_bytes()).hexdigest()}  {name}\n"
                   for name in [f"{SERVICE_DIR}/policy.ini", *programs])


def reviewed_value(text):
    return hashlib.sha256(text.encode()).hexdigest()


def add_signature(app, files, key):
    """Writes files.sha256 and its detached signature. Third parties' services must be the reviewed ones."""
    app_id = app["id"]
    text = listing_of(app_id, files)
    if not is_ours(app) and app.get("reviewed_services") != reviewed_value(text):
        raise Refused("its services have not been reviewed as they are now. Review policy.ini and the programs it names, "
                      f"then set reviewed_services: {reviewed_value(text)} in apps.yml")
    listing, signature = files / SERVICE_DIR / "files.sha256", files / SERVICE_DIR / "files.sig"
    for path in (listing, signature):
        path.unlink(missing_ok=True)  # never write through a link the build left there
    listing.write_text(text)
    with tempfile.TemporaryDirectory() as home:
        os.chmod(home, 0o700)
        try:
            gpg(home, "--import", data=key.encode())
            gpg(home, "--detach-sign", "--output", str(signature), str(listing))
        finally:
            subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], capture_output=True)
    # The key the OS image trusts: a signature it would refuse must not be published
    public = ROOT / "signing" / "services.gpg"
    if public.exists():
        subprocess.run(["gpgv", "--keyring", str(public), str(signature), str(listing)], check=True,
                       capture_output=True)


def mark(image, app_id, facts):
    spec = importlib.util.spec_from_file_location("mark_oci", HERE / "mark-oci.py")
    mark_oci = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mark_oci)
    overlay = ROOT / "apps" / "overlays" / f"{app_id}.yml"
    config = (yaml.safe_load(overlay.read_text()) or {}) if overlay.exists() else {}
    mark_oci.mark(image, bool(config.get("bypasses-parental-controls")), bool(config.get("works-on-oculus")),
                  {APPSTREAM_KEY: facts})


def sign_app(app, lane, key):
    app_id = app["id"]
    image = lane / f"{app_id}.oci"
    shutil.rmtree(image, ignore_errors=True)  # only what is signed here is published
    with tempfile.TemporaryDirectory() as work:
        work = pathlib.Path(work)
        with tarfile.open(lane / f"{app_id}.tar") as archive:
            archive.extractall(work / "app", filter="data")
        files = work / "app" / "files"
        check(app_id, work / "app", entry(app_id))
        add_signature(entry(app_id), files, key)
        facts = access_tool("facts", app_id, files).strip()
        json.loads(facts)
        subprocess.run(["flatpak", "build-export", "--arch=x86_64", str(work / "repo"), str(work / "app"), "stable"],
                       check=True)
        subprocess.run(["flatpak", "build-bundle", "--oci", "--arch=x86_64", str(work / "repo"), str(image), app_id,
                        "stable"], check=True)
        mark(image, app_id, facts)


def sign(plan, lane, key, signer=sign_app):
    """Returns the IDs that failed; their markers then say so, and nothing of them is published."""
    failed = []
    for app in plan.get("service_apps", []):
        app_id = app["id"]
        if not (lane / f"built-{app_id}").exists():
            continue
        try:
            if not key:
                raise Refused("OCULUS_SERVICE_KEY is not set")
            signer(app, lane, key)
        except (Refused, OSError, subprocess.CalledProcessError, tarfile.TarError, ValueError) as e:
            print(f"::error::{app_id} was not signed: {e}", flush=True)
            (lane / f"built-{app_id}").unlink()
            (lane / f"failed-{app_id}").touch()
            shutil.rmtree(lane / f"{app_id}.oci", ignore_errors=True)
            failed.append(app_id)
    return failed


def main(argv):
    if len(argv) == 4 and argv[1] == "check":
        try:
            check(argv[2], argv[3], entry(argv[2]))
        except Refused as e:
            print(f"::error::{argv[2]} {e}", file=sys.stderr)
            return 1
        return 0
    if len(argv) == 4 and argv[1] == "review":
        try:
            check(argv[2], argv[3], entry(argv[2]))
            print(reviewed_value(listing_of(argv[2], pathlib.Path(argv[3]).resolve() / "files")))
        except Refused as e:
            print(f"::error::{argv[2]} {e}", file=sys.stderr)
            return 1
        return 0
    if len(argv) == 4 and argv[1] == "sign":
        plan = json.loads(pathlib.Path(argv[2]).read_text())
        return 1 if sign(plan, pathlib.Path(argv[3]).resolve(), os.environ.pop("OCULUS_SERVICE_KEY", "")) else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
