#!/bin/bash
# Run the Mono extension's tree in a Fedora container as Oculus apps will: mounted at /app/extensions/mono, with no Mono in /usr
# (the libraries Mono links to are installed, as the Platform provides them).
#   smoke-test.sh <tree>        <tree> is what EXT_TREE_OUT=<dir> mono/build.sh made
# Needs host podman.
set -euo pipefail
tree=$(realpath "${1:?usage: smoke-test.sh <tree>}")
podman run --rm -v "$tree:/ext:ro,Z" registry.fedoraproject.org/fedora:45 bash -euxc '
dnf -y install mono-core >/dev/null 2>&1
# Keep what Mono links to, drop Mono: the extension must be all there is
dnf -y remove --noautoremove mono-core mono-data mono-web mono-winforms mono-wcf mono-mvc mono-extras mono-data-sqlite >/dev/null 2>&1 || true
rm -rf /usr/lib/mono /usr/lib64/libmono* /etc/mono /usr/bin/mono*
mkdir -p /app/extensions && cp -a /ext /app/extensions/mono
export PATH=/app/extensions/mono/bin:$PATH LD_LIBRARY_PATH=/app/extensions/mono/lib64
mono --version | head -1
cat > /tmp/hello.cs <<CS
using System;
using System.Collections.Generic;
using System.Linq;
class Hello { static void Main() { Console.WriteLine("hello " + new List<int>{1,2,3}.Sum()); } }
CS
mcs -out:/tmp/hello.exe /tmp/hello.cs
mono /tmp/hello.exe | grep -q "hello 6"
# The runtime reads its assemblies and configuration from the extension, not from /usr
mono --version | grep -q Mono
test ! -e /usr/lib/mono
echo SMOKE TEST PASSED
'
