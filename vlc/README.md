# com.oculusdesktop.Platform.Vlc

Fedora 45's **libvlc** (`vlc-libs` 3.0: `libvlc` and `libvlccore`; `vlc-plugins-base`, `vlc-plugin-ffmpeg` and `vlc-plugin-pulseaudio`: the plugins), for apps that play media through the library:
Lutris's runners and installers, and launchers that embed it. Not the VLC player. General: any app declares it.

## Using it

```yaml
add-extensions:
  com.oculusdesktop.Platform.Vlc:
    directory: extensions/vlc
    version: "27.0"
    add-ld-path: lib64
    autodownload: true
    autodelete: false
cleanup-commands:
  - mkdir -p /app/extensions/vlc
```

libvlc looks for its plugins (`lib64/vlc/plugins`) relative to the directory `libvlccore` was loaded from, so any mount point works,
nothing is patched and no variable is set (checked: 427 modules load from a copy in an arbitrary directory). The plugin cache (`plugins.dat`) is regenerated against the extension's tree by `build.sh`, as the extension is read-only at run time.

## Build

```sh
scripts/resolve-extension.sh vlc <lock-dir>       # in a fedora:45 container
vlc/build.sh <lock-dir> <out.oci>                 # same container, with cpio; EXT_TREE_OUT=<dir> keeps the tree
vlc/smoke-test.sh <tree>                          # host podman: libvlc alone in /app/extensions/vlc starts and finds its plugins
```
