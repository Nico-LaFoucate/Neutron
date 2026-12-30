<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/neutron-logo-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/neutron-logo-light.png">
  <img src="assets/neutron-logo-light.png" alt="Neutron" width="150">
</picture>

# Neutron

**Your creative apps, running on Linux: Adobe Creative Cloud and other Windows creative software, on a Wine-based compatibility engine tuned for professional work.**

Premiere Pro · After Effects · Photoshop · Lightroom Classic · Illustrator · InDesign · Audition · Media Encoder<br>
DaVinci Resolve · VEGAS Pro · Pro Tools · Media Composer · FL Studio · Ableton Live · Toon Boom Harmony
— accelerated on your GPU, running on Linux.

<br>

![Status](https://img.shields.io/badge/status-beta_2-2BB673)
![Platform](https://img.shields.io/badge/platform-Linux-informational)
![Built on Wine](https://img.shields.io/badge/built_on-Wine-8A2BE2)
![GPU](https://img.shields.io/badge/GPU-Vulkan_·_CUDA_·_NVENC-76B900)
![License](https://img.shields.io/badge/license-LGPL_2.1+-blue)

</div>

---

> [!CAUTION]
> **Only download Neutron from here or from [neutronproject.org](https://neutronproject.org).** A fake copy of this repository on GitHub hands out malware ([report](https://github.com/Nico-LaFoucate/Neutron/discussions/65)). Copies anywhere else aren't ours: don't download Neutron from them.

> [!WARNING]
> **Neutron is in beta.** Things break, and you must bring your own legally licensed Adobe software.
>
> - **Beta 2** came out on December 3, 2026: runtime 11.10-238, Neutron 1.0.0-beta.44, Mud Hut 0.3.13
>   and Collider 0.1.20. Other Windows programs now run beside the Adobe apps ([Windows programs](#windows-programs)).
> - The applications below are used for real work, including paid client work. They are developed
>   on CachyOS with KDE Plasma (Wayland).
> - Neutron runs on **NVIDIA, AMD and Intel GPUs**. Users also run it on Fedora, Ubuntu, Bazzite, Nobara
>   and Arch, under GNOME and Hyprland as well as KDE.
> - **AMD GPUs:** Photoshop 2026 and Premiere Pro 2026 use the GPU, and Illustrator 2026 runs.
>   Premiere needs an OpenCL driver installed: AMD's ROCm OpenCL or Mesa's OpenCL. Hardware video
>   encoding on AMD is new in runtime 11.10-133 ([#22](https://github.com/Nico-LaFoucate/Neutron/issues/22)).
> - **Intel GPUs:** Premiere Pro 2026 runs very well and Photoshop 2026 works on Iris Xe graphics,
>   with Intel's OpenCL runtime and media driver installed ([Discussion #32](https://github.com/Nico-LaFoucate/Neutron/discussions/32)).

---

## What is Neutron?

Linux is already a first-class platform for gaming, development, and infrastructure — but
professional content creators are still tethered to Windows and macOS by the deep OS
dependencies of industry-standard creative tools.

**Neutron aims to close that gap.** Just as Valve's Proton tailored Wine to make Windows games
run near-natively on Linux, Neutron forks and tunes Wine specifically for the demands of
professional creative software: high-throughput media pipelines, GPU compute, color management,
licensing daemons, and the tangle of inter-process communication these suites rely on.

The goal is simple to state and hard to reach: make Linux a rock-solid daily driver for
multimedia professionals.

Neutron is the **engine**. It is designed to be driven directly from its command line, or through
[**Collider**](#collider--the-companion-launcher), a graphical launcher and prefix manager built
on top of it.

---

## Architecture

Neutron sits between your creative applications and the Linux graphics stack, coordinating a
patched Wine foundation and shipping the fixes those applications need to run.

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg">
  <img src="assets/architecture-light.svg" alt="Neutron architecture: Adobe apps run on the Neutron engine, which drives a patched Wine + DXVK + vkd3d-proton foundation on top of the Linux graphics and compute stack." width="820">
</picture>

</div>

---

## Compatibility

> [!NOTE]
> These are results observed on the test machines described above. Tiers match the
> [status board](https://neutronproject.org), which is canonical:
>
> | Tier | Meaning |
> | :--- | :--- |
> | 🟢 `Works` | Usable for real work |
> | 🟡 `Partial` | Launches, major gaps |
> | 🔵 `Likely` | Inherits fixes from another release, unverified |
> | 🔴 `Not working` | Confirmed broken |
> | ⚪ `Untested` | Assume broken |
> | 🟣 `Planned` | Not supported yet |
> | 🔬 `Experimental` | Runs, with caveats |
>
> Support is tracked **per release** — a fix landing on one version does not automatically carry
> to the next.

| Application / Feature | Status | Notes |
| :--- | :--- | :--- |
| **Premiere Pro 2025** | 🟢 `Works` | GPU/Mercury rendering, timeline playback, and hardware **NVENC** export that muxes natively into a valid MP4. |
| **After Effects 2025** | 🟢 `Works` | Workspace, dialogs, and **composition rendering** (Wine's Direct2D was missing the un-premultiply effect AE treats as fatal). Rulers, guides and layer handles draw too. |
| **Photoshop 2025** | 🟢 `Works` | Stable for day-to-day work. The full workspace docks on **File → New**; GPU canvas drawing (~56 fps in testing). |
| **Lightroom Classic** | 🟢 `Works` | Imports 1000+ RAW files, SD-card hotplug, masking, AI Denoise, Edit-in-Photoshop. UI load-in is slow. |
| **Illustrator 2025** | 🟢 `Works` | Artboard, panels and toolbars render correctly (a whole-window shear traced to `CreateBitmapIndirect` discarding the caller's stride). |
| **Media Encoder 2025** | 🟢 `Works` | Queue, render and export end-to-end, including native muxing. |
| **Audition 2025** | 🔵 `Likely` | Tested on 2026 (below). Its fixes are in Neutron's Wine, so the 2025 build should run as well, but it hasn't been tried. Launch it with `neutron launch audition`. |
| **InDesign 2025** | 🔵 `Likely` | Tested on 2026 (below). Its fixes are in Neutron's Wine, so the 2025 build should run as well, but it hasn't been tried. Launch it with `neutron launch indesign`. |
| **Lightroom CC** | 🟢 `Works` | The cloud app, distinct from Lightroom Classic: `neutron launch lightroomcc`. Lightroom 10 needs runtime 11.10-206 or later; earlier runtimes stop at startup. Its cloud and local libraries open, photos can be edited, and its round buttons draw correctly. |
| **Animate 2024** | 🟢 `Works` | Canvas, panels and playback. Its home screen is sometimes blank — a bug that also happens on Windows; File → New works. |
| **Dynamic Link** (Premiere ↔ After Effects) | 🟢 `Works` | Full round trip, and either app can open the other from its Dynamic Link menu (runtime 11.10-118 or later). |
| **CEP / UXP panels** | 🟢 `Works` | Third-party panels render and stay interactive inside their docks. |
| **Pen / tablet input** | 🟢 `Works` | Pressure, tilt and eraser via WinTab, at the tablet's native resolution. The first-stroke stray is fixed — Wine's WinTab context declared `lcOutExt` in tablet units where a real Wacom declares screen pixels, a factor-of-UPP error in the mapping Photoshop uses before it calibrates. |
| **Drag and drop from the file manager** | 🟢 `Works` | Dropping files from Dolphin into an application. |
| **NVIDIA (CUDA / NVENC)** | 🟢 `Works` | The primary hardware used in development (RTX 5070, nvidia-open). |
| **AMD GPUs** | 🟢 `Works` | Photoshop 2026 and Premiere Pro 2026 use the GPU (Premiere through AMD's ROCm OpenCL or Mesa's OpenCL), and Illustrator 2026 runs. Hardware video encoding on AMD is new in runtime 11.10-133 ([#22](https://github.com/Nico-LaFoucate/Neutron/issues/22)). |
| **Intel GPUs** | 🟢 `Works` | Premiere Pro 2026 runs very well and Photoshop 2026 works on Iris Xe graphics with Intel's OpenCL runtime and media driver (`intel-opencl intel-compute-runtime intel-media-driver` on Fedora) ([#32](https://github.com/Nico-LaFoucate/Neutron/discussions/32)). |
| **X11 sessions** | 🔬 `Experimental` | On an X11 session, Neutron stays Experimental: the window fixes in beta 2 are made for Wayland. |
| **Third-party plugins** | 🟢 `Works` | In daily use: Captioneer and other third-party panels in Premiere Pro, and VST3 audio plugins in Premiere Pro. Install them with Collider's Plugins page or `neutron plugins install`: plugin files, extension panels (`.zxp`), UXP plugins (`.ccx`), VST3 plugins, scripts and vendors' Windows installers ([how-to](https://neutronproject.org/wiki/start/basics/plugins/)). The aescripts + aeplugins manager runs; installing plugins through it hasn't been tested yet. |

### Creative Cloud 2026

The table above is the 2025 line; the 2026 and 2027 lines are below.

| Application | Status | Notes |
| :--- | :--- | :--- |
| **Premiere Pro 2026** | 🟢 `Works` | Runs on this release, inheriting the 2025 fixes with no new engine work. |
| **Photoshop 2026** | 🟢 `Works` | Stable for day-to-day work on this release. |
| **After Effects 2026** | 🟢 `Works` | Installs and runs on this release. It has been used for day-to-day work. |
| **Illustrator 2026** | 🟢 `Works` | Installs and runs on this release. |
| **Media Encoder 2026** | 🟢 `Works` | Installs and runs on this release. |
| **Lightroom Classic 2026** | 🟢 `Works` | Installs and runs on this release. |
| **Animate** | 🟢 `Works` | Adobe stopped updating Animate in 2024, so Creative Cloud 2026 installs the same app as 2025. Canvas, panels and playback; its home screen is sometimes blank — a bug that also happens on Windows; File → New works. |
| **Audition 2026** | 🟢 `Works` | `neutron launch audition`: recording, playback and effects work, and its Learn panel renders. |
| **InDesign 2026** | 🟢 `Works` | `neutron launch indesign`: new documents, typing and the Type → Font menu work. |
| **Lightroom CC** | 🟢 `Works` | The cloud app, distinct from Lightroom Classic: `neutron launch lightroomcc`. Lightroom 10 needs runtime 11.10-206 or later; earlier runtimes stop at startup. Its cloud and local libraries open, photos can be edited, and its round buttons draw correctly. |
| **Dynamic Link** (Premiere ↔ After Effects) | 🟢 `Works` | Full round trip, and either app can open the other from its Dynamic Link menu — tested both ways on this release (runtime 11.10-118 or later). |

### Creative Cloud 2027

| Application | Status | Notes |
| :--- | :--- | :--- |
| **Premiere Pro 2027** | 🟢 `Works` | Runs on this release the same as 2026: projects, playback, Effect Controls and export. |
| **Photoshop 2027** | 🟢 `Works` | Runs on this release the same as 2026. Its tip videos play with runtime 11.10-206 or later. |
| **After Effects 2027** | 🟢 `Works` | Runs on this release the same as 2026: compositions, preview and Render Queue export. With After Effects 2026 installed beside it, use Neutron 1.0.0-beta.42 or later, which sets up the 2027 app. |
| **Illustrator 2027** | 🟢 `Works` | Runs on this release the same as 2026. Installing it needs Mud Hut 0.3.11 or later (`neutron update` installs it). |
| **Media Encoder 2027** | 🟢 `Works` | Runs on this release the same as 2026: queue and export. |
| **Lightroom Classic 16** | 🟢 `Works` | Runs the same as 15.6: Library, Develop, AI Denoise, export and Edit In. |
| **Animate 2027** | 🟢 `Works` | Runs on this release the same as 2026: canvas, drawing, frames and playback. |
| **Audition 2027** | 🟢 `Works` | `neutron launch audition`: playback with level meters, effects and multitrack sessions, the same as 2026. |
| **InDesign 2027** | 🟢 `Works` | `neutron launch indesign`: new documents, typing, the Type → Font menu and PDF export. On its first launch InDesign analyzes every installed font once for its Find Similar Fonts feature. This runs in the background on one CPU core for about 10 to 15 minutes, and InDesign can be used meanwhile. If InDesign is closed before it finishes, it starts over on the next launch. |
| **Bridge 2027** | 🟢 `Works` | `mudhut install bridge --method download --prefix <your Adobe prefix>`: Adobe's file browser, which brings Camera Raw with it. Camera Raw from Bridge runs at about 60 frames per second when you pan or drag a slider. Installing it needs Mud Hut 0.3.13 or later (`neutron update` installs it). |
| **InCopy 2027** | 🟢 `Works` | `mudhut install incopy --method download --prefix <your Adobe prefix>`: InDesign's companion for editors. Installing it needs Mud Hut 0.3.13 or later (`neutron update` installs it). |
| **Acrobat** | 🔬 `Experimental` | `neutron launch acrobat`. Acrobat's Protected Mode sandbox cannot run under Wine, and with it on Acrobat does not open, so Neutron turns Protected Mode off when it sets up the prefix and at each launch. Needs Neutron 1.0.0-beta.44 or later. |
| **Lightroom CC** | 🟢 `Works` | The cloud app, distinct from Lightroom Classic: `neutron launch lightroomcc`. Lightroom 10 needs runtime 11.10-206 or later; earlier runtimes stop at startup. Its cloud and local libraries open, photos can be edited, and its round buttons draw correctly. |

### Windows programs

Other Windows programs install into your Adobe prefix with `neutron programs install <installer>` (or
"Install a program…" in Collider), the way programs share one Windows install, and each one gets its own
entry in your app menu. They need Neutron 1.0.0-beta.44 or newer, and their fixes are in runtime
11.10-238. These were tested in our lab during the beta 2 work, the Avid apps also on our own desktop. Their known issues are on the
[Known issues](https://neutronproject.org/wiki/start/help/known-issues/) page.

| Program | Status | Notes |
| :--- | :--- | :--- |
| **Avid Media Composer** | 🟢 `Works` | |
| **Avid Pro Tools** | 🟢 `Works` | |
| **FL Studio 2026** | 🟢 `Works` | |
| **VEGAS Pro 2027** | 🟢 `Works` | It needs Microsoft .NET Framework 4.8, which `neutron programs dotnet` adds. |
| **Toon Boom Harmony 27.1** | 🟢 `Works` | |
| **Toon Boom Storyboard Pro 27.1** | 🟢 `Works` | |
| **AutoCAD 2027** | 🟢 `Works` | |
| **DaVinci Resolve 21.2** | 🟢 `Works` | Editing, playback, and rendering to DNxHR, H.264 and H.265. |
| **Affinity** | 🟢 `Works` | |
| **Cavalry** | 🟢 `Works` | |
| **Ableton Live 12** | 🟢 `Works` | |
| **vMix 29** | 🟢 `Works` | Including recording (MP4, AVI and the FFMPEG page) and GT Title Designer. |
| **CapCut** | 🟢 `Works` | |
| **Filmora** | 🟢 `Works` | |
| **VSDC** | 🟢 `Works` | |
| **Topaz Photo** | 🟢 `Works` | Confirmed by a user, with the cloud and the local models. The local models Denoise MAX and Wonder need runtime 11.10-279 or later. We tested it up to sign-in ourselves. |

The [status board](https://neutronproject.org) tracks every release and is the canonical view. [What Neutron does today](https://neutronproject.org/wiki/start/basics/what-neutron-does/) covers the rest: installing and updating apps straight from Adobe, GPU acceleration, pen tablets, plugins and more.

> [!NOTE]
> Even where a specific app is untested, the core fixes built for the apps above — licensing and
> daemon isolation, GPU/compute mapping, font rendering, IPC, and native display/present paths —
> lay the groundwork for the rest of the Creative Cloud ecosystem.

---

## What Neutron actually does

Under the hood, Neutron is a set of targeted fixes and a runtime that assembles them. The main
focus areas:

- **🎨 Native display & present paths** — routing each application's on-screen surfaces through a
  path that actually works under Wine, so panels, canvases, and monitors render on the GPU.
- **⚡ GPU & compute mapping** — translating Windows compute APIs (D3D11/12, CUDA) into native
  Vulkan and `libcuda` for real-time effects, rendering, and export.
- **🔐 Licensing & daemon isolation** — keeping Adobe's own background licensing services running.
- **🔗 Inter-process communication** — the structural foundation for interoperability between
  suite applications (dynamic asset linking, panels, brokers).
- **📦 Hardware export** — NVENC output muxed natively into valid deliverables. (This began as an
  external finalize daemon; it was retired once the underlying fault — Microsoft's UCRT rejecting
  Wine's `\\?\` temp paths, which made the muxer skip interleaving — was fixed properly.)

The engine's fixes live in [neutron-wine](https://github.com/Nico-LaFoucate/neutron-wine), the
patched Wine runtime.

---

## Getting Started

> [!IMPORTANT]
> Neutron is in beta. You need your own licensed Adobe apps. You sign in inside the Adobe app, the
> same as on Windows; Neutron never touches your Adobe account or login.

**Requirements**

- 64-bit Linux with glibc 2.39 or newer (Ubuntu 24.04, Fedora 40, current Arch / CachyOS /
  Manjaro, openSUSE Tumbleweed) and a **Wayland** session. On an X11 session, Neutron stays
  Experimental: the window fixes in beta 2 are made for Wayland.
- An **NVIDIA**, **AMD** or **Intel GPU**. On AMD, Premiere Pro needs an OpenCL driver for GPU acceleration:
  AMD's ROCm OpenCL or Mesa's (`opencl-mesa` on Arch, `mesa-libOpenCL` on Fedora, `mesa-opencl-icd` on
  Ubuntu). On cards ROCm doesn't support, such as RX 5000, Vega and Polaris, use Mesa's and don't install
  ROCm. `neutron doctor` checks for it. AMD hardware video encoding (new in 11.10-133) uses Mesa;
  Fedora's and openSUSE's Mesa leave out H.264 and HEVC (RPM Fusion and Packman provide the full
  version). On Intel, install Intel's OpenCL runtime and media driver (on Fedora:
  `intel-opencl intel-compute-runtime intel-media-driver`).
- **32-bit (multilib) system and graphics libraries**: Adobe's apps start 32-bit helper processes.
- **Python 3** and **cabextract**.

**Install**

```bash
curl -LO https://github.com/Nico-LaFoucate/neutron/releases/latest/download/neutron
python3 neutron setup
```

`neutron setup` downloads [neutron-wine](https://github.com/Nico-LaFoucate/neutron-wine) and the
[Mud Hut](https://github.com/Nico-LaFoucate/Mud-Hut) installer from GitHub, Microsoft's Visual C++
runtimes and GDI+ from Microsoft, Microsoft's core fonts and d3dcompiler_47 from public copies of
Microsoft's original files (each checked against a pinned checksum), and Adobe's Creative Cloud
package from Adobe, and installs [Collider](https://github.com/Nico-LaFoucate/Collider) with a menu
entry. It may ask for your password once, to turn on ntsync, which makes the apps much faster. Then
open **Neutron Collider** and install your apps from its Mud Hut tab.

`neutron update` updates everything and moves your prefixes to the new runtime. A prefix on a
test build (a build newer than the release, or one you were given to test) stays where it is;
`update` names it and prints the command that moves it.
`neutron uninstall` removes Neutron; it asks before deleting any prefix.

### The `neutron` CLI

`neutron` is the engine's front door — the same interface Collider drives. For structured output,
put `--json` before the command: `neutron --json doctor --prefix <path>`.

| Command | What it does |
| :--- | :--- |
| `neutron setup` / `update` / `uninstall` | Install, update or remove everything (see above). |
| `neutron launch <app> [file]` | Launch an app through the Neutron stack. Apps: `premiere`, `photoshop`, `lightroom`, `aftereffects`, `illustrator`, `animate`, `mediaencoder`, `audition`, `indesign`, `bridge`, `incopy`, `lightroomcc` (Lightroom, the cloud app) and `acrobat` (experimental). Supports `--prefix`, `--scale`, and opening a project file. Every launch writes a log to `~/.local/share/neutron/logs/`; from a terminal it names the file and shows only the app's errors there (`--verbose` shows all of its output, `--console` stays until the app closes). |
| `neutron prefix provision <path>` | Make a Wine prefix Neutron-ready: Microsoft's components, the runtime's DXVK / vkd3d-proton / NVIDIA DLLs, fonts, display fixes. |
| `neutron prefix remove <path>` | Move one of Neutron's prefixes to the trash, with its menu entries. When its folder is missing (deleted, or on a drive that is not plugged in), it asks and then only takes the prefix off Neutron's list; `neutron prefix provision <path>` adds it again if the folder comes back. |
| `neutron prefix info <path>` | Report the paths and state Collider needs. |
| `neutron apps --prefix <path>` | List apps and install status in a prefix. |
| `neutron doctor --prefix <path>` | Health-check the prefix and stack. |
| `neutron report` | Print everything a bug report needs: distribution, desktop, GPU, versions, `doctor` for each prefix, the display scale and the end of the newest app log, with its age and a note when it is not from the latest launch (a launch with `--no-log`, or with `--console` and no `--log`, keeps none). Your user name, home folder, computer name, email addresses and sign-in tokens are replaced with placeholders. |
| `neutron teardown [--app <id>]` | Close one app, or the whole prefix, cleanly — apps save their preferences, and Adobe's orphaned daemons are swept so they can't wedge the next launch. An app that is still open after 25 seconds, for example because it asks whether to save your work, is left open and named; `--force` ends it without saving. It refuses while the prefix is being set up or updated; `--force` ends that too. |
| `neutron display` | Show the display scale Neutron will use, and whether it is one Adobe's UI lays out cleanly. A scale set in Collider's Preferences applies to every launch, including the app menu and desktop icons. |
| `neutron runtime install --version <v>` | Install a specific [neutron-wine](https://github.com/Nico-LaFoucate/neutron-wine) version (e.g. a pre-release), verified against its sha256. `--manifest <file or URL>` installs the build a manifest names. |
| `neutron plugins install <file>...` | Install plugins into a prefix where their Windows installers would put them: `.aex`/`.prm`, Photoshop and Illustrator plugin files, `.zxp` extension panels (signature checked first), `.ccx` UXP plugins, `.vst3`, scripts (`--app` says which app), or a plugin vendor's `.exe`/`.msi` installer, run in the prefix. A whole program goes in with `neutron programs install`. |
| `neutron plugins list` / `folder` | List the third-party plugins and programs in a prefix, or print the folder each kind of plugin goes into. |
| `neutron plugins remove <plugin>` | Remove a third-party plugin `plugins list` shows, by its name, path or id. Its files go to your desktop's trash, where you can restore them. A program a vendor's installer put in the prefix is uninstalled with its own uninstaller, and a plugin that belongs to such a program is refused with that program's name. Plugins Adobe installed with its apps are never touched. Close the Adobe apps first; `--dry-run` only says what would happen. |
| `neutron programs install <installer>` | Install another Windows program into an Adobe prefix, beside the apps, the way programs share one Windows install. Neutron runs the program's `.exe` or `.msi` installer, and each program it adds to the Start menu gets its own entry in your app menu. A program that installs others (Boris FX Hub installs VEGAS Pro) adds them to your app menu too, while it runs through Neutron. `neutron update` and `neutron prefix provision` add an entry for each program already in a prefix's Start menu that has none (one installed before this version), except Adobe's apps, which have their own. |
| `neutron programs list` / `launch <program>` | List the programs installed this way, or start one the way its menu entry does (`--prefix`, `--scale` and a file to open work as they do for `neutron launch`). |
| `neutron programs remove <program>` | Uninstall a program the way Windows' Apps settings does: Neutron runs the program's own uninstaller (a Windows Installer program through `msiexec`), then removes its app-menu entry. Its uninstaller decides which files go; Neutron deletes none, and shared parts other programs use (Visual C++ runtimes, Wine Mono, .NET) stay. `--quiet` runs it without its window where the program's installer recorded a quiet command. A program whose uninstaller is missing or fails: `--forget` removes only its menu entry and leaves its files. Close the program first. Adobe apps are removed with `mudhut remove <app> --prefix <your Adobe prefix>`. |
| `neutron programs dotnet` | Add Microsoft .NET Framework 4.8 to a prefix, for programs built on it. Windows has it built in; `neutron programs install` and Collider say when a program needs it. It downloads about 120 MB from Microsoft and takes a few minutes; close the apps in the prefix first. |
| `neutron runtime list` / `prune` | List the installed runtimes, their size and what still uses each; `prune` removes the ones no prefix, menu entry or running app uses. |

---

## Collider — the companion launcher

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/collider-neutron-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/collider-neutron-light.png">
  <img src="assets/collider-neutron-light.png" alt="Collider" width="120">
</picture>

</div>

Neutron is the engine; **Collider** is the cockpit. It's a graphical launcher and prefix manager
built to sit on top of Neutron — one tinted tile per installed app, installing apps through Mud
Hut, prefix provisioning, display scaling and theming, all without touching a terminal.

Collider lives in its [**own repository**](https://github.com/Nico-LaFoucate/Collider). Neutron is
fully usable on its own via the CLI above — Collider is the convenience layer for people who'd
rather click than type.

---

## Repository layout

| Path | Contents |
| :--- | :--- |
| [`bin/neutron`](bin/) | The Neutron CLI — the engine front door. |
| [`scripts/`](scripts/) | The CLI's release script and the support snapshot tool. |
| [`tests/`](tests/) | Tests for the CLI. |

Documentation, known issues and guides live on the wiki at
[neutronproject.org/wiki](https://neutronproject.org/wiki/).

---

## Reporting bugs

Report problems with launching and running the apps, and with the `neutron` CLI, on this
repository's [Issues](https://github.com/Nico-LaFoucate/Neutron/issues/new/choose). The form asks for
the output of `neutron report`. Collider, Mud Hut and neutron-wine each have
their own Issues for problems with that piece. Questions go to
[Discussions](https://github.com/Nico-LaFoucate/Neutron/discussions). Report security problems
privately: see [`SECURITY.md`](SECURITY.md).

---

## Contributing

Contributions are welcome — please open an issue to discuss approach before large PRs. The ground
rules (full version in [`CONTRIBUTING.md`](CONTRIBUTING.md)):

- **Test on a real app.** Run the Adobe app your change affects, before and after.
- **Windows behavior is the reference.** When Neutron behaves differently from Windows, that is our
  bug, and the fix makes it behave like Windows.
- **No per-app hacks in Wine.** Fix what Wine gets wrong, so every app that depends on it benefits.
  Per-app launch and compatibility settings are fine.
- **Sign off your commits** (`git commit -s`, the Developer Certificate of Origin). There is no CLA.

AI-assisted contributions are welcome if you tested them on real apps and can explain them.
Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

---

## Support Neutron

Neutron was made for free, and every donation helps keep the project alive and in development.

- [Patreon](https://patreon.com/neutronproject): monthly support
- [Ko-fi](https://ko-fi.com/neutroncollider): one-time or monthly

## Downstream projects and custom work

If you ship a distribution or product built on Neutron and need work outside Neutron's roadmap, such as testing on your setup, fixes for apps Neutron doesn't support, or keeping your own patches working across Wine updates, write to contact@neutronproject.org about paid work. Fixes within Neutron's scope are always free; see [`CONTRIBUTING.md`](CONTRIBUTING.md).

## License

The `neutron` CLI is original code, licensed under the **GNU Lesser General Public License,
version 2.1 or later** (`LGPL-2.1-or-later`). See [`LICENSE`](LICENSE) for the full text. The
patches Neutron runs on live in [neutron-wine](https://github.com/Nico-LaFoucate/neutron-wine), where
each patch file carries the license of the project it modifies.

---

## Disclaimer

Neutron is an independent project by Nico LaFoucate and Ficus Media Group. Adobe and its product
names are trademarks of Adobe Inc. Neutron is not affiliated with or endorsed by Adobe.

Users must provide their own legally acquired Adobe licenses and accounts.

Neutron never modifies Adobe's program files. It changes a few of the apps' own settings, such as
the display setting `DS.DisableDirectXDisplay` in `Debug Database.txt`, the pen setting `UseSystemStylus`
in Photoshop's `PSUserConfig.txt`, and Acrobat's Protected Mode, which it turns off.
