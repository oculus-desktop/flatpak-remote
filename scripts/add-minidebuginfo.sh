#!/bin/bash
# What a built app's binaries need to be debugged.
#   add-minidebuginfo.sh <app checkout> <Debug ref checkout> <out.tar>
# Gives every binary that has a split .debug file a .gnu_debugdata section: its function names, compressed, as Fedora's
# RPMs carry them, so that systemd-coredump can name the frames of a crash without fetching anything. Then puts the
# binaries, their .debug files and the sources into <out.tar>, from which the publish job makes the debuginfod
# artifacts (publish-debug.py). The build-ids do not change. Exit 3 = the app has no binaries of its own.
set -euo pipefail
app=$(cd "$1" && pwd) debug=$(cd "$2" && pwd) out=$(realpath -m "$3")
for tool in nm objcopy xz; do
    command -v "$tool" >/dev/null || { echo "add-minidebuginfo: $tool is missing" >&2; exit 1; }
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/stage/binaries" "$tmp/stage/debug" "$tmp/stage/sources"

# The recipe of rpm's find-debuginfo: the functions that the dynamic symbol table does not already name
minisymbols() {
    local binary=$1 symbols=$2
    # A static program has no dynamic symbols: nm then fails, and every function is kept
    { nm -D "$binary" --format=posix --defined-only 2>/dev/null || true; } | awk '{ print $1 }' | LC_ALL=C sort -u > "$tmp/dynamic"
    { nm "$symbols" --format=posix --defined-only 2>/dev/null || true; } \
        | awk '$2 == "T" || $2 == "t" || $2 == "D" { print $1 }' | LC_ALL=C sort -u > "$tmp/all"
    LC_ALL=C comm -13 "$tmp/dynamic" "$tmp/all" > "$tmp/keep"
    [ -s "$tmp/keep" ] || return 1
    # Called in a condition, where errexit is off: a failing tool must still stop the build
    rm -f "$tmp/mini" "$tmp/mini.xz"
    # (objcopy remarks on the sections a .debug file only has the headers of)
    objcopy -S --remove-section .gdb_index --remove-section .comment --keep-symbols="$tmp/keep" "$symbols" "$tmp/mini" \
        2> "$tmp/errors" && xz -q "$tmp/mini" || { cat "$tmp/errors" >&2; exit 1; }
}

count=0
while IFS= read -r -d '' symbols; do
    relative=${symbols#"$debug"/files/}
    relative=${relative%.debug}
    binary="$app/files/$relative"
    [ -f "$binary" ] && [ ! -L "$binary" ] || continue
    if minisymbols "$binary" "$symbols"; then
        # To a new file: the checkout may share this one with the repository
        objcopy --remove-section .gnu_debugdata "$binary" "$tmp/binary"
        chmod u+w "$tmp/binary"
        objcopy --add-section .gnu_debugdata="$tmp/mini.xz" "$tmp/binary"
        chmod --reference="$binary" "$tmp/binary"
        mv -f "$tmp/binary" "$binary"
    fi
    install -D "$binary" "$tmp/stage/binaries/$relative"
    install -D "$symbols" "$tmp/stage/debug/$relative.debug"
    count=$((count + 1))
done < <(find "$debug/files" -path "$debug/files/source" -prune -o -type f -name '*.debug' -print0)

[ "$count" -gt 0 ] || exit 3
[ ! -d "$debug/files/source" ] || cp -a "$debug/files/source/." "$tmp/stage/sources/"
tar -C "$tmp/stage" -cf "$out" binaries debug sources
echo "symbols of $count binaries in $out"
