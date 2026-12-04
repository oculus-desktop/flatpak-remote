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
