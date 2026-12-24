#!/usr/bin/env python3
"""Publish one app's debug symbols, from what add-minidebuginfo.sh packed.

usage: publish-debug.py <debug-app.tar>
Runs oculus-debuginfod's publisher (DEBUGINFOD_TOOL: a checkout of that repository), which signs each build-id's
artifact with OCULUS_SIGNING_KEY and logs in with GHCR_USER and GHCR_TOKEN.
"""
import os
import pathlib
import subprocess
import sys
import tarfile
import tempfile

REPOSITORY = "ghcr.io/oculus-desktop/debuginfo/flatpak"
# Where flatpak-builder builds each module, so what the debuginfo calls the sources
SOURCES_AT = "/run/build"


def publish(archive, tool=None, key=None, runner=subprocess.run):
    tool = tool or os.environ.get("DEBUGINFOD_TOOL")
    key = key or os.environ.get("OCULUS_SIGNING_KEY")
    if not tool or not key:
        raise ValueError("DEBUGINFOD_TOOL and OCULUS_SIGNING_KEY are needed to publish debug symbols")
    with tempfile.TemporaryDirectory() as work:
        work = pathlib.Path(work)
        # The archive comes from a job that ran third-party code: nothing in it may land outside this directory
        with tarfile.open(archive) as packed:
            packed.extractall(work, filter="data")
        runner([sys.executable, str(pathlib.Path(tool) / "publish" / "publish-debuginfo.py"), "--repo", REPOSITORY,
                "trees", "--binaries", str(work / "binaries"), "--debug", str(work / "debug"),
                f"--sources={work / 'sources'}={SOURCES_AT}"],
               check=True, env=dict(os.environ, SIGNING_KEY=key))


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    publish(argv[1])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
