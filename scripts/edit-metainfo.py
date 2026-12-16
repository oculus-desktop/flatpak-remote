#!/usr/bin/env python3
"""Edit the AppStream description of an upstream app's metainfo, as its overlay asks.

usage: edit-metainfo.py <source-dir> <app-id>

The overlay (apps/overlays/<app-id>.yml) may carry
  metainfo:
    description:
      - {match: "text", with: "<p>new</p>"}     replace the <p> or <ul> block of <description> that contains `match`
      - {match: "text", with: ""}               delete it
`with` may hold several blocks. A rule that matches no block (or more than one) is an error, so an upstream rewrite of
the text fails the build instead of leaving a description that is wrong for the Oculus build. Used where the upstream text
describes the Flatpak as upstream builds it (SDK, permissions) and the Oculus build differs. Does nothing without a
`metainfo` key. Exit status 0 on success, 1 when a rule does not apply.
"""
import pathlib
import re
import sys
import textwrap

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
BLOCK = re.compile(r"[ \t]*<(p|ul)>.*?</\1>\n?", re.S)


def edit_description(text, rules):
    m = re.search(r"(<description>\n)(.*?)(\n?[ \t]*</description>)", text, re.S)
    if not m:
        raise ValueError("the metainfo has no <description>")
    body = m.group(2) + "\n"
    for rule in rules:
        hits = [b for b in BLOCK.finditer(body) if rule["match"] in b.group(0)]
        if len(hits) != 1:
            raise ValueError(f"metainfo rule {rule['match']!r} matches {len(hits)} description blocks, expected 1")
        new = rule.get("with") or ""
        indent = re.match(r"[ \t]*", hits[0].group(0)).group(0)
        if new:
            new = "".join(indent + line + "\n" for line in textwrap.dedent(new).strip("\n").splitlines())
        body = body[:hits[0].start()] + new + body[hits[0].end():]
    return text[:m.start(2)] + body.rstrip("\n") + text[m.end(2):]


def metainfo_files(root):
    # `.appdata.xml` is AppStream's older name, which some upstream packages still use
    for pattern in ("*.metainfo.xml", "*.appdata.xml"):
        yield from pathlib.Path(root).rglob(pattern)


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    root, app_id = argv[1], argv[2]
    overlay = ROOT / "apps" / "overlays" / f"{app_id}.yml"
    metainfo = (yaml.safe_load(overlay.read_text()) or {}).get("metainfo", {}) if overlay.exists() else {}
    rules = metainfo.get("description", [])
    if not rules:
        return 0
    files = [p for p in metainfo_files(root) if p.name in (f"{app_id}.metainfo.xml", f"{app_id}.appdata.xml")]
    if not files:
        print(f"edit-metainfo: no {app_id}.metainfo.xml below {root}", file=sys.stderr)
        return 1
    for path in files:
        try:
            path.write_text(edit_description(path.read_text(encoding="utf-8"), rules), encoding="utf-8")
        except ValueError as e:
            print(f"edit-metainfo: {path}: {e}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
