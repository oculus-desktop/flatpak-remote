# Oculus Flatpak remote

Builds `com.oculusdesktop.Platform` and the curated apps, publishes them as OCI images on GitHub
Packages (`ghcr.io/oculus-desktop/flatpak/*`), and serves the Flatpak OCI index from GitHub Pages.
Users add it with `oculus.flatpakrepo` (generated into the Pages site; the image ships it as the default remote).

| Path | What |
| --- | --- |
| `config.env` | OS version (runtime branch, `27.0`), Fedora release (`45`), registry and Pages URLs |
| `runtime/` | Runtime recipe: Fedora's Platform package list plus Oculus packages, `build-runtime.sh` |
| `apps/apps.yml` | The curated allowlist. Only these are built. `default: true` apps are preinstalled |
| `apps/patches/<id>/` | Optional downstream patches applied before an app is built |
| `scripts/` | Upstream check, manifest retargeting, app build, publish, mirror, index generation |
| `state/versions.json` | What was last published (the daily job commits it) |
| `.github/workflows/` | `pipeline.yml` (daily + manual), `pages.yml` (index publish) |

## How it works
1. `check-upstream.py` compares each app's latest release/commit and the runtime inputs (including the Pantheon repo image digest) with `state/versions.json`.
2. A changed runtime is built in a Fedora container: the package set is the f45 Platform runtime's (`base-platform-packages.txt`) plus `oculus-platform-packages.txt` from `ghcr.io/oculus-desktop/pantheon-repo`. Fedora-owned extensions (GL drivers, locale, codecs) are mirrored so a machine with only this remote can install them.
3. Each changed app's upstream manifest is retargeted to the Oculus runtime (`retarget-manifest.py`) and built with `flatpak-builder`.
4. `gen-index.py` writes `index/static` from the images in the registry and `oculus.flatpakrepo`; Pages publishes both.

## Maintenance
- New Fedora release: change `FEDORA_RELEASE`, run `runtime/extract-base-packages.sh`, review the diff.
- New Oculus release: bump `OS_VERSION` (must match `VERSION_ID` in `/etc/os-release`).
- Add an app: add it to `apps/apps.yml`. No paid or pay-what-you-want apps.

## One-time setup (not done yet)
- Create the `oculus-desktop/flatpak-remote` GitHub repo and enable Pages (source: GitHub Actions).
- Make the `ghcr.io/oculus-desktop/flatpak/*` packages public once they exist.
- The SDK (`com.oculusdesktop.Sdk`) is not built yet; apps need it. Generate `base-sdk-packages.txt` with `extract-base-packages.sh sdk` and add an SDK build.
- OCI image signing is not set up.

## Tests
`python3 -m unittest tests/test_pipeline.py` (needs PyYAML). Covers index shape, rebuild decisions and manifest retargeting.
