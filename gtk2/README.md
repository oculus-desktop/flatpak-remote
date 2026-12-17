# com.oculusdesktop.Platform.Gtk2

Fedora 45's **GTK 2** (`gtk2` 2.24: `libgtk-x11-2.0`, `libgdk-x11-2.0`, `libgailutil`, engines and print backends, and the ibus input method), for prebuilt
programs that still link it: Electron apps and proprietary game launchers that Lutris starts. Everything GTK 2 builds on
(cairo, pango, gdk-pixbuf, atk ...) comes from the Platform. General: any app declares it.

## Using it

```yaml
add-extensions:
  com.oculusdesktop.Platform.Gtk2:
    directory: extensions/gtk2
    version: "27.0"
    add-ld-path: lib64
    autodownload: true
    autodelete: false
finish-args:
  - --env=GTK_PATH=/app/extensions/gtk2/lib64/gtk-2.0
  - --env=GTK_IM_MODULE_FILE=/app/extensions/gtk2/lib64/gtk-2.0/2.10.0/immodules.cache
cleanup-commands:
  - mkdir -p /app/extensions/gtk2
```

GTK 2 looks for its engines and modules below a path baked in at build time; `GTK_PATH` overrides it. It reads input methods
from a cache that lists absolute paths, so `build.sh` writes one for `/app/extensions/gtk2` (ibus): **mount the extension there**,
or write your own cache. Fedora 45 has no Adwaita theme for GTK 2 (`gnome-themes-extra` is gone), so GTK 2 programs look like
GTK's own Raleigh.

## Build

```sh
scripts/resolve-extension.sh gtk2 <lock-dir>      # in a fedora:45 container
gtk2/build.sh <lock-dir> <out.oci>                # same container, with cpio; EXT_TREE_OUT=<dir> keeps the tree
gtk2/smoke-test.sh <tree>                         # host podman: GTK 2 alone in /app/extensions/gtk2 initialises on a private X server
```
