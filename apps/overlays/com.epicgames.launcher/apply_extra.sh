#!/bin/sh
# Runs on the user's machine after the download. Unpacks Epic's .deb (an ar archive of control.tar and data.tar) into
# /app/extra as bin/ and lib/, the layout the launcher finds its files in. Nothing of Epic's is in the image.
set -e
python3 - <<'PY'
import io, os, tarfile

with open("EpicGamesLauncher-x86_64.deb", "rb") as deb:
    if deb.read(8) != b"!<arch>\n":
        raise SystemExit("not a .deb")
    data = None
    while True:
        header = deb.read(60)
        if len(header) < 60:
            break
        name, size = header[:16].decode().strip().rstrip("/"), int(header[48:58])
        body = deb.read(size)
        if size % 2:
            deb.read(1)
        if name.startswith("data.tar"):
            data = body
            break
if data is None:
    raise SystemExit("the .deb has no data.tar")
wanted = ("usr/bin/EpicGamesLauncher", "usr/lib/epic-games-launcher")
with tarfile.open(fileobj=io.BytesIO(data)) as tar:
    members = []
    for member in tar:
        name = os.path.normpath(member.name)
        if name == wanted[0] or name == wanted[1] or name.startswith(wanted[1] + "/"):
            member.name = name[len("usr/"):]
            members.append(member)
    tar.extractall("/app/extra", members=members, filter="data")
PY
chmod 755 bin/EpicGamesLauncher 2>/dev/null || chmod 755 /app/extra/bin/EpicGamesLauncher
rm -f EpicGamesLauncher-x86_64.deb
