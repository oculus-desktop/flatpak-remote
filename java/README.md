# com.oculusdesktop.Platform.Java

Eclipse Temurin **8, 17, 21 and 25** JREs (`temurin-N-jre`, with AWT/Swing for game launchers), from Adoptium's Fedora 45
repository (`https://packages.adoptium.net/artifactory/rpm/fedora/45/x86_64`): Fedora 45 itself has only Java 25 and 27, and
Minecraft needs 8, 17 or 21 depending on its version. General: any app declares it. Temurin is GPLv2 with the Classpath Exception,
so it may be redistributed.

## Using it

```yaml
add-extensions:
  com.oculusdesktop.Platform.Java:
    directory: java
    version: "27.0"
    autodownload: true
# and in the app's environment:
#   JAVA_HOME=/app/java/lib/jvm/temurin-21     the default; 8, 17 or 25 for a game that wants another
#   PATH=/app/java/bin:...
```
`bin/` links to the default JRE (21); `lib/jvm/default` is a link to it; `lib/jvm/temurin-<N>/bin/java` runs any other.

## Signatures

The RPMs are signed by Adoptium's key. **`java/adoptium-key.asc` is pinned by fingerprint in `java/adoptium.env`**
(`3B04D753C9050D9A5D343F39843C48A565F8F04B`, "Adoptium GPG Key (DEB/RPM Signing Key)"): `java/repo.sh` refuses any file with another
fingerprint (or more than one key), imports only that one into rpm, and the repository has `gpgcheck=1`; `resolve-rpm-bundle.py fetch`
then checks every RPM with `rpmkeys --checksig` as for Fedora's. A tampered RPM and a wrong pin were both refused when tried.
The fingerprint was taken from Adoptium's published key file at the time of writing; **confirm it against
<https://adoptium.net/installation/linux/> before the first publish.**

## Spike: where the RPMs install

`/usr/lib/jvm/java-<N>-temurin-jre/{bin,lib,conf,legal,release}` (Java 8: `jre`-style, same place), and a `%posttrans` link
`/usr/lib/jvm/temurin-<N>-jre`; `update-alternatives` entries in `%post` (not run here). `build.sh` moves each directory to
`lib/jvm/temurin-<N>`; the JVM finds its own libraries relative to `bin/java`, so nothing else changes. `lib/security/cacerts`
is a link to the system's `/etc/pki/java/cacerts`: it works only if the Platform has that file (`ca-certificates` is in the Platform;
**check in the VM that `/etc/pki/java/cacerts` resolves in a sandbox**, else point `-Djavax.net.ssl.trustStore` at it).
The RPMs' other requirements (alsa-lib, fontconfig, libX11, libXext, libXi, libXrender, libXtst, zlib, dejavu-sans-fonts) are in the Platform.

## Size

| JRE | installed | download (gzip layer part) |
|---|---|---|
| Temurin 8 | 106 MB | ~42 MB |
| Temurin 17 | 136 MB | ~47 MB |
| Temurin 21 | 159 MB | ~53 MB |
| Temurin 25 | 192 MB | ~62 MB |
| **extension** | **591 MB** | **~205 MB** |

Dropping 8 saves 42 MB and 25 saves 62 MB, but Minecraft up to 1.16 needs 8 and the newest releases need 25, so nothing is dropped
on size alone; the extension is downloaded only for apps that declare it. If it must shrink, 25 is the one with no user in
Lutris yet.

## Build

```sh
scripts/resolve-extension.sh java <lock-dir>     # in a fedora:45 container with curl and gnupg2
java/build.sh <lock-dir> <out.oci>               # same container, with cpio and binutils; every JRE must print its version
```
