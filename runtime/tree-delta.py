#!/usr/bin/env python3
"""Copy to <out> only what differs between two trees.

usage: tree-delta.py <base-tree> <new-tree> <out-dir>

A path is kept when it is new, or its type, symlink target, permissions or contents differ from the base. Paths under
the excluded prefixes are ignored. Deletions are not represented (runtime layers only add or replace).
"""
import filecmp
import os
import shutil
import stat
import sys

EXCLUDE = ("lib/sysimage", "share/doc", "share/man", "share/info")


def differs(base, new):
    try:
        bst = os.lstat(base)
    except FileNotFoundError:
        return True
    nst = os.lstat(new)
    if stat.S_IFMT(bst.st_mode) != stat.S_IFMT(nst.st_mode):
        return True
    if stat.S_ISLNK(nst.st_mode):
        return os.readlink(base) != os.readlink(new)
    if stat.S_ISREG(nst.st_mode):
        return stat.S_IMODE(bst.st_mode) != stat.S_IMODE(nst.st_mode) or not filecmp.cmp(base, new, shallow=False)
    return False


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    base, new, out = argv[1:]
    kept = 0
    for root, dirs, files in os.walk(new):
        rel_root = os.path.relpath(root, new)
        dirs[:] = [d for d in dirs if not _excluded(os.path.normpath(os.path.join(rel_root, d)))
                   and not os.path.islink(os.path.join(root, d))]
        for name in files + [d for d in os.listdir(root) if os.path.islink(os.path.join(root, d)) and os.path.isdir(os.path.join(root, d))]:
            rel = os.path.normpath(os.path.join(rel_root, name))
            if _excluded(rel):
                continue
            src = os.path.join(new, rel)
            if differs(os.path.join(base, rel), src):
                dst = os.path.join(out, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.islink(src):
                    os.symlink(os.readlink(src), dst)
                else:
                    shutil.copy2(src, dst)
                kept += 1
    print(f"{kept} files differ from the base")
    return 0


def _excluded(rel):
    return any(rel == p or rel.startswith(p + "/") for p in EXCLUDE)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
