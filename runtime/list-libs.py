#!/usr/bin/env python3
"""Write {library file name: hash of its content} for a runtime tree.

usage: list-libs.py <runtime /usr tree> <out.json>
Apps are rebuilt when the hash of a library they link to changes (scripts/check-upstream.py), so this follows the
content of each file, not package versions.
"""
import hashlib
import json
import os
import re
import sys

LIBRARY = re.compile(r"\.so(\.[0-9]+)*$")


def elf64(path):
    with open(path, "rb") as f:
        return f.read(5) == b"\x7fELF\x02"


def real_path(root, path):
    """Follow links inside the tree: an absolute target (/usr/..., /lib64/...) means the runtime's own."""
    for _ in range(40):
        if not os.path.islink(path):
            return path
        target = os.readlink(path)
        if os.path.isabs(target):
            path = os.path.join(root, target.lstrip("/").removeprefix("usr/"))
        else:
            path = os.path.normpath(os.path.join(os.path.dirname(path), target))
    return path


def libraries(root):
    found = {}
    for top in ("lib64", "lib"):
        # Shallowest first: the loader's own directory wins over a private one of the same name
        for directory, subdirectories, files in sorted(os.walk(os.path.join(root, top)),
                                                       key=lambda w: (w[0].count(os.sep), w[0])):
            for name in sorted(files + subdirectories):
                if name in found or not LIBRARY.search(name):
                    continue
                path = real_path(root, os.path.join(directory, name))
                if os.path.isfile(path) and elf64(path):
                    with open(path, "rb") as f:
                        found[name] = hashlib.file_digest(f, "sha256").hexdigest()[:16]
    return found


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    listed = libraries(sys.argv[1].rstrip("/"))
    with open(sys.argv[2], "w") as out:
        json.dump(listed, out, indent=0, sort_keys=True)
        out.write("\n")
    print(f"{len(listed)} libraries")
