# Oculus Flatpak remote

Builds `com.oculusdesktop.Platform` and the curated apps, publishes them as OCI images on GitHub
Packages (`ghcr.io/oculus-desktop/flatpak/*`), and serves the Flatpak OCI index from GitHub Pages.
Users add it with `oculus.flatpakrepo` (generated into the Pages site; the image ships it as the default remote).

| Path | What |
| --- | --- |
| `config.env` | OS version (runtime branch, `27.0`), Fedora release (`45`), registry and Pages URLs |
| `runtime/` | Runtime recipes (Platform and Sdk): `build-runtime.sh <platform|sdk> <out>` layers the Oculus packages over Fedora's runtime image |
| `apps/apps.yml` | The curated allowlist. Only these are built. `default: true` apps are preinstalled |
| `apps/patches/<id>/` | Optional downstream patches applied before an app is built |
| `scripts/` | Upstream check, manifest retargeting, app build, publish, mirror, index generation |
| `nvidia-gl/` | Builds `org.fedoraproject.Platform.GL.nvidia-<driver>`: the NVIDIA GL/EGL/Vulkan libraries Flatpak apps need, matching the host driver exactly |
| `state/versions.json` | What was last published (the daily job commits it) |
| `.github/workflows/` | `pipeline.yml` (daily + manual), `pages.yml` (index publish) |

## How it works
1. `check-upstream.py` compares each app's latest release/commit and the runtime inputs with `state/versions.json`. The runtime inputs include the digests of Fedora's `f45/flatpak-runtime` and `f45/flatpak-sdk` images and of the Pantheon repo image, so a new Fedora base image rebuilds the runtimes (and then every app) on the next daily run.
2. The Oculus runtimes are not copies of Fedora's. Each image is Fedora's runtime layer, referenced by digest and untouched, plus one small Oculus layer. `make-delta.sh` installs `oculus-<kind>-packages.txt` from the Pantheon repo over Fedora's tree (its rpmdb tells dnf what's already there) and keeps only the new or changed files; `build-layered.py` writes the two-layer OCI image. The runtime `metadata` is Fedora's with only the `name`/`runtime`/`sdk` lines rewritten, so Fedora's extension points follow Fedora. Fedora-owned extensions (GL drivers, locale, codecs) are mirrored so a machine with only this remote can install them.
3. Each changed app's upstream manifest is retargeted to the Oculus runtime (`retarget-manifest.py`) and built with `flatpak-builder`.
4. `gen-index.py` writes `index/static` from the images in the registry and `oculus.flatpakrepo`; Pages publishes both.

## NVIDIA graphics for Flatpak apps
The image ships NVIDIA's driver (os-image, ADR 0006). Flatpak apps run in a sandbox and need NVIDIA's userspace libraries at
*exactly* the host driver's version. Fedora's runtime has the extension point (`[Extension org.fedoraproject.Platform.GL]`,
`subdirectories=true`, `download-if=active-gl-driver`) but Fedora publishes no NVIDIA extension, so `nvidia-gl.yml` builds one
per driver version (`org.fedoraproject.Platform.GL.nvidia-620-70-10`, branch `f<FEDORA_RELEASE>`) from NVIDIA's official RPMs
and publishes it as `nvidia-gl-<version>`. It reads the driver version from the `org.oculus.nvidia.version` label of
`os-image:latest` every 3 hours and keeps the newest 3 versions (systems that haven't updated yet still run an older driver).
Flatpak then downloads the matching extension on NVIDIA machines when apps are installed or updated.

## Maintenance
- New Fedora release: change `FEDORA_RELEASE`. Fedora point updates need nothing; the daily run picks up the new base image.
- New Oculus release: bump `OS_VERSION` (must match `VERSION_ID` in `/etc/os-release`).
- Add an app: add it to `apps/apps.yml`. No paid or pay-what-you-want apps.

## One-time setup (not done yet)
- Create the `oculus-desktop/flatpak-remote` GitHub repo and enable Pages (source: GitHub Actions).
- Make the `ghcr.io/oculus-desktop/flatpak/*` packages public once they exist.
- OCI image signing is not set up.

## Tests
`python3 -m unittest tests/test_pipeline.py` (needs PyYAML). Covers index shape, rebuild decisions and manifest retargeting.
