# App overlays

Per-app changes to an upstream Flatpak manifest, applied by `scripts/retarget-manifest.py` after the manifest is
pointed at `com.oculusdesktop.Platform` / `.Sdk`.

- `_default.yml`: applies to every app.
- `<app-id>.yml`: applies to one app. Patch files for `modules.<name>.patches` go in `<app-id>/`.

Apps targeting io.elementary.Platform older than 6 are skipped automatically; set `allow-old-runtime: true` to try anyway. GTK3 apps (Platform 6/7) build against granite 6, which the runtime ships.
Source-level patches that aren't manifest changes live in `apps/patches/<app-id>/*.patch` (applied to the app's repo).
See the docstring in `scripts/retarget-manifest.py` for every key.
