# com.oculusdesktop.Platform.Jre<N> and .Jdk<N>

Eclipse **Temurin 8, 17, 21 and 25**, each as a JRE (with AWT/Swing for game launchers) and as a JDK, from Adoptium's Fedora 45
repository: Fedora itself has only Java 25 and 27, and Minecraft needs 8, 17 or 21 depending on its version. General: any app
declares them. Temurin is GPLv2 with the Classpath Exception, so it may be redistributed.

## Using them

The extension's root is the Java home, so mount it wherever `JAVA_HOME` should be:

```yaml
add-extensions:
  com.oculusdesktop.Platform.Jre21:
    directory: jvm/temurin-21
    version: "27.0"
    autodownload: true
finish-args:
  - --env=JAVA_HOME=/app/jvm/temurin-21
cleanup-commands:
  - mkdir -p /app/jvm/temurin-21
```

A JDK holds everything its JRE does, so declare one or the other. It can't be an add-on to the JRE: Flatpak only reads
extension points from apps and runtimes, not from extensions.

## Signatures

The RPMs are signed by Adoptium's key. **`java/adoptium-key.asc` is pinned by fingerprint in `java/adoptium.env`**
(`3B04D753C9050D9A5D343F39843C48A565F8F04B`, "Adoptium GPG Key (DEB/RPM Signing Key)"): `java/repo.sh` refuses any file with another
fingerprint (or more than one key), imports only that one into rpm, and the repository has `gpgcheck=1`; `resolve-rpm-bundle.py fetch`
then checks every RPM with `rpmkeys --checksig` as for Fedora's. A tampered RPM and a wrong pin were both refused when tried.
The fingerprint was taken from Adoptium's published key file at the time of writing; **confirm it against
<https://adoptium.net/installation/linux/> before the first publish.**

## Build

```sh
scripts/resolve-extension.sh jre21 <lock-dir>    # in a fedora:45 container with curl and gnupg2
java/build.sh <lock-dir> <out.oci>               # same container, with cpio and binutils
```
