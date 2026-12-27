#!/bin/bash
# Helpers for the build.sh of the Fedora-package extensions (wine/, mono/, vlc/, gtk2/, java/). Source it:  . scripts/extension-lib.sh
# Needs rpm, cpio, python3 and the Fedora container's dnf.

# unpack_locks <work-dir> <lock.json>...
#   Downloads every locked RPM with its signature checked (scripts/resolve-rpm-bundle.py fetch) and unpacks them:
#   x86_64 and noarch packages into <work>/root64, i686 packages into <work>/root32.
unpack_locks() {
    local work=$1 lock n=0 arch file dest
    shift
    mkdir -p "$work/root64" "$work/root32" "$work/rpms"
    for lock in "$@"; do
        n=$((n + 1))
        cp "$lock" "$work/lock$n.json"
        python3 "$ext_root/scripts/resolve-rpm-bundle.py" fetch "$work/lock$n.json" "$work/rpms"
        while read -r arch file; do
            case $arch in i686) dest=root32 ;; *) dest=root64 ;; esac
            rpm2cpio "$work/rpms/$file" | (cd "$work/$dest" && cpio -idmu --quiet)
        done < <(python3 -I -c 'import json, sys
for r in json.load(open(sys.argv[1])): print(r["arch"], r["file"])' "$work/lock$n.json")
    done
}

# absolute_links_into <tree> <from-prefix> <to-prefix>
#   Links that point at an installed path (/usr/lib/...) must point into the extension instead.
relocate_links() {
    local tree=$1 from=$2 to=$3 link target
    while IFS= read -r link; do
        target=$(readlink "$link")
        case "$target" in
            "$from"/*) ln -sfn "$to/${target#"$from"/}" "$link" ;;
        esac
    done < <(find "$tree" -type l)
}

# finish_extension <tree> <extension-id> <out.oci> [branch]     the branch is the Oculus release unless given
#   Packs the tree as the extension image (the same packer as the other extensions) and reports its size.
finish_extension() {
    # Flatpak refuses to install a setuid or setgid file (Chromium's chrome-sandbox is one; zypak stands in for it)
    find "$1" -type f -perm /6000 -exec chmod ug-s {} +
    python3 "$ext_root/nvidia-gl/make-extension.py" "$1" "$2" "${4:-$OS_VERSION}" "$3"
    # A copy of the tree for the smoke tests, when asked for
    if [ -n "${EXT_TREE_OUT:-}" ]; then rm -rf "${EXT_TREE_OUT:?}"; cp -a "$1" "$EXT_TREE_OUT"; fi
    echo "built $2 ($(du -sh "$1" | cut -f1) installed)"
}
