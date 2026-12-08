#!/usr/bin/env python3
"""Work out which RPM Fusion RPMs the Extra Codecs extension downloads, and check the rest is in the runtime.

usage: resolve.py <packages.txt> <runtime-files,comma separated> [--arch=i686] [dnf args ...]

<runtime-files> are lists of package names that are in the runtime: state/platform-versions.txt (the published Platform,
not the SDK, which has libraries that apps do not get) and the
Fedora package lists in runtime/ (what the next runtime build adds), so a library added to a list but not yet published counts.

Starts from the packages in packages.txt, follows their dependencies, and splits the result into
  - RPM Fusion packages  -> the extension's extra data (printed as JSON on stdout: name, version, repoid, location)
  - Fedora packages      -> must already be in the runtime (a name in those lists), or the build fails
--arch=i686 resolves the 32-bit extension; <runtime-files> then name what the i386 extension has.
The dnf args choose the repositories (for example --repofrompath=... --repo=...), so CI and tests can point it at mirrors.
"""
import json
import re
import subprocess
import sys

# repo ids of RPM Fusion free ("rpmfusion-free", "rpmfusion-free-updates"); a test can name its own mirror the same way
FUSION_PREFIX = "rpmfusion-"


def dnf(args, extra):
    out = subprocess.run(["dnf", "-q", "repoquery"] + extra + args, capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"dnf failed: {out.stderr.strip()}")
    return [l for l in out.stdout.splitlines() if l.strip()]


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    wanted = [l.split()[0] for l in open(argv[1]) if l.strip() and not l.lstrip().startswith("#")]
    runtime = set()
    for path in argv[2].split(","):
        runtime |= {l.split()[0] for l in open(path) if l.strip() and not l.lstrip().startswith(("#", "!"))}
    extra = argv[3:]
    arch = "x86_64"
    if extra and extra[0].startswith("--arch="):
        arch, extra = extra[0].split("=", 1)[1], extra[1:]
    arches = f"--arch={arch},noarch"
    row_qf = ["--qf", "%{name}|%{repoid}|%{version}-%{release}|%{location}\n"]
    provider_cache = {}

    def providers(cap):
        """[(name, repoid)] of the packages that provide a requirement."""
        if cap not in provider_cache:
            rows = dnf(["--whatprovides", cap, "--latest-limit=1", arches, "--qf", "%{name}|%{repoid}\n"], extra)
            provider_cache[cap] = [tuple(r.split("|", 1)) for r in rows]
        return provider_cache[cap]

    fusion, missing, queue = {}, set(), list(wanted)
    while queue:
        name = queue.pop()
        if name in fusion:
            continue
        rows = dnf(["--latest-limit=1", arches, name] + row_qf, extra)
        if not rows:
            raise SystemExit(f"{name} is not in the configured repositories")
        n, repo, ver, loc = rows[0].split("|", 3)
        if not repo.startswith(FUSION_PREFIX):
            raise SystemExit(f"{name} is not an RPM Fusion package ({repo})")
        fusion[n] = {"name": n, "version": ver, "repoid": repo, "location": loc}
        for cap in dnf(["--requires", "--latest-limit=1", arches, n], extra):
            cap = cap.strip()
            if not cap or cap.startswith("rpmlib("):
                continue
            # "libheif(x86-64) = 1.23.5": the freeworld plugins are built against one libheif; the runtime has a newer
            # patch release of the same library, which keeps its ABI, so ask for the package without the version
            exact = re.match(r"^(\S+) = (\S+)$", cap)
            if exact:
                cap = exact.group(1)
            provs = providers(cap)
            if any(pn in runtime for pn, _ in provs):
                continue                        # already satisfied by the runtime
            fus = [pn for pn, pr in provs if pr.startswith(FUSION_PREFIX)]
            if fus:
                queue.append(sorted(fus)[0])    # an RPM Fusion package supplies it
            elif provs and provs[0][0] != n:
                missing.add(f"{provs[0][0]} (for {cap})")
            elif not provs:
                missing.add(f"nothing provides {cap}")
    if missing:
        print("The codecs need these, which are not in the Oculus runtime:", file=sys.stderr)
        for m in sorted(missing):
            print("  " + m, file=sys.stderr)
        return 1
    json.dump(sorted(fusion.values(), key=lambda p: p["name"]), sys.stdout, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
