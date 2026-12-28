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
| `qt6/` | Fedora's Qt 6 as `com.oculusdesktop.Platform.Qt6` and `com.oculusdesktop.Sdk.Extension.qt6`, at the branch `<release>-<Qt minor>` (`qt6/README.md`) |
| `cef/` | Fedora's Chromium Embedded Framework as `com.oculusdesktop.Platform.Cef` and `com.oculusdesktop.Sdk.Extension.cef` (`cef/README.md`) |
| `extra-codecs/` | Builds the opt-in **Extra Codecs** stub app (listed in Oculus Software) and its extra-data extension that downloads the patent-encumbered RPM Fusion codecs on the user's machine |
| `android-images/` | Builds the Android image extensions of `com.oculusdesktop.Android`: extra data, fetched by the user's machine from Waydroid's servers (`android-images.yml`) |
| `compat-i386/` | Builds `com.oculusdesktop.Platform.Compat.i386`, the 32-bit userspace, from Fedora's i686 packages |
| `proton-ge/` | Builds `com.oculusdesktop.Gaming.Proton-GE`, the GE-Proton shared by Steam, Lutris and openbnet (extra data) |
| `umu/` | Builds `com.oculusdesktop.Gaming.Umu`, the umu-run shared by Lutris and openbnet |
| `state/versions.json` | What was last published (the daily job commits it) |
| `state/published/` | When the sources of each app's published image were resolved: runs overlap, and a run never replaces an image of a later one |
| `.github/workflows/` | `pipeline.yml` (daily + manual), `pages.yml` (index publish), `nvidia-gl.yml`, `extra-codecs.yml`, `proton-ge.yml` |

