#!/usr/bin/env python3
"""Rename elementary app identifiers to com.oculusdesktop.* in an Oculus component repository (or check that none are left).

usage: rename-ids.py [--check] [--no-git] REPO_DIR...

Renamed (app-facing identity): application / AppStream / desktop-file / icon / binary / D-Bus / polkit / portal names,
and the gresource and D-Bus object paths derived from them (/io/elementary/<app> -> /com/oculusdesktop/<app>),
for the families in FAMILIES. io.elementary.appcenter becomes com.oculusdesktop.software.

Never renamed, because they are shared contracts with upstream Granite, GLib and third-party software:
  * GSettings schema ids, enum ids and their dconf paths (see masked contexts below, and *.gschema.xml* /
    *.override files, which are skipped entirely),
  * io.elementary.desktop.*, io.elementary.stylesheet*, io.elementary.granite*, io.elementary.pantheon.* and the other
    names that are not in FAMILIES,
  * Wayland protocol names (io_elementary_pantheon_*), org.pantheon.* names.

Several schema ids equal an app id (io.elementary.dock, .greeter, .notifications, .onboarding, .settings, .sideload ...).
Those are protected by masking the schema-use contexts before the rename: Settings (...), with_path (...),
lookup (...), SCHEMA constants, and every line that mentions gsettings or dconf.

--check does not write anything and exits 1 when a rename would still change something (CI use).
"""
import os
import re
import subprocess
import sys

FAMILIES = [
    "settings-daemon", "settings", "appcenter", "files-pkexec", "files", "terminal", "monitor", "onboarding",
    "feedback", "sideload", "shortcut-overlay", "greeter-session-manager", "greeter", "dock", "wingpanel", "panel",
    "notifications", "gala", "portals", "quick-settings", "installer", "initial-setup",
    # curated apps that Oculus rebuilds as Flatpaks under com.oculusdesktop.* (flatpak-remote)
    "calculator", "calendar", "camera", "capnet-assist", "code", "mail", "maps", "music", "photos-viewer", "photos",
    "screenshot", "tasks", "videos",
]
SPECIAL = {"appcenter": "software"}

FAMILY_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])io\.elementary\.(" + "|".join(sorted(FAMILIES, key=len, reverse=True)) + r")(?![A-Za-z0-9_-])")
_PATH_FAMILIES = sorted(set(FAMILIES) | {f.replace("-", "_") for f in FAMILIES}, key=len, reverse=True)
PATH_RE = re.compile(r"(?<![A-Za-z0-9_.-])/io/elementary/(" + "|".join(_PATH_FAMILIES) + r")(?![A-Za-z0-9_-])")
# File names are built from meson.project_name() plus a suffix, so a "-suffix" may follow the family name
BASENAME_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])io\.elementary\.(" + "|".join(sorted(FAMILIES, key=len, reverse=True)) + r")(?![A-Za-z0-9_])")
DBUS_APPCENTER_RE = re.compile(r"(?<![A-Za-z0-9_.-])io\.elementary\.AppCenter(?![A-Za-z0-9_-])")
PORTAL_RE = re.compile(r"org\.freedesktop\.impl\.portal\.desktop\.elementary\.")

SCHEMA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema-ids.txt")


def load_protected():
    ids = []
    for line in open(SCHEMA_FILE, encoding="utf-8"):
        line = line.strip()
        if line == "ambiguous:":
            break
        if line and not line.startswith("#"):
            ids.append(line)
    return re.compile(r"(?<![A-Za-z0-9_.-])(" + "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True))
                      + r")(?![A-Za-z0-9_-]|\.[A-Za-z])")


PROTECTED_RE = load_protected()

# Contexts in which the quoted id is a GSettings schema (or a dconf path): kept as is
MASK_RES = [
    re.compile(r"""with_path\s*\(\s*"[^"\n]*"\s*,\s*"[^"\n]*\""""),  # schema id and dconf path of a relocatable schema
    re.compile(r"""(?:Settings\s*\(\s*|with_path\s*\(\s*|lookup\s*\(\s*|g_settings_new(?:_with_path)?\s*\(\s*|"""
               r"""(?:SCHEMA|schema)\w*\s*[=:]\s*)"[^"\n]*\""""),
    re.compile(r"""\bschema(?:_id)?\s*=\s*"[^"\n]*\""""),
    re.compile(r"""\bpath\s*=\s*"[^"\n]*\""""),
]
DESKTOP_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])io\.elementary\.(" + "|".join(sorted(FAMILIES, key=len, reverse=True)) + r")(?=\.desktop(?![A-Za-z0-9_-]))")
GETTEXT_DOMAIN_RE = re.compile(
    r'gettext-domain="io\.elementary\.(' + "|".join(sorted(FAMILIES, key=len, reverse=True)) + r')"')
