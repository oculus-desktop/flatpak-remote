# App overlays

Per-app changes to an upstream Flatpak manifest, applied by `scripts/retarget-manifest.py` after the manifest is
pointed at `com.oculusdesktop.Platform` / `.Sdk`.

- `_default.yml`: applies to every app.
- `<app-id>.yml`: applies to one app. Patch files for `modules.<name>.patches` go in `<app-id>/`.

Nothing is skipped automatically: **every `skip:` needs the maintainer's approval** before it is added. GTK3 apps (Platform 6/7) build against granite 6, which the runtime ships.
Source-level patches that aren't manifest changes live in `apps/patches/<app-id>/*.patch` (applied to the app's repo).
See the docstring in `scripts/retarget-manifest.py` for every key.

## source-ref

`source-ref: <branch>` builds the app from that branch's head instead of the commit its review pinned (for when the pinned
commit no longer exists upstream). Like every deviation from the reviewed source, it needs the maintainer's approval.

## remove-items

`remove-items: {finish-args: [...], cleanup-commands: [...]}` drops exact entries from top-level lists of the upstream manifest. `set`
can only add to a list, so this is how an overlay narrows permissions (Lutris drops `--filesystem=home`). With `strict: true` an
entry upstream no longer has fails the build.

## metainfo

`metainfo: {description: [{match: "text", with: "<p>..</p>"}]}` rewrites blocks of the upstream AppStream description
(`scripts/edit-metainfo.py`, run by `prepare-app.sh` after the patches). Each rule replaces the one `<p>`/`<ul>` block that contains
`match` (an empty `with` deletes it). A rule that matches nothing, or more than one block, fails the build. Used for Claude and
Antigravity IDE, whose upstream text describes FlatPark's sandbox, not the Oculus build.

## `_shared/`: files several overlays use

`_shared/multiarch-audit.c` is the loader audit library Steam and Lutris load (ADR 0014); an overlay builds it with a `file` source of that name.

`_shared/oculus-host-exec` runs an app's shell, terminal, git, or any program on the host through `flatpak-spawn --host`
(ADR 0009/0010). An overlay installs it as a module and links the names it needs; a relative `file` source that is not in
the app's own directory is looked up here, and a change to a shared file a overlay names rebuilds that app. Names:

| Link in `/app/bin` | Use |
|---|---|
| `oculus-host-bash`, `oculus-host-zsh` | the app's shell (Claude's Code tab) |
| `oculus-host-shell` | the user's login shell in the app's own terminal (Oculus Code) |
| `git` | the app's own git calls (the Platform has no git) |
| `oculus-host` | `oculus-host <program> [args]`: any program, in the current directory |

```yaml
add-modules:
  - name: oculus-host-exec
    buildsystem: simple
    build-commands:
      - install -Dm755 oculus-host-exec /app/libexec/oculus-host-exec
      - ln -s ../libexec/oculus-host-exec /app/bin/oculus-host
    sources:
      - type: file
        path: oculus-host-exec
set:
  finish-args:
    - --talk-name=org.freedesktop.Flatpak
```

Users switch it off with `OCULUS_HOST_EXEC=0` (or by removing the portal permission); the app then runs in its sandbox.
Oculus Code runs git and tools in-process (`HostExec.vala`), and uses `oculus-host-shell` for its terminal.
