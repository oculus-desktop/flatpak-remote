#!/usr/bin/env python3
"""Write which of the platform's libraries a built app uses, as a JSON list of file names.

usage: app-deps.py <app files tree> <out.json>
These are the libraries its 64-bit binaries link to (DT_NEEDED) and it doesn't bring itself, plus libpython for an
app that installs Python modules (they live in a directory named after the Python version). The app is rebuilt when
one of them changes (check-upstream.py). Libraries opened at run time are picked up without a rebuild.
"""
import json
import os
import re
import struct
import sys

PT_LOAD, PT_DYNAMIC, DT_NULL, DT_NEEDED, DT_STRTAB = 1, 2, 0, 1, 5


def needed(path):
    """DT_NEEDED names of a little-endian 64-bit ELF file; [] for anything else."""
    with open(path, "rb") as f:
        head = f.read(64)
        if len(head) < 64 or head[:6] != b"\x7fELF\x02\x01":
            return []
        phoff, phentsize, phnum = struct.unpack_from("<Q", head, 32)[0], *struct.unpack_from("<HH", head, 54)
        loads, dynamic = [], None
        for i in range(phnum):
            f.seek(phoff + i * phentsize)
            kind, _, offset, address, _, size = struct.unpack("<IIQQQQ", f.read(40))
            if kind == PT_LOAD:
                loads.append((address, offset, size))
            elif kind == PT_DYNAMIC:
                dynamic = (offset, size)
        if dynamic is None:
            return []
        f.seek(dynamic[0])
        data = f.read(dynamic[1])
        names, table = [], None
        for tag, value in struct.iter_unpack("<QQ", data[:len(data) // 16 * 16]):
            if tag == DT_NULL:
                break
            if tag == DT_NEEDED:
                names.append(value)
            elif tag == DT_STRTAB:
                table = value
        start = next((o + table - a for a, o, s in loads if table is not None and a <= table < a + s), None)
        if start is None:
            return []
        result = []
        for name in names:
            f.seek(start + name)
            result.append(f.read(256).split(b"\0")[0].decode(errors="replace"))
        return result


def app_deps(tree):
    own, wanted = set(), set()
    for directory, _, files in os.walk(tree):
        match = re.fullmatch(r"python(\d+\.\d+)", os.path.basename(directory))
        if match and os.path.basename(os.path.dirname(directory)) in ("lib", "lib64"):
            wanted.add(f"libpython{match.group(1)}.so.1.0")
        for name in files:
            if ".so" in name:
                own.add(name)
            path = os.path.join(directory, name)
            if not os.path.islink(path) and os.path.isfile(path):
                wanted.update(needed(path))
    return sorted(wanted - own)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[2], "w") as out:
        json.dump(app_deps(sys.argv[1]), out)