SKIP_NAME = re.compile(r"(\.gschema\.xml(\.in)*$|\.override(\.in)*$|^LICENSE|^COPYING|^COPYRIGHT)")
SKIP_DIRS = {".git", "po"}
SKIP_PATH_RE = re.compile(r"(\.patch$|\.diff$|(^|/)tests/test_rebrand_metainfo\.py$|(^|/)(rename-ids\.py|schema-ids\.txt)$)")  # diffs against old tags, upstream sample data
BINARY_EXT = (".png", ".jpg", ".gz", ".xz", ".ttf", ".ico", ".mo", ".gresource", ".webp", ".pdf")


def new_family(f):
    return SPECIAL.get(f, f)


def _path_repl(m):
    fam = m.group(1)
    underscore = "_" in fam
    new = new_family(fam.replace("_", "-"))
    return "/com/oculusdesktop/" + (new.replace("-", "_") if underscore else new)


def schema_ids_of(texts):
    """Schema, enum and flags ids declared by the gschema files among texts (the ids the app is built against)."""
    ids = set()
    for text in texts:
        ids.update(re.findall(r'<(?:schema|enum|flags)\b[^>]*\bid="([^"]+)"', text))
    return ids


def project_name_of(meson_text):
    m = re.search(r"project\s*\(\s*['\"]([^'\"]+)['\"]", meson_text or "")
    return m.group(1) if m else None


def restore_derived_schema_ids(text, project, schema_ids):
    """Schema ids built from the project name (Constants.PROJECT_NAME + ".saved-state", meson.project_name() + '...')
    become the literal original id, because the installed schema keeps its upstream id when the project is renamed."""
    if not project or not schema_ids:
        return text

    def lit(m):
        suffix = m.group("suffix")
        if project + suffix in schema_ids:
            q = m.group("q")
            return f"{q}{project}{suffix}{q}"
        return m.group(0)

    return re.sub(r"""(?:\b[\w.]*PROJECT_NAME|meson\.project_name\s*\(\s*\))\s*\+\s*(?P<q>["'])(?P<suffix>\.[^"'\n]*)(?P=q)""",
                  lit, text)


def protected_schema_re(schema_ids):
    """Schema ids that carry an app suffix (io.elementary.code.settings). The bare ids that equal an app id stay with
    the masked contexts, because the same string is also the application id."""
    keep = sorted((i for i in schema_ids if i.count(".") >= 3 or (i.count(".") == 2 and not FAMILY_RE.fullmatch(i))),
                  key=len, reverse=True)
    if not keep:
        return None
    # not when the id is the start of a file name (io.elementary.code.plugins.spell.gschema.xml): files follow the app
    return re.compile(r"(?<![A-Za-z0-9_.-])(" + "|".join(re.escape(i) for i in keep)
                      + r")(?![A-Za-z0-9_-]|(?:\.[A-Za-z0-9_-]+)*\.(?:gschema|gresource|override|desktop|metainfo|appdata|service|svg|png|xml|in|css|ui)\b)")


def rename_text(text, protect=None):
    """Return text with ids renamed, skipping masked schema contexts and gsettings/dconf lines."""
    keep = []

    def mask(m):
        keep.append(m.group(0))
        return f"\x00K{len(keep) - 1}\x00"

    out_lines = []
    for line in text.split("\n"):
        if re.search(r"gsettings|dconf", line):
            out_lines.append(line)
            continue
        for mre in MASK_RES:
            line = mre.sub(mask, line)
        line = PROTECTED_RE.sub(mask, line)
        if protect is not None:
            line = protect.sub(mask, line)
        line = DBUS_APPCENTER_RE.sub("com.oculusdesktop.Software", line)
        line = FAMILY_RE.sub(lambda m: "com.oculusdesktop." + new_family(m.group(1)), line)
        line = PATH_RE.sub(_path_repl, line)
        line = PORTAL_RE.sub("org.freedesktop.impl.portal.desktop.oculus.", line)
        out_lines.append(line)
    text = "\n".join(out_lines)
    return re.sub(r"\x00K(\d+)\x00", lambda m: keep[int(m.group(1))], text)


