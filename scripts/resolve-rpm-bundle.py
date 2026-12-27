#!/usr/bin/env python3
"""Resolve a list of Fedora packages and their dependencies, and fetch them with checked signatures.

usage: resolve-rpm-bundle.py resolve <list> --arch <arch> [--have <arch>=<file> ...] [-- <dnf args>]
       resolve-rpm-bundle.py fetch <lock.json> <dir>

`resolve` writes a JSON lock to stdout: [{name, arch, evr, url}], sorted. <list> has one package per line:
    name            a package of --arch
    name.arch       a package of another architecture
    -name           never include this package (nor follow its dependencies); may be a shell pattern
    @noarch         also take architecture-independent packages (names and dependencies); without it they are skipped
`--have` names, per architecture, a file of "<name> [version]" lines (or a lock) of packages that are already there
(the runtime's, the i386 extension's): they are left out.
Dependencies are only followed within the architecture of the package that needs them.

`fetch` downloads the locked RPMs into <dir>, verifies Fedora's signature on each and adds file, sha256 and size.
"""
import fnmatch
import hashlib
import json
import pathlib
import subprocess
import sys

QUERY = "%{name}|%{arch}|%{evr}|%{location}\\n"
ARCHES = ("i686", "x86_64")


def read_list(path, default_arch):
    """(wanted by arch, excluded patterns, whether noarch packages count)."""
    wanted, excluded, noarch = {}, set(), False
    for line in pathlib.Path(path).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if line == "@noarch":
            noarch = True
            continue
        if line.startswith("-"):
            excluded.add(line[1:])
            continue
        name, dot, arch = line.rpartition(".")
        if not dot or arch not in ARCHES:
            name, arch = line, default_arch
        wanted.setdefault(arch, []).append(name)
    return wanted, excluded, noarch


def read_have(path):
    text = pathlib.Path(path).read_text()
    if text.lstrip().startswith("["):
        return {row["name"] for row in json.loads(text)}
    return {line.split()[0] for line in text.splitlines()
            if line.strip() and not line.startswith("#")}


def repoquery(args, dnf_args=()):
    # Never Fedora's Cisco repository: we would be publishing Cisco's H.264 codec (noopenh264 stands in for it)
    out = subprocess.run(["dnf", "-q", "repoquery", "--disablerepo=fedora-cisco-openh264", "--latest-limit=1",
                          "--queryformat", QUERY, *dnf_args, *args],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"dnf failed: {out.stderr.strip()}")
    rows = {}
    for line in out.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 4:
            name, arch, evr, url = parts
            rows[name] = {"name": name, "arch": arch, "evr": evr, "url": url}
    return rows


def closure(wanted, excluded, have, query, noarch=False):
    """{(name, arch): row} of the wanted packages and what they need. `query(args)` returns {name: row}."""
    result = {}
    for arch, names in sorted(wanted.items()):
        arches = f"--arch={arch},noarch" if noarch else f"--arch={arch}"
        found = query([arches, *names])
        missing = sorted(set(names) - set(found))
        if missing:
            raise SystemExit(f"not in the repositories for {arch}: {' '.join(missing)}")
        queue = dict(found)
        while queue:
            for name, row in queue.items():
                result[(name, row["arch"])] = row
            deps = query([arches, "--providers-of=requires", *sorted(queue)])
            queue = {name: row for name, row in deps.items()
                     if (name, row["arch"]) not in result and name not in have.get(arch, ())
                     and not any(fnmatch.fnmatchcase(name, pattern) for pattern in excluded)}
    return result


def lock_hash(rows):
    """Identity of a lock: which packages at which versions (not which mirror they came from)."""
    keys = sorted((r["name"], r["arch"], r["evr"]) for r in rows)
    return hashlib.sha256("".join(" ".join(k) + "\n" for k in keys).encode()).hexdigest()[:16]


def resolve(argv):
    dnf_args = []
    if "--" in argv:
        argv, dnf_args = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    arch, have = None, {}
    for flag, value in zip(argv[1::2], argv[2::2]):
        if flag == "--arch":
            arch = value
        elif flag == "--have":
            have_arch, _, path = value.partition("=")
            have[have_arch] = read_have(path)
    wanted, excluded, noarch = read_list(argv[0], arch)
    found = closure(wanted, excluded, have, lambda a: repoquery(a, dnf_args), noarch)
    json.dump([found[k] for k in sorted(found)], sys.stdout, indent=1)
    sys.stdout.write("\n")


def fetch(lock, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rows = json.loads(pathlib.Path(lock).read_text())
    specs = [f"{r['name']}-{r['evr']}.{r['arch']}" for r in rows]
    subprocess.run(["dnf", "-y", "download", "--destdir", str(out), *specs], check=True)
    for row in rows:
        # The file name carries no epoch
        path = out / f"{row['name']}-{row['evr'].split(':', 1)[-1]}.{row['arch']}.rpm"
        check = subprocess.run(["rpmkeys", "--checksig", str(path)], capture_output=True, text=True)
        if check.returncode != 0 or "signatures OK" not in check.stdout:
            raise SystemExit(f"bad signature: {path.name}: {check.stdout.strip()}")
        row["file"] = path.name
        row["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        row["size"] = path.stat().st_size
    pathlib.Path(lock).write_text(json.dumps(rows, indent=1) + "\n")


def main(argv):
    if len(argv) >= 3 and argv[1] == "resolve":
        resolve(argv[2:])
    elif len(argv) == 4 and argv[1] == "fetch":
        fetch(argv[2], argv[3])
    elif len(argv) == 3 and argv[1] == "hash":
        print(lock_hash(json.loads(pathlib.Path(argv[2]).read_text())))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
