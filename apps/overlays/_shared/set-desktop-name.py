#!/usr/bin/env python3
"""Set `desktopName` in the package.json inside an Electron app.asar.

usage: set-desktop-name.py <app.asar> <name.desktop>

What patch-electron-desktop-filename does in the Electron BaseApp; that one is written in Go, which our SDK lacks.
An asar is a 16-byte size header, a JSON index padded to 4 bytes, then the files' bytes, at offsets counted from the end
of the index. The new package.json is appended and the index points at it; the other files do not move.
"""
import hashlib
import json
import os
import struct
import sys


def read(data):
    _, header_size, _, length = struct.unpack_from("<4I", data)
    return json.loads(data[16:16 + length]), data[8 + header_size:]


def write(index, body):
    text = json.dumps(index, separators=(",", ":")).encode()
    padded = text + b"\0" * (-len(text) % 4)
    return struct.pack("<4I", 4, len(padded) + 8, len(padded) + 4, len(text)) + padded + body


def set_desktop_name(data, name):
    index, body = read(data)
    entry = index["files"]["package.json"]
    start = int(entry["offset"])
    package = json.loads(body[start:start + entry["size"]])
    package["desktopName"] = name
    new = json.dumps(package, indent=2).encode()
    entry.update(offset=str(len(body)), size=len(new))
    if integrity := entry.get("integrity"):
        size = integrity["blockSize"]
        integrity["hash"] = hashlib.sha256(new).hexdigest()
        integrity["blocks"] = [hashlib.sha256(new[i:i + size]).hexdigest() for i in range(0, len(new), size)]
    return write(index, body + new)


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    path, name = argv[1], argv[2]
    with open(path, "rb") as f:
        data = f.read()
    with open(path + ".new", "wb") as f:
        f.write(set_desktop_name(data, name))
    os.replace(path + ".new", path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
