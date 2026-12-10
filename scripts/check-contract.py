#!/usr/bin/env python3
"""Fail when an upstream manifest changed in a way our overlay may not follow.

usage: check-contract.py <app-id> <upstream manifest> [--write]

apps/contracts/<app-id>.yml records the parts of upstream's manifest that the overlay was written against:
    watch-env: [VAR, ...]        finish-args environment variables the overlay overrides
    watch-modules: [name, ...]   modules whose commands or build options the overlay replaces
    watch-finish-args: true      every finish-args entry that is not an --env (permissions): for an overlay that narrows
                                 the sandbox, a permission upstream adds is reviewed before it ships
    expect: {...}                what upstream had: module names, extensions, those values and a hash per module
Other upstream changes (new source versions, new permissions) pass: that is how updates arrive on their own.
--write records the current manifest, once the overlay has been checked against it.
"""
import difflib
import hashlib
import importlib.util
import json
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("retarget_manifest", ROOT / "scripts" / "retarget-manifest.py")
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


def snapshot(manifest, watch_env, watch_modules, watch_finish_args=False):
    modules = list(rm.walk_modules(manifest.get("modules", [])))
    env = {}
    for arg in manifest.get("finish-args", []):
        if arg.startswith("--env="):
            name, _, value = arg[len("--env="):].partition("=")
            if name in watch_env:
                env[name] = value
    hashes = {}
    for m in modules:
        if m.get("name") in watch_modules:
            kept = {k: m.get(k) for k in ("buildsystem", "build-commands", "build-options", "config-opts", "post-install")}
            hashes[m["name"]] = hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()[:16]
    extra = {}
    if watch_finish_args:
        extra["permissions"] = sorted(a for a in manifest.get("finish-args", []) if not a.startswith("--env="))
    return {
        **extra,
        "modules": [m.get("name") for m in modules],
        "sdk-extensions": manifest.get("sdk-extensions", []),
        "add-extensions": sorted(manifest.get("add-extensions", {})),
        "env": env,
        "module-hashes": hashes,
    }


def load(manifest_path):
    path = pathlib.Path(manifest_path).resolve()
    manifest = rm.load_manifest_text(path.read_text())
    manifest["modules"] = rm.inline_includes(manifest.get("modules", []), path.parent)
    # inline_includes makes included source paths absolute; they are not part of the contract
    return manifest


def main(argv):
    if len(argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    contract_file = ROOT / "apps" / "contracts" / f"{argv[1]}.yml"
    contract = yaml.safe_load(contract_file.read_text())
    now = snapshot(load(argv[2]), contract.get("watch-env", []), contract.get("watch-modules", []),
                   contract.get("watch-finish-args", False))
    if len(argv) == 4 and argv[3] == "--write":
        contract["expect"] = now
        header = "".join(line for line in contract_file.read_text().splitlines(True) if line.startswith("#"))
        contract_file.write_text(header + yaml.safe_dump(contract, sort_keys=False, width=120))
        return 0
    expected = contract.get("expect")
    if expected == now:
        return 0
    print(f"{argv[1]}: upstream changed what the overlay depends on. Check the overlay, then run\n"
          f"  scripts/check-contract.py {argv[1]} <manifest> --write", file=sys.stderr)
    dump = lambda d: yaml.safe_dump(d, sort_keys=True, width=120).splitlines()
    print("\n".join(difflib.unified_diff(dump(expected), dump(now), "recorded", "upstream", lineterm="")),
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
