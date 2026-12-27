#!/bin/bash
# Resolve what one extension (wine, mono, vlc, gtk2, jre<N>, jdk<N> or umu) is made of into locks, and fingerprint them.
#   resolve-extension.sh <wine|mono|vlc|gtk2|jre<N>|jdk<N>> <out-dir>
# Runs in a Fedora container (fedora:$FEDORA_RELEASE) with python3 (Java also needs curl and gnupg2). Writes
#   <out-dir>/lock.json         <name>/packages.txt (java/<name>.txt for Java), x86_64 (and noarch) packages
#   <out-dir>/lock-i386.json    <name>/packages-i386.txt, i686 packages, when the extension has that half
#   <out-dir>/lock-devel.json   <name>/packages-devel.txt, what the extension's SDK half adds, when it has one
#   <out-dir>/hash              identity of the locks (which packages at which versions)
# What the Platform and Compat.i386 already hold (state/platform-versions.txt, compat-i386/packages.txt) is left out.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/.." && pwd)
. "$root/config.env"
name=${1:?usage: resolve-extension.sh <wine|mono|vlc|gtk2|jre<N>|jdk<N>> <out-dir>}
out=${2:?usage: resolve-extension.sh <wine|mono|vlc|gtk2|jre<N>|jdk<N>> <out-dir>}
# umu is not Fedora packages: upstream's latest release
if [ "$name" = umu ]; then exec python3 "$root/umu/resolve.py" "$out"; fi
case "$name" in
    jre*|jdk*) dir=java list=java/$name.txt ;;
    *) dir=$name list=$name/packages.txt ;;
esac
mkdir -p "$out"
r="$root/scripts/resolve-rpm-bundle.py"

# An extension that takes packages from another repository sets it up here (java/repo.sh: Adoptium, key pinned)
if [ -f "$root/$dir/repo.sh" ]; then . "$root/$dir/repo.sh"; fi

compat=$(mktemp)
trap 'rm -f "$compat"' EXIT
python3 "$r" resolve "$root/compat-i386/packages.txt" --arch i686 > "$compat"
python3 "$r" resolve "$root/$list" --arch x86_64 \
    --have x86_64="$root/state/platform-versions.txt" --have i686="$compat" > "$out/lock.json"
rm -f "$out/lock-i386.json"
if [ -f "$root/$name/packages-i386.txt" ]; then
    python3 "$r" resolve "$root/$name/packages-i386.txt" --arch i686 \
        --have x86_64="$root/state/platform-versions.txt" --have i686="$compat" > "$out/lock-i386.json"
fi
rm -f "$out/lock-devel.json"
if [ -f "$root/$dir/packages-devel.txt" ]; then
    python3 "$r" resolve "$root/$dir/packages-devel.txt" --arch x86_64 \
        --have x86_64="$root/state/platform-versions.txt" --have i686="$compat" > "$out/lock-devel.json"
fi
{ python3 "$r" hash "$out/lock.json"
  if [ -f "$out/lock-devel.json" ]; then python3 "$r" hash "$out/lock-devel.json"; fi
  if [ -f "$out/lock-i386.json" ]; then python3 "$r" hash "$out/lock-i386.json"; fi; } | sha256sum | cut -c1-16 > "$out/hash"
echo "$name: $(grep -c '"url"' "$out/lock.json") packages$( [ -f "$out/lock-i386.json" ] && echo " + $(grep -c '"url"' "$out/lock-i386.json") (32-bit)"), hash $(cat "$out/hash")" >&2
