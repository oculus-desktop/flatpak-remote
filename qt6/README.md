# com.oculusdesktop.Platform.Qt6 and com.oculusdesktop.Sdk.Extension.qt6

Fedora 45's **Qt 6** (`qtbase`, `qtdeclarative`, `qtmultimedia`, `qtsvg`, `qtwayland`) for apps on the Oculus Platform, which
has no Qt. The SDK extension is the same plus headers (private ones too), CMake files and tools. KDE Frameworks are not in it.

The branch of both is `<Oculus release>-<Qt minor>`, such as `27.0-6.12` (`runtime/qt-branch.env`), so a new Qt minor never changes the
Qt under an installed app that uses its private interfaces.

## The desktop theme

Both hold Watson and Stained Glass for Qt ([oculus-qt-theme](https://github.com/oculus-desktop/oculus-qt-theme), pinned in
`theme.env`). An app turns it on with `--env=QT_QPA_PLATFORMTHEME=oculus`; it then follows the system's theme, light or dark,
accent, contrast and fonts. A window that cannot be see-through (video, a native preview) sets the `oculusOpaque` property.

## Using it

```yaml
sdk-extensions:
  - com.oculusdesktop.Sdk.Extension.qt6
add-extensions:
  com.oculusdesktop.Platform.Qt6:
    directory: extensions/qt6
    version: 27.0-6.12
    add-ld-path: lib64
    autodownload: true
    autodelete: false
cleanup-commands:
  - mkdir -p /app/extensions/qt6
finish-args:
  - --env=QT_QPA_PLATFORMTHEME=oculus
  - --env=QT_PLUGIN_PATH=/app/extensions/qt6/lib64/qt6/plugins
  - --env=QML2_IMPORT_PATH=/app/extensions/qt6/lib64/qt6/qml
build-options:
  env:
    CMAKE_PREFIX_PATH: /usr/lib/sdk/qt6
    LD_LIBRARY_PATH: /usr/lib/sdk/qt6/lib64    # for moc, rcc and uic
```

## Build

```sh
scripts/resolve-extension.sh qt6 <lock-dir>       # in a fedora:45 container
qt6/build.sh <lock-dir> <out.oci>                 # same container, with cpio; also writes <out>-sdk.oci; EXT_TREE_OUT=<dir> keeps both trees
qt6/smoke-test.sh <dir> <dir>-sdk                 # host podman: a widgets program built with one and run with the other
```