## How it works
1. `check-upstream.py` compares each app's latest release/commit and the runtime inputs with `state/versions.json`. The runtime inputs include the digests of Fedora's `f45/flatpak-runtime` and `f45/flatpak-sdk` images and of the Pantheon repo image, and the latest versions of the Fedora packages they take from the repositories (`runtime/fedora-versions.sh`: the extra packages and every update to the base images' own), so a new Fedora base image or package update rebuilds the runtimes on the next daily run. An app is rebuilt with them only if something it uses changed: a platform library it links to, or (for Meson builds) the `.pc` file of an SDK dependency. `list-libs.py` hashes both, `app-deps.py` notes which each built app uses, and both records are kept in `state/`. An app not yet built since that record was added is rebuilt on any runtime change.
2. The Oculus runtimes are not copies of Fedora's. Each image is Fedora's runtime layer, referenced by digest and untouched, then a "Fedora Updates" layer and an Oculus layer. `make-delta.sh` updates every package in Fedora's tree to the latest in Fedora's repositories (the published images lag them; this is the updates layer), then installs `oculus-<kind>-packages.txt` from the Pantheon repo over it (its rpmdb tells dnf what's already there) and keeps only the new or changed files; `build-layered.py` writes the three-layer OCI image. Flatpak downloads every layer of a changed image unless the registry has deltas for it: after publishing a runtime, `runtime-deltas.yml` runs `scripts/publish-deltas.py`, which makes tar-diffs from the last four published images to each new layer (with [containers/tar-diff](https://github.com/containers/tar-diff), pinned there), checks that applying each gives the layer back, and pushes them under the repository's `_deltaindex` tag. A machine further behind downloads in full. Run that workflow by hand, with the digests of earlier images, to add them. A delta that fails to apply fails the update with no fallback: removing the `_deltaindex` version of the package turns deltas off. The runtime `metadata` is Fedora's with only the `name`/`runtime`/`sdk` lines rewritten, so Fedora's extension points follow Fedora. Fedora-owned extensions (GL drivers, locale, codecs) are mirrored so a machine with only this remote can install them.
3. Each changed app's upstream manifest is retargeted to the Oculus runtime (`retarget-manifest.py`) and built with `flatpak-builder`.
4. `gen-index.py` writes `index/static` from the images in the registry and `oculus.flatpakrepo`; Pages publishes both.

## NVIDIA graphics for Flatpak apps
The image ships NVIDIA's driver (os-image, ADR 0006). Flatpak apps run in a sandbox and need NVIDIA's userspace libraries at
*exactly* the host driver's version. Fedora's runtime has the extension point (`[Extension org.fedoraproject.Platform.GL]`,
`subdirectories=true`, `download-if=active-gl-driver`) but Fedora publishes no NVIDIA extension, so `nvidia-gl.yml` builds one
per driver version (`org.fedoraproject.Platform.GL.nvidia-620-70-10`, branch `f<FEDORA_RELEASE>`) from the negativo17 RPMs (the ones Universal Blue's akmods image carries, as in os-image)
and publishes it as `nvidia-gl-<version>`. It reads the driver version from the `org.oculus.nvidia.version` label of
`os-image:latest` every 3 hours and keeps the newest 3 versions (systems that haven't updated yet still run an older driver).
Flatpak then downloads the matching extension on NVIDIA machines when apps are installed or updated.

## Extra Codecs (opt-in)
Codecs that are patent-encumbered where the user lives (H.264/H.265 encode and decode, VVC, ...) are not part of the Platform and
are never stored on Oculus servers. For the same reason no build uses Fedora's `fedora-cisco-openh264` repository: the
runtimes keep Fedora's `noopenh264` stub, and Cisco's library reaches users' machines through the `openh264` extension.
`extra-codecs.yml` publishes two images daily (only when something changed):
the stub app `com.oculusdesktop.ExtraCodecs` (what Oculus Software lists: name, description, icon, `oculusdesktop.com`) and
the extension `org.fedoraproject.Platform.Codecs.ExtraCodecs` (`extra-codecs-ext`). The extension is Flatpak *extra data*, like
Fedora's OpenH264: it records RPM Fusion's download URLs and sha256 sums, and the user's machine downloads, verifies and unpacks
the RPMs (`apply_extra`) into the runtime's `org.fedoraproject.Platform.Codecs` extension point. Installing the app installs the
extension (it declares it); removing the app removes it. `extra-codecs/build.sh` resolves the RPM Fusion closure
(`resolve.py`, failing if a dependency is neither RPM Fusion nor already in the runtime), checks RPM Fusion's signatures and
writes `state/extra-codecs.json`. It is deliberately absent from `apps.yml` defaults, `preinstall.list` and `extensions.list`.

## Claude (runs commands on the host)
`com.anthropic.ClaudeDesktop` is FlatPark's package of Anthropic's Claude app, built on the Oculus Platform instead of the Freedesktop
SDK and Electron BaseApp. It is proprietary and **extra data**: the app is downloaded from Anthropic on the user's machine (URL and sha256
come from FlatPark's manifest); the remote stores only the wrapper and metadata. It is not preinstalled (`default: false`).

Unmodified, the Code tab runs every command inside the sandbox, with no access to the host's terminal tools. The Oculus build runs the
**shell, terminal and `git` on the host** by default (`apps/overlays/com.anthropic.ClaudeDesktop*`):
- The launcher evals `oculus-host-exec setup`, which exports `SHELL` and `CLAUDE_CODE_SHELL` as `/app/bin/oculus-host-bash` (or `-zsh` when the
  user's login shell is zsh). Claude Code only accepts a shell path containing `bash` or `zsh`, hence the names. Each command then
  runs through `flatpak-spawn --host` in the same directory, with the app's environment minus sandbox-only variables (`PATH`, `XDG_*`, `LD_*`, ...),
  so the host's login profile, PATH (mise, nvm, cargo) and credentials apply. `/app/bin/git` is the same helper: the Platform has no git.
- `TMPDIR` is `$XDG_RUNTIME_DIR/app/<id>` (same path on both sides) and the app has `--filesystem=home`, so Claude Code's shell snapshot
  and working-directory files are visible to the host commands.
- **This is a sandbox escape by design**: the app has `--talk-name=org.freedesktop.Flatpak` and can run any command as the user. Turn it off with
  `flatpak override --user --no-talk-name=org.freedesktop.Flatpak com.anthropic.ClaudeDesktop` (the app then uses its own sandboxed shell; there is no git
  in the sandbox), or set `OCULUS_CLAUDE_SANDBOXED=1` to keep the permission but stay in the sandbox.
- Cowork (Claude's tasks in a QEMU VM) is on out of the box: `--device=all`, `--filesystem=host-os:ro` and the portal permission are the three
  overrides upstream asks users to add. It needs `qemu-system-x86-core`, `edk2-ovmf`, `virtiofsd` and `bubblewrap` on the host and the `vhost_vsock`
  module (the Oculus image has them; elsewhere install them). Turn it off with `flatpak override --user --nodevice=all --nofilesystem=host-os com.anthropic.ClaudeDesktop`.

How it is built: `apps.yml` tracks FlatPark's registry directory only (`path:`, so unrelated FlatPark commits don't rebuild it);
`apps/patches/com.anthropic.ClaudeDesktop/0001-*.patch` adds one line to upstream's launcher (a patch that stops applying fails the build, not the app);
the overlay adds the gvfs-trash stand-in and the host-exec helper, and extends `finish-args`.
`tests/test_claude_host_exec.py` checks the helper against a fake `flatpak-spawn`.

## Antigravity IDE (runs commands on the host)
`com.google.AntigravityIDE` is FlatPark's package of Google's Antigravity IDE (extra data, not preinstalled), retargeted like Claude.
The overlay adds the gvfs-trash stand-in and `oculus-host-exec`; a one-line launcher patch evals `oculus-host-exec setup antigravity`,
so the integrated terminal runs the host's shell (`SHELL=/app/bin/oculus-host-bash`) and `git` is the host's. **Sandbox escape by design**
(`--talk-name=org.freedesktop.Flatpak`, ADR 0012). Turn it off with `flatpak override --user --no-talk-name=org.freedesktop.Flatpak com.google.AntigravityIDE`
or `OCULUS_HOST_EXEC=0`. There is no Cowork.

## Steam
`com.valvesoftware.Steam` is Flathub's package built on the Oculus Platform (docs ADR 0014). It is rebuilt when Flathub's `master` moves or
a Fedora package built into it changes. Not preinstalled. Valve's launcher and steamcmd are **extra data**, downloaded from Valve.

- `apps/overlays/com.valvesoftware.Steam.yml`: how upstream's manifest is changed. It is `strict`, so naming a module or extension that
  upstream dropped fails the build.
- `apps/contracts/com.valvesoftware.Steam.yml`: what we assume about upstream (module names, extensions, environment, replaced commands).
  On drift the build fails and an issue is opened; review the difference, adapt the overlay, then record it again with
  `scripts/check-contract.py ... --write`. The last good build stays published meanwhile.
- `apps/rpm-bundles/com.valvesoftware.Steam.*`: Fedora packages built in (MangoHud, vkBasalt, gamescope, GameMode client, ...).
- `apps/checks/com.valvesoftware.Steam.sh`: every 32-bit binary must find its libraries.
- 32-bit support is the `Compat.i386` extension, mounted at `/app/lib/i386-linux-gnu`; the runtime has links to it (`runtime/i386-links.txt`).

## Discord
`com.discordapp.Discord` is Flathub's package built on the Oculus Platform, with Flathub's permissions (docs ADR 0019). Not
preinstalled. It is the Electron client; Discord's Rust client (Phoenix) has no Linux release yet.

Discord's terms do not allow redistributing the client, so every Discord file is **extra data**, downloaded from Discord by
the user's machine (Flathub unpacks it into its image).

- `apps/overlays/com.discordapp.Discord.yml`: `extra-data` with `all: true` moves each download to the user's machine;
  Flathub's version bumps arrive on their own.
- `apps/overlays/com.discordapp.Discord/apply_extra.sh` does what Flathub's build-commands and post-install do, on the
  user's machine. `set-desktop-name.py` replaces the BaseApp's `patch-electron-desktop-filename`.
- `apps/contracts/com.discordapp.Discord.yml` records Flathub's commands and permissions. A change fails the build until
  someone has copied it into `apply_extra.sh` or reviewed it.

## Spotify, Slack, Google Chrome, MongoDB Compass and Zoom
`com.spotify.Client`, `com.slack.Slack`, `com.google.Chrome`, `com.mongodb.Compass` and `us.zoom.Zoom` are Flathub's packages built on the Oculus Platform, with
Flathub's permissions (docs ADR 0024). Not preinstalled. Each is rebuilt when Flathub's `master` moves. The programs are
**extra data** upstream already (the Snap Store, Google), except Compass: Flathub unpacks MongoDB's release tarball (SSPL-1.0) into the
image, so that one is bundled. It is x86_64 only and has no overlay; `apps/checks/com.mongodb.Compass.sh` checks its zypak launcher.
- Tray icons: `libayatana-appindicator-gtk3` is in the Platform and SDK (`runtime/*-fedora-packages.txt`). Spotify's overlay removes
  its own build of it, and Lutris no longer bundles Fedora's copy.

- Slack: `patch-electron-desktop-filename` stands in for the Electron BaseApp's tool, so upstream's `apply_extra` runs
  unchanged (`apps/checks/com.slack.Slack.sh`).
- Zoom: x86_64 only. Zoom's Linux app is downloaded from Zoom (extra data). Its web view wrapper calls the Platform's zypak;
  `apps/checks/us.zoom.Zoom.sh` checks that `apply_extra` still installs it. The overlay only rewrites the description.
- Chrome: the overlay builds `cobalt` and `flextop` at the Chromium BaseApp's pins, and `bypasses-parental-controls: true`
  has `scripts/mark-oci.py` mark the built image for the warning (AppStream compose would drop it from the metainfo). The website filter's policy is bound by `flatpak run`
  (`packages/specs/oculus-flatpak`, `oculus-flatpak-browser-policy.patch`).

## TigerVNC
`org.tigervnc.vncviewer` is Flathub's package built on the Oculus Platform, with Flathub's permissions (docs ADR 0024). Not
preinstalled. TigerVNC itself is built from source (GPL-2.0). The FLTK and PAM that Flathub's manifest also builds are
Fedora's packages instead (`apps/rpm-bundles/org.tigervnc.vncviewer.*`), so a Fedora update to them rebuilds the app.
FLTK must stay in the 1.3 series TigerVNC supports (`fltk1.3`); the build fails if it does not.

## VLC and OBS
Both are built from source on the Qt 6 extension (`qt6/`), which carries the Oculus theme, with the other libraries from
Fedora's packages (`apps/rpm-bundles/`, the two unpackers kept alike). Neither is preinstalled. Nothing patent-encumbered
is built or bundled: FFmpeg is the Platform's, so Extra Codecs adds H.264 and H.265 for those who install it.

- `org.videolan.VLC` is Flathub's package with Qt 6 in place of its KDE 5.15 runtime and every library module removed:
  no x264, x265 or libdvdcss. The overlay removes each module by name, and its contract fails the build on a new one.
- `com.obsproject.Studio` follows OBS's releases and its own manifest (`build-aux/`), without the prebuilt dependency
  and CEF archives. It has no x264: without a hardware H.264 encoder it uses OpenH264, from the Platform's extension
  (Fedora's fallback patch). The browser source is on the CEF extension
  (`cef/`) and keeps Chromium's sandbox, which upstream turns off: OBS starts through zypak. `obs-vkcapture` is built in
  for game capture, and OBS's "System" theme is the default so the desktop's theme applies, and is re-applied when the
  desktop's colours or font change.

## Quadra
`org.quadrahq.Quadra` is Flathub's package built on the Oculus Platform, with Flathub's permissions. It runs the macOS Roblox
Player and Studio through Rosemary, which it downloads itself, as it does Roblox. Not preinstalled.
`apps/overlays/org.quadrahq.Quadra/oculus-quadra` puts it on the GPU that oculus-settings-daemon chose when a link or a
file starts it.

## zypak
Chromium and Electron apps use the Platform's zypak (`packages/specs/oculus-zypak`, which follows upstream's releases by
itself). Don't add a zypak module to an app; remove an upstream one in its overlay.

## Lutris
`net.lutris.Lutris` is Flathub's package built on the Oculus Platform, with a **tighter sandbox** than Flathub's (docs ADR 0015). Not
preinstalled. Built like Steam: strict overlay, contract, Fedora packages built in, 32-bit userspace from `Compat.i386`.

- `apps/overlays/net.lutris.Lutris.yml`: drops `org.freedesktop.Flatpak`, the screen saver name and `--filesystem=home`; adds `~/Games`,
  drives flagged "Use For Games" in Disks settings (added by `flatpak run`, ADR 0036), read-only Downloads, `xdg-data/{applications,icons}:create` and only Steam's `steamapps` (read-only); declares
  the Wine, Mono, VLC, GTK 2 and Java extensions. The overlay key `remove-items` (see `scripts/retarget-manifest.py`) removes exact list entries.
- `apps/contracts/net.lutris.Lutris.yml` also records every upstream permission (`watch-finish-args`), so a permission Flathub adds fails
  the build until reviewed. `tests/test_lutris.py` asserts the narrowed result.
- Two bridges replace host access (ADR 0016), reached through shims in `apps/overlays/net.lutris.Lutris/oculus-bridge-shim`:
  `pantheon-terminal` (`com.oculusdesktop.terminal.Launcher`, Lutris's "Run in terminal") and `oculus-flatpak`
  (`com.oculusdesktop.AppBridge`, Lutris's Flatpak runner and the Steam account). Without the services the shims exit 127.
- `apps/patches/net.lutris.Lutris/lutris/`: patches to Lutris's own source (applied to the `lutris` module): the Flatpak shim, the Steam
  account, Granite light/dark, an AppStream paragraph. Check they still apply with `LUTRIS_SOURCE=<checkout at the pinned commit>`.
- `apps/overlays/net.lutris.Lutris/oculus-lutris` starts Lutris with the loader audit library (`apps/overlays/_shared/multiarch-audit.c`,
  shared with Steam); Proton needs it.

## Game drives
A partition the user flags "Use For Games" in Disks settings is available to every launcher in `/usr/share/oculus/game-launchers.conf`
(Steam, Lutris, Nexus Launcher, openbnet, the Epic Games Launcher), wherever it is mounted. The patched `flatpak run` adds it at each
start, so an app names no drive in its permissions and carries no patch for it (ADR 0036, 0025). A launcher that is already open has to be restarted.

## Epic Games Launcher
Flathub's package on the Oculus runtime (`apps/overlays/com.epicgames.launcher.yml`, ADR 0036). Epic's `.deb` is extra data: `apply_extra`
(`apps/overlays/com.epicgames.launcher/`) unpacks it on the user's machine into `/app/extra`, linked from `/app/bin/egl-bin` and `/app/lib/epic-games-launcher`.
Games run through the `egl-umu` shim (pinned commit, edited in the overlay) with the shared umu and GE-Proton (ADR 0033). The menu icons are taken from the `.deb` at build time, not kept here. Same 32-bit
extensions and GPU choice as Steam and Lutris. x86_64 only.

## Nexus Launcher
`apps/recipes/org.xodusgaming.nexus`: upstream's native launcher and its backend, built from source. `native-signin.patch` uses the
built-in backend, turns off self-updates, and signs in to Microsoft with `signin/nexus-signin.vala`, a WebKitGTK window, as a sandbox
cannot drive an installed browser (passkeys do not work in it).

## Shared GE-Proton and umu
Two extensions of `com.oculusdesktop.Platform` (docs ADR 0033), mounted into each app that declares them.

- `com.oculusdesktop.Gaming.Proton-GE` (branch `stable`): GloriousEggroll's latest release, downloaded from GitHub by the
  user's machine (extra data). `proton-ge.yml` checks daily. It comes with Lutris and openbnet; Steam users add it in
  Software. It replaces `com.valvesoftware.Steam.CompatibilityTool.Proton-GE` (end-of-life with a rebase, `apps/superseded.yml`).
- `com.oculusdesktop.Gaming.Umu` (branch per Fedora release): upstream's latest umu-run zipapp, built by `extensions.yml`.
  The Steam Linux Runtime it downloads stays in each app's own data.

## openbnet
`io.github.gloriouseggroll.openbnet`, a Battle.net launcher, built from source (`apps/recipes/`). Not preinstalled.

- Upstream has no releases, so `apps.yml` follows its `main`: the daily job rebuilds on a new commit, and the recipe's
  `prepare.sh` points the manifest at it and vendors its crates from `Cargo.lock`. A patch that stops applying fails the
  build, opens an issue and leaves the last good version published. Patches are kept here and not sent upstream.
- `openbnet-gamelogin.exe` is compiled with Fedora's MinGW (rpm bundle, removed from the app after building).
- Upstream downloads the latest GE-Proton for itself. `0002-shared-proton.patch` makes the shared one the default and
  skips that download while it is installed.
- The shop's web pane is left out (it needs WPE WebKit 2.54, which Fedora doesn't package); shop pages open in the browser.
- A second drive is in the sandbox only when the user flags it "Use For Games" in Disks settings (ADR 0036); a launcher that is already open must be restarted.

## Fedora's apps: Firefox, Chromium, LibreOffice and GIMP
`org.mozilla.firefox`, `org.chromium.Chromium`, `org.libreoffice.LibreOffice` (with `.Locale`, its translations; the offline
help is left out) and `org.gimp.GIMP` are Fedora's Flatpaks, republished on the Oculus runtime (docs ADR 0023). Not
preinstalled. `.github/workflows/fedora-apps.yml` runs `scripts/mirror-fedora-apps.sh` daily (`apps/fedora-apps.txt` lists them) and
publishes only when Fedora's image or the retarget script changed (`state/fedora-apps.json`).

- `scripts/retarget-app.py`: Fedora's layers stay as they are. One layer points `[Application]` at the Oculus runtime and SDK
  (also in the AppStream `<bundle>`), and holds the **policy placeholder**: Firefox's `distribution/policies.json` (empty
  policies) and Chromium's empty `chromium/policies/policies/managed/`.
- LibreOffice and GIMP are not browsers: they use the system resolver, so the website filter applies, and they get neither the
  placeholder nor the marker below.
- A browser's AppStream data gets `<custom><value key="com.oculusdesktop.bypasses-parental-controls">web</value></custom>`;
  Oculus Software and the family service warn on it.
- For a user with a website filter, `flatpak run` binds `/usr/share/oculus/browser-policies/...` over the placeholder
  (`packages/specs/oculus-flatpak`, `oculus-flatpak-browser-policy.patch`), so DNS over HTTPS and proxies stay off. The table in
  the patch (`browser_policies`) and `PLACEHOLDERS` in `retarget-app.py` must list the same apps (`tests/test_retarget_app.py`).
- To add another app: a line in `apps/fedora-apps.txt` and its ID in `NO_POLICY` (extensions in `EXTENSIONS`).
- To add a browser: a line in `apps/fedora-apps.txt` (or another source), its placeholder and policy file, and an entry in the patch.
- Not stopped by policy: Chromium command-line flags, IP addresses, browsers the child brings along.

## Maintenance
- New Fedora release: change `FEDORA_RELEASE`. Fedora point updates need nothing; the daily run picks up new base images and package updates.
- New Oculus release: bump `OS_VERSION` (must match `VERSION_ID` in `/etc/os-release`).
- Add an app: add it to `apps/apps.yml`, with `repo` (GitHub) or `git` (any https clone URL). It must be free to
  install. Proprietary apps are fine; the packaging recipe must be public and open source.
- elementary's reviewed apps are built by default. Open-source ones that ask for payment are shipped free; paid ones
  without an open-source license are skipped.
- Renamed app: add `old-id: new-id` to `apps/superseded.yml`. The old ID is no longer built; its last image stays in the
  index marked end-of-life with a rebase, so Oculus Software moves installed users to the new ID, with their data unless the entry says `data: false`. The
  index run warns when an app's AppStream `<replaces>` names a published app that is not listed.
- Remove an app (a developer's opt-out): add its ID to `excluded` in `apps/excluded.yml`. It leaves the index with the
  next publish.

## Build lanes
The apps that need building are split into at most 20 lanes of nearly equal size (`check-upstream.py`), and each lane
builds its apps one after another (`build-lane.py`). A failed app doesn't stop its lane. An app that never got a result
(the lane ran out of time or died) is recorded as pending and built by the next run. Build jobs have a read-only token;
the publish job accepts from a lane only the apps that lane was given (`publish-lanes.py`).

## Signing
Every publish signs the image it pushed (`publish-oci.sh`, `sign-image.py`); signatures are committed to
`state/signatures/` and served as `/sigs/`. The key's signing subkey is the `OCULUS_SIGNING_KEY` secret of the
`publish` environment; the public key is `signing/oculus.gpg`. Each image is signed under the registry's name and the
index's host, because system installs expect the latter (flatpak/flatpak#6962).

Clients check signatures only while `signing/enforce` exists. To turn that on:
1. Run the "Sign published images" workflow, so everything already published is signed.
2. Test a system install and update against the signed remote in a VM.
3. Add `signing/enforce`, and ship the os-image change that updates existing installs.

## elementary apps
`scripts/prepare-app.sh` runs `scripts/rebrand-metainfo.py` on every `io.elementary.*` app's source before building: the AppStream
developer becomes the Oculus Desktop Project, links point at oculusdesktop.com and the central issue tracker, donation, translate
and elementary issue links and elementary-hosted screenshots are dropped, and one "Based on upstream work" credit is kept.
In-app About dialogs are not changed.

## Tests
`python3 -m unittest discover -s tests` (needs PyYAML). Covers index shape, rebuild decisions, build lanes, signing and manifest retargeting.

## Apps with host services

An Oculus app may ship services that the OS installs on the computer, described in `share/oculus-service/policy.ini`
(oculus-app-services). Set `host_service: true` in `apps.yml`; it is refused without `native: true`, so Oculus's own apps and direct
submissions may, and AppCenter rebuilds may not.

**Third parties' services are reviewed, and again whenever they change.** A signed helper can be as powerful as root.
Outside the `oculus-desktop` organization, an app is signed only while `policy.ini` and every program it names match
`reviewed_services` in its entry:

1. Build the app, then read `files/share/oculus-service/policy.ini` and every program it names. Check that no program
   runs or loads anything from outside what is signed, such as other files of the app.
2. `OCULUS_APP_ACCESS=<tool> python3 scripts/sign-service.py review <app-id> <app dir>` prints the hash.
3. Set `reviewed_services:` to it in `apps.yml`. That change rebuilds the app.

An update that leaves those files alone is published as usual. One that changes them fails with the new hash, and the
published version stays until someone has reviewed it. A compiled program that does not build the same twice needs
review on every build, so prefer scripts.

**What the host must have.** A compiled program declares in `NeedsLibraries=` whatever it loads beyond the C and GLib
libraries every image has. Before signing, the job reads what the published image has (its `org.oculus.provides`
label) and refuses an app that declares, or runs a script with, something that release lacks.

- The `service-apps` job builds these apps by themselves, then `scripts/sign-service.py` signs the policy and every
  program it names and puts the access into the AppStream data.
- The key is the `OCULUS_SERVICE_KEY` secret of the `publish` environment, used for nothing else. Its public half goes
  in `signing/services.gpg` here and in the OS image (`/usr/share/oculus/keys/oculus-services.gpg`).
- The build fails for any app that ships `share/oculus-service` without the flag, or asks for another app's services.

## Easy Anti-Cheat (Fortnite)

Games that use Easy Anti-Cheat on Linux need two things from the computer (docs/adr/0039-easy-anti-cheat.md):

- **Epic's service**, installed for every game. `com.epicgames.launcher` ships it as an app service (`service_overlay: true` in `apps.yml`: the
  policy and its helper are files of `apps/overlays/com.epicgames.launcher/oculus-service/`, not upstream's, and are reviewed like a third party's:
  `reviewed_services`). Epic's setup program is a second extra-data file; the helper `eac-install` refuses any file whose sha256 is not the one in
  the signed policy, then lets the setup program make a systemd-sysext (`Sysext=`), which the host merges. Epic updates the installed service itself.
  Epic changes the file at its unversioned URL now and then: `.github/workflows/eac-installer.yml` (weekly, `scripts/check-eac-installer.py`) opens
  an issue, and until the pin is bumped (overlay, policy, then `reviewed_services`) a fresh install fails to download it.
- **Kernel settings** (`lockdown=integrity`, IOMMU on, kexec off): the user's choice, offered by the settings daemon when the launcher starts without them
  (`GameProtection` on the app bridge) and in System Settings > Security & Privacy > Game Protection. Nothing in this repository sets them.
