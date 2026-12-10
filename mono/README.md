# com.oculusdesktop.Platform.Mono

Fedora 45's Mono 6.14.1: `mono-core`, `mono-devel` (compiler `mcs`, `xbuild`, tools) and what they need (`mono-data`, `mono-web`,
`mono-winforms`, `mono-winfx`, `mono-wcf`, `mono-mvc`, `mono-extras`, `libgdiplus`), 64- and 32-bit. General: any app declares it.

## Using it

```yaml
add-extensions:
  com.oculusdesktop.Platform.Mono:
    directory: mono
    version: "27.0"
    autodownload: true
# and in the app's environment:
#   PATH=/app/mono/bin:...
#   LD_LIBRARY_PATH=/app/mono/lib64:...      (/app/mono/lib for mono32)
```

## Layout

`bin/` (64-bit tools; `mono32`, `mono-sgen32` the 32-bit runtime), `lib64/` (64-bit libmono*, libgdiplus), `lib/` (the managed
assemblies `lib/mono/4.5` and the GAC, shared by both sizes, and the 32-bit native libraries), `etc/mono/`. Mono finds `lib/` and
`etc/` relative to its executable, so the RPMs' `/usr/{bin,lib,lib64}` and `/etc/mono` need only be moved, not edited.
The multilib RPMs both ship `/usr/bin/mono`; the 64-bit one stays `mono`, the 32-bit one is `mono32`.
`*-devel` libraries, `monodoc` and Python/Perl are left out. Built and checked in the container: `mono --version`, `mcs --version`
(running from `mcs.exe` under the relocated tree). The 32-bit runtime was not run (the build container has no 32-bit loader).

Size: 139 MB installed, 58 MB image.

## Build

```sh
scripts/resolve-extension.sh mono <lock-dir>      # in a fedora:45 container
mono/build.sh <lock-dir> <out.oci>                # same container, with cpio and binutils
```
