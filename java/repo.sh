# Sourced by scripts/resolve-extension.sh and java/build.sh in the Fedora container: enable Adoptium's repository for
# dnf with signature checking, and trust only the pinned key (java/adoptium.env).
_java_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$_java_dir/adoptium.env"
command -v gpg >/dev/null || dnf -y install gnupg2 >/dev/null
# The primary key's fingerprint is the first "fpr" line of the key file; it must be the pinned one, and be the only key
if [ "$(gpg --show-keys --with-colons "$_java_dir/adoptium-key.asc" | grep -c '^pub:')" != 1 ] ||
   [ "$(gpg --show-keys --with-colons "$_java_dir/adoptium-key.asc" | awk -F: '/^fpr:/{print $10; exit}')" != "$ADOPTIUM_KEY_FINGERPRINT" ]; then
    echo "java/adoptium-key.asc is not the key pinned in java/adoptium.env" >&2
    return 1 2>/dev/null || exit 1
fi
rpm --import "$_java_dir/adoptium-key.asc"
cat > /etc/yum.repos.d/adoptium.repo <<REPO
[adoptium]
name=Adoptium Temurin (Fedora $FEDORA_RELEASE)
baseurl=$(printf "$ADOPTIUM_BASEURL_FMT" "$FEDORA_RELEASE")
enabled=1
gpgcheck=1
gpgkey=file://$_java_dir/adoptium-key.asc
REPO
