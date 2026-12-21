#!/usr/bin/env python3
"""Adds the translations of the texts our patches bring to openbnet's language files.

Merged at build time rather than patched in: upstream adds to the end of those files all the time.

usage: add-translations.py <translations.json> <upstream's lang folder>
"""
import json
import pathlib
import sys


def add(ours, folder):
    """`ours` is {English text: {locale: translation}}. Upstream's own translation of a text wins."""
    files = sorted(folder.glob("*.json"))
    if not files:
        sys.exit(f"no language files in {folder}")
    for file in files:
        words = json.loads(file.read_text(encoding="utf-8"))
        for text, translations in ours.items():
            if file.stem in translations:
                words.setdefault(text, translations[file.stem])
        file.write_text(json.dumps(words, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    add(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")), pathlib.Path(sys.argv[2]))
