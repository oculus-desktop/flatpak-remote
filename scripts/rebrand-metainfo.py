#!/usr/bin/env python3
"""Rebrand the AppStream metadata of an elementary app that Oculus Desktop rebuilds.

usage: rebrand-metainfo.py <source-dir>

Rewrites every *.metainfo.xml(.in) / *.appdata.xml(.in) below <source-dir>/data (or the whole tree when there is no
data/ directory): the developer is the Oculus Desktop Project, links point at oculusdesktop.com and the central issue
tracker, donation/translate links and elementary issue links are dropped, and one "Based on upstream work" credit is
kept. Screenshots hosted by elementary show elementary OS, so they are dropped until Oculus ones exist. Idempotent.
"""
import os
import re
import sys

CREDIT = "<p>Based on upstream work by elementary, Inc.</p>"
TRACKER = "https://github.com/oculus-desktop/os-image/issues"


def transform(text):
    t = text
    t = re.sub(r'^[ \t]*<url type="(donation|translate)">[^<]*</url>\n', '', t, flags=re.M)
    t = re.sub(r'^[ \t]*<update_contact>[^<]*elementary[^<]*</update_contact>\n', '', t, flags=re.M)
    t = re.sub(r'(<url type="homepage">)[^<]*elementary[^<]*(</url>)', r'\1https://oculusdesktop.com/\2', t)
    t = re.sub(r'(<url type="help">)[^<]*elementary[^<]*(</url>)', r'\1https://oculusdesktop.com/help\2', t)
    t = re.sub(r'(<url type="bugtracker">)[^<]*(</url>)', rf'\1{TRACKER}\2', t)
    t = re.sub(r'<issue url="[^"]*elementary[^"]*">', '<issue>', t)
    t = t.replace('<developer id="org.elementaryos">', '<developer id="com.oculusdesktop">')
    t = t.replace('<name>elementary, Inc.</name>', '<name>Oculus Desktop Project</name>')
    t = t.replace('<project_group>elementary</project_group>', '<project_group>Oculus Desktop</project_group>')
    # Screenshots show elementary OS: drop them (the whole block when none is left)
    t = re.sub(r'\n[ \t]*<screenshot(?:\s[^>]*)?>(?:(?!</screenshot>).)*?https://[^<]*elementary[^<]*(?:(?!</screenshot>).)*?</screenshot>',
               '', t, flags=re.S)
    t = re.sub(r'\n[ \t]*<screenshots>\s*</screenshots>', '', t)
    if CREDIT not in t:
        m = re.search(r'\n  <description>\n(.*?)\n  </description>', t, flags=re.S)
        if m:
            t = t[:m.end(1)] + f"\n    {CREDIT}" + t[m.end(1):]
        else:
            t = re.sub(r'(\n  <summary>[^\n]*</summary>)', rf'\1\n  <description>\n    {CREDIT}\n  </description>', t, count=1)
    return t


def metainfo_files(root):
    base = os.path.join(root, "data") if os.path.isdir(os.path.join(root, "data")) else root
    for dirpath, _dirs, files in os.walk(base):
        for name in files:
            if re.search(r'\.(metainfo|appdata)\.xml(\.in)*$', name):
                yield os.path.join(dirpath, name)


def main(argv):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    changed = 0
    for path in metainfo_files(argv[1]):
        old = open(path, encoding="utf-8").read()
        new = transform(old)
        if new != old:
            open(path, "w", encoding="utf-8").write(new)
            changed += 1
            print(f"rebranded {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
