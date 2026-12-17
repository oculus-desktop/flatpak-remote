# com.oculusdesktop.Platform.Mono

Fedora 45's **Mono** (`mono-core` 6.14, with the class libraries Fedora splits into `mono-data`, `mono-web`, `mono-winforms`,
`mono-wcf`, `mono-mvc` and `libgdiplus`), for apps that start .NET Framework programs natively (Lutris's FreeSO, tools that
ship a `.exe` for Mono). General: any app declares it. It is the real Mono runtime, not Wine Mono (that is Wine's .NET
replacement inside a prefix, in `com.oculusdesktop.Platform.Wine`).

## Using it

```yaml
add-extensions:
  com.oculusdesktop.Platform.Mono:
    directory: extensions/mono
    version: "27.0"
    add-ld-path: lib64
    autodownload: true
    autodelete: false
finish-args:
  - --env=PATH=/app/bin:/usr/bin:/app/extensions/mono/bin
cleanup-commands:
  - mkdir -p /app/extensions/mono
```

Mono finds its assemblies (`lib/mono`) and configuration (`etc/mono`) relative to `libmono-2.0`, so one root works at any mount
point. Fedora's wrapper scripts (`mcs`, `csharp`, ...) are rewritten to find `mono` beside themselves.

## Build

```sh
scripts/resolve-extension.sh mono <lock-dir>      # in a fedora:45 container
mono/build.sh <lock-dir> <out.oci>                # same container, with cpio; EXT_TREE_OUT=<dir> keeps the tree
mono/smoke-test.sh <tree>                         # host podman: Mono alone in /app/extensions/mono runs a compiled program
```
