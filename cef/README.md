# com.oculusdesktop.Platform.Cef and com.oculusdesktop.Sdk.Extension.cef

Fedora 45's **Chromium Embedded Framework** (`cef`, `cef-devel`), with Fedora's free codecs only, for apps that embed a
browser (OBS first). The branch of both is `<Oculus release>-<CEF major>`, such as `27.0-146` (`runtime/cef-branch.env`).

## Using it

```yaml
sdk-extensions:
  - com.oculusdesktop.Sdk.Extension.cef
add-extensions:
  com.oculusdesktop.Platform.Cef:
    directory: extensions/cef
    version: 27.0-146
    add-ld-path: lib64
    autodownload: true
    autodelete: false
cleanup-commands:
  - mkdir -p /app/extensions/cef
build-options:
  env:
    LD_LIBRARY_PATH: /usr/lib/sdk/cef/lib64/cef
config-opts:
  - -DCMAKE_MODULE_PATH=/usr/lib/sdk/cef/share/cmake/Modules
```

**Sandbox.** Start the program through zypak, with `--share=network`:

```sh
ZYPAK_CEF_LIBRARY_PATH=/app/extensions/cef/lib64/libcef.so ZYPAK_ZYGOTE_STRATEGY_SPAWN=0 zypak-wrapper <program>
```

Both variables are needed. Fedora's CEF calls `stat64`, which zypak fakes only with `zypak-hook-stat64.patch`
(`packages/specs/oculus-zypak`), and zypak's default spawn strategy stalls after starting CEF's zygote.

## Build

```sh
scripts/resolve-extension.sh cef <lock-dir>       # in a fedora:45 container
cef/build.sh <lock-dir> <out.oci>                 # same container, with cpio; also writes <out>-sdk.oci; EXT_TREE_OUT=<dir> keeps both trees
cef/smoke-test.sh <dir> <dir>-sdk                 # host podman
```
