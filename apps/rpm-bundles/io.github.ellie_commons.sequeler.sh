#!/bin/bash
# Install the RPMs of io.github.ellie_commons.sequeler.txt into /app (run by flatpak-builder, with the RPMs in the current directory).
#
# Fedora's layout is kept: usr/lib64 -> /app/lib64, usr/share -> /app/share. The runtime's /usr is read-only, so /app is the only
# place the files can go. Two things follow:
#   - the dynamic loader only searches /app/lib, so each library is also linked there;
#   - Fedora's libgda is built without binreloc, so it looks for its providers and data in the directories compiled into it
#     (/usr/lib64, /usr/share, ...). Each of those strings is replaced by the same string with /app in place of /usr (the same length,
#     so nothing moves), and /app/lib64/libgda-5.0/providers is where the providers are.
set -euo pipefail
# Where the app is installed; only a test of this script sets it
APP=${APP:-/app}

# Run as root (as CI does), bsdtar restores each file's owner and mode, and fails on setgid files when it cannot set the group.
# Neither belongs in /app: files are owned by whoever builds, and setuid or setgid bits are dropped
TAR_FLAGS=(--no-same-owner --no-same-permissions)

mkdir -p root
for rpm in *.x86_64.rpm *.noarch.rpm; do
    [ -e "$rpm" ] || continue
    bsdtar "${TAR_FLAGS[@]}" -xf "$rpm" -C root
done

find root -perm /6000 -exec chmod ug-s {} +

mkdir -p $APP/lib64 $APP/lib $APP/share $APP/include $APP/lib/pkgconfig $APP/share/vala
cp -a root/usr/lib64/. $APP/lib64/
# Every library that is not already in /app/lib (the app's own modules install there)
for lib in $APP/lib64/*.so*; do
    [ -e "$APP/lib/$(basename "$lib")" ] || [ -L "$APP/lib/$(basename "$lib")" ] || ln -s "../lib64/$(basename "$lib")" $APP/lib/
done
for entry in root/usr/share/*; do
    case "$(basename "$entry")" in
        doc | man | info | licenses | locale | bash-completion | zsh | fish | applications | pixmaps | icons) ;;
        *) cp -a "$entry" $APP/share/ ;;
    esac
done
# libgda's translations are the one thing in locale/ the app uses
if [ -d root/usr/share/locale ]; then cp -a root/usr/share/locale $APP/share/; fi

# Build-time files. pkg-config files point at /app, and live where flatpak-builder looks for them (the manifest's cleanup
# removes /include, /lib/pkgconfig and /share/vala from the finished app).
cp -a root/usr/include/. $APP/include/
for pc in $APP/lib64/pkgconfig/*.pc; do
    [ -e "$pc" ] || continue
    sed -i -E 's#^(prefix|exec_prefix|libdir|includedir|datarootdir|datadir|sysconfdir|libexecdir)=/usr#\1=/app#' "$pc"
    mv "$pc" $APP/lib/pkgconfig/
done
rmdir $APP/lib64/pkgconfig 2>/dev/null || true
test -e $APP/lib/pkgconfig/libgda-5.0.pc

python3 - "$APP" <<'EOF'
import glob
import re
import sys

# The five directories libgda's binreloc falls back to, as whole NUL-delimited strings. "/usr" alone would also match
# unrelated text, so each is anchored by the NULs around it.
PATTERN = re.compile(rb"(?<=\x00)/usr(/libexec|/share|/lib64|/bin)?(?=\x00)")

paths = glob.glob(sys.argv[1] + "/lib64/libgda-5.0.so.*.*.*")
if len(paths) != 1:
    sys.exit(f"expected one libgda-5.0.so.X.Y.Z, found {paths}")
data = open(paths[0], "rb").read()
patched, count = PATTERN.subn(lambda m: b"/app" + (m.group(1) or b""), data)
if count != 5:
    sys.exit(f"{paths[0]}: expected the 5 compiled-in directories, found {count}; Fedora's libgda changed, check the script")
assert len(patched) == len(data)
open(paths[0], "wb").write(patched)
print(f"relocated {count} compiled-in directories in {paths[0]}")
EOF

# The providers are where the patched library looks for them
test -d $APP/lib64/libgda-5.0/providers
for provider in sqlite postgres mysql; do
    test -e "$APP/lib64/libgda-5.0/providers/libgda-$provider.so"
done
test -e $APP/share/libgda-5.0/information_schema.xml
test -e $APP/share/vala/vapi/libgda-5.0.vapi

# A library neither bundled here nor in the runtime would only show when someone opens a connection of that kind
for lib in $APP/lib64/libgda-5.0.so.4 $APP/lib64/libgda-5.0/providers/*.so; do
    if LD_LIBRARY_PATH=$APP/lib ldd "$lib" | grep 'not found'; then
        echo "missing libraries for $lib: add their packages to io.github.ellie_commons.sequeler.txt" >&2
        exit 1
    fi
done
