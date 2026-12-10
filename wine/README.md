# com.oculusdesktop.Platform.Wine

Fedora 45's Wine for Oculus apps: `wine-core` 11.23 (x86_64, with the 32-bit side `wine-core.i686`), `wine-common`, `wine-cms`,
`wine-ldap`, `wine-pulseaudio`, `wine-winefonts`, `wine-mono` 11.3.0, Gecko (`mingw32-wine-gecko`, `mingw64-wine-gecko`; Fedora
has both), `winetricks`, `cabextract`, `unzip`. General: any app (Lutris, Bottles, Heroic ...) declares it; none owns it.

It is not the `wine` meta package, which adds `wine-desktop` (menu entries, systemd binfmt), OpenCL, TWAIN and smart card
support, and through winetricks a dialog tool (zenity/kdialog) and wget. Use `winetricks` without a GUI, or give the app its own.

## Using it

```yaml
add-extensions:
  com.oculusdesktop.Platform.Wine:
    directory: wine
    version: "27.0"
    autodownload: true
    autodelete: false
# and in the app's environment:
#   PATH=/app/wine/bin:...
#   LD_LIBRARY_PATH=/app/wine/lib64:...      native libraries Wine's drivers load (gphoto2, pcap, ...)
```

Wine's 32-bit programs run through WoW64 (the 64-bit `wine`), so the 32-bit half of the libraries they use (X11, Mesa,
PulseAudio) comes from `com.oculusdesktop.Platform.Compat.i386`, as for Steam. The apps also need `Compat.i386` mounted.
`wine32`/`wineserver32` (the old-style 32-bit-only Wine, for `WINEARCH=win32` prefixes) need `/app/wine/lib` in
`LD_LIBRARY_PATH` and Compat.i386's libraries.

## Spike: where Fedora's RPMs install, and how they are relocated

| RPM | Installs | In the extension |
|---|---|---|
| `wine-core` (x86_64) | `/usr/bin/{wine64,wineserver64}`, `/usr/lib64/wine-wow64/wine/{x86_64-unix,x86_64-windows,i386-windows}`, `/usr/share/wine/{wine.inf,nls,fonts}` | `bin/`, `lib64/wine-wow64/`, `share/wine/` |
| `wine-core` (i686) | `/usr/bin/{wine32,wineserver32}`, `/usr/lib/wine-wow64/wine/{i386-unix,i386-windows}` | `bin/`, `lib/wine-wow64/` |
| `wine-mono`, `mingw*-wine-gecko` | `/usr/share/wine/{mono,gecko}` (MSIs) | `share/wine/` |
| `wine-common`, `winetricks`, `cabextract` | `/usr/bin/{winetricks,cabextract,...}`, links to `wine` | `bin/` |
| `mingw64-*`, `mingw32-*` | `/usr/x86_64-w64-mingw32/sys-root` (190 MB) | dropped: build-time only (checked: Wine runs without it) |

- **Fedora's `/usr/bin/wine` and `wineserver` do not exist in the RPMs**: a `%post` scriptlet makes them with `alternatives`
  (`wine` → `wine64`). Scriptlets do not run here, so `build.sh` creates `bin/wine -> wine64` and `bin/wineserver -> wineserver64`.
- **Relocation needs no patching.** The launchers (`wine64`, `wineserver64`) and `ntdll.so` find the DLL directory
  (`../lib64/wine-wow64`) and data directory (`../share/wine`) *relative to their own location* (the absolute
  `/usr/lib64/wine-wow64` baked in is only the fallback). So one root with Fedora's layout works at any mount point. Checked by
  `wine/smoke-test.sh`: Wine copied to `/app/wine` with no Wine in `/usr`: `wineboot` creates a prefix and installs Gecko from
  `share/wine/gecko`, `cmd /c ver` and a 32-bit program run.
- **Size.** Fedora's Windows DLLs are unstripped (1.5 GB, and the 32-bit set is shipped by both the x86_64 and i686 packages). `build.sh` runs
  `strip --strip-debug` over them (the host `strip` handles PE; the DLLs still load) and links the i686 copy to the x86_64 one.
- **Result**: 54 x86_64/noarch + 15 i686 packages (the i686 ones are Wine's own plus libraries Compat.i386 lacks); 1.1 GB installed,
  **417 MB image**. About 466 MB of the tree is `share/wine` (wine-mono 316 MB, Gecko 104 MB); the Windows DLLs are 274 MB per bitness.
  If that is too big, wine-mono and Gecko could become Flatpak extra data (download on the user's machine) as Extra Codecs does.
- **Not verified here**: against the real Platform rather than a Fedora container with Wine's dependencies installed (needs the Platform
  image, and is a job for the VM test rig); Vulkan/OpenGL games.

`wine-dxvk` and `wine-vkd3d` are not included: Lutris installs its own DXVK/VKD3D per runner.

## Build

```sh
scripts/resolve-extension.sh wine <lock-dir>      # in a fedora:45 container; also fingerprints the locks
wine/build.sh <lock-dir> <out.oci>                # same container, with binutils and cpio; EXT_TREE_OUT=<dir> keeps the tree
wine/smoke-test.sh <tree>                         # host podman; uses a private Xvfb, never the host display
```
`.github/workflows/extensions.yml` does this and publishes when the package set or the scripts changed.
