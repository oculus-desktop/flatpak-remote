#!/usr/bin/env python3
"""Fail when a binary links to a library that none of the given trees has.

usage: check-elf-deps.py (--elf32 | --elf64) <tree> [--also <tree> ...] [--allow <soname> ...] [--allow-list <file> ...]
<tree> is checked; --also trees only provide libraries (the runtime, an extension), as do the names in --allow-list.
"""
import os
import pathlib
import re
import subprocess
import sys


def elf_class(path):
    try:
        with open(path, "rb") as f:
            head = f.read(5)
    except OSError:
        return None
    return {1: 32, 2: 64}.get(head[4]) if len(head) == 5 and head[:4] == b"\x7fELF" else None


def needed(path):
    out = subprocess.run(["readelf", "-d", str(path)], capture_output=True, text=True).stdout
    return re.findall(r"\(NEEDED\).*\[(.+?)\]", out)


def provided(trees, bits):
    names = set()
    for tree in trees:
        for dirpath, _, files in os.walk(tree):
            for name in files:
                if ".so" in name:
                    path = os.path.join(dirpath, name)
                    # A link that dangles here (it points at its install path) counts by name
                    if os.path.islink(path) or elf_class(path) == bits:
                        names.add(name)
    return names


def missing(tree, also, bits, allow=()):
    have = provided([tree, *also], bits) | set(allow)
    problems = []
    for path in sorted(pathlib.Path(tree).rglob("*")):
        if path.is_file() and not path.is_symlink() and elf_class(path) == bits:
            problems += [(path.relative_to(tree).as_posix(), lib) for lib in needed(path) if lib not in have]
    return problems


def main(argv):
    if len(argv) < 3 or argv[1] not in ("--elf32", "--elf64"):
        print(__doc__, file=sys.stderr)
        return 2
    bits, tree, also, allow = int(argv[1][5:]), argv[2], [], []
    for flag, value in zip(argv[3::2], argv[4::2]):
        if flag == "--also":
            also.append(value)
        elif flag == "--allow-list":
            allow += pathlib.Path(value).read_text().split()
        else:
            allow.append(value)
    problems = missing(tree, also, bits, allow)
    for path, lib in problems:
        print(f"{path} needs {lib}, which is not there", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