def rename_basename(name):
    # schema files keep their schema ids inside but follow the app in their file names (meson refers to them by name)
    if re.search(r"(\.override(\.in)*$|^LICENSE|^COPYING|^COPYRIGHT)", name):
        return name
    new = BASENAME_RE.sub(lambda m: "com.oculusdesktop." + new_family(m.group(1)), name)
    new = PORTAL_RE.sub("org.freedesktop.impl.portal.desktop.oculus.", new)
    return DBUS_APPCENTER_RE.sub("com.oculusdesktop.Software", new)


def tracked_files(repo, use_git):
    if use_git:
        out = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True, check=True).stdout
        return [f for f in out.decode().split("\0") if f]
    result = []
    for dirpath, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            result.append(os.path.relpath(os.path.join(dirpath, f), repo))
    return result


def process(repo, check, use_git):
    changed_files, renamed = [], []
    schema_ids, project = set(), None
    for rel in tracked_files(repo, use_git):
        path = os.path.join(repo, rel)
        if rel == "meson.build" and os.path.isfile(path):
            project = project_name_of(open(path, encoding="utf-8", errors="replace").read())
        if re.search(r"\.gschema\.xml(\.in)*$", rel) and os.path.isfile(path):
            schema_ids |= schema_ids_of([open(path, encoding="utf-8", errors="replace").read()])
    protect = protected_schema_re(schema_ids)
    for rel in tracked_files(repo, use_git):
        top = rel.split("/")[0]
        base = os.path.basename(rel)
        if (top in SKIP_DIRS or re.search(r"^(LICENSE|COPYING|COPYRIGHT)", base) or rel.endswith(BINARY_EXT)
                or SKIP_PATH_RE.search(rel)):
            continue
        path = os.path.join(repo, rel)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        try:
            raw = open(path, "rb").read()
            if b"\0" in raw[:4096]:
                continue
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "<schemalist" in text or re.search(r"\.override(\.in)*$", base):
            # schema ids stay; only the desktop-file ids in default values (launcher lists, associations) follow the apps
            new = DESKTOP_ID_RE.sub(lambda m: "com.oculusdesktop." + new_family(m.group(1)), text)
            new = GETTEXT_DOMAIN_RE.sub(lambda m: 'gettext-domain="com.oculusdesktop.' + new_family(m.group(1)) + '"', new)
            if new != text:
                changed_files.append(rel)
                if not check:
                    open(path, "w", encoding="utf-8").write(new)
            continue
        new = rename_text(restore_derived_schema_ids(text, project, schema_ids), protect)
        if new != text:
            changed_files.append(rel)
            if not check:
                open(path, "w", encoding="utf-8").write(new)
    # file and directory renames (deepest first)
    all_paths = set()
    for rel in tracked_files(repo, use_git):
        parts = rel.split("/")
        for i in range(1, len(parts) + 1):
            all_paths.add("/".join(parts[:i]))
    for rel in sorted(all_paths, key=lambda p: -p.count("/")):
        base = os.path.basename(rel)
        if rel.split("/")[0] in SKIP_DIRS and not re.fullmatch(r"po/[^/]+\.pot", rel):
            continue  # translation catalogs are regenerated; only the template follows the project name
        nb = rename_basename(base)
        if nb != base:
            dest = os.path.join(os.path.dirname(rel), nb)
            renamed.append((rel, dest))
            if not check:
                src, dst = os.path.join(repo, rel), os.path.join(repo, dest)
                if os.path.exists(src):
                    if use_git:
                        subprocess.run(["git", "-C", repo, "mv", rel, dest], check=True)
                    else:
                        os.rename(src, dst)
    return changed_files, renamed


def main(argv):
    check = "--check" in argv
    use_git = "--no-git" not in argv
    repos = [a for a in argv[1:] if not a.startswith("--")]
    if not repos:
        print(__doc__, file=sys.stderr)
        return 2
    dirty = False
    for repo in repos:
        files, renamed = process(repo, check, use_git)
        print(f"{os.path.basename(os.path.abspath(repo))}: {len(files)} files with ids, {len(renamed)} renames")
        if check:
            for f in files:
                print(f"  would change: {f}")
            for a, b in renamed:
                print(f"  would rename: {a} -> {b}")
        dirty = dirty or bool(files or renamed)
    return 1 if (check and dirty) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
