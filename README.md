<div align="center">

# SFM Community Patcher v4.0

### *Engine stability, Vulkan graphics & community patches for Source Filmmaker*

**BedrockSFM** · **Limina Flow**

<br>

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?)](https://www.microsoft.com/windows)
[![SFM](https://img.shields.io/badge/SFM-32--bit-1B2838)](https://store.steampowered.com/app/1840/Source_Filmmaker/)

<br>

[English](instruction_eng.md) · [Русский](instruction_ru.md) · [Changelog](CHANGELOG.md) ·
[sfmptex format](docs/sfmptex-format.md) · [Community catalog](docs/community-github.md) ·
[Optimization guide](docs/optimization.md)

</div>

---

> [!WARNING]
> **Disclaimer**
>
> This project is **not affiliated with, endorsed by, or supported by Valve Corporation**. All patches are applied as **local byte-level edits** to your own game installation — **use at your own risk**.
>
> - PE file sizes are **never modified** (patches only replace bytes in-place).
> - Original DLLs are backed up automatically on first run to **`bin\backups\`**.
> - You must own Source Filmmaker via Steam. Valve binaries are **not** distributed with this repository.

---

## What's New in v4.0

- **Built-in updater** — a visible line next to the version chip always shows your update state (`This is the latest version` or `New update available`), with a **Check Updates** button and one-click download of a newer build.
- **Shadowed lights limit** — opt-in patch raises the SFM limit (8 → **70**, adjustable 9–127) in `bin\tools\ifm.dll`; signature verified against the `Too many shadowed lights!` check by binary scan. Restore covers `bin\tools\backups\`.
- **Performance tab & preset** — reversible viewport tweaks (`usermod\cfg\sfm_community_patcher.cfg` + marked `exec` hook), plus the full [optimization guide](docs/optimization.md).
- **Community tab** — browse patches from a GitHub-hosted catalog with **Official / Verified / Unverified** badges, search, install / update / remove with backups and a journal.
- **Publish to catalog, Godot-style** — submit your own patch with one **Publish to catalog…** button that prepares the files and hands off to your browser on GitHub. **No token is stored or sent by the app** — your credentials never leave your browser.
- **Community patch icons** — patches can carry an icon that is shown in the details pane (downloaded to a local cache).
- **Auto-update tracking** — installed patches with a newer version in the catalog are flagged with an update badge and a `N update(s) available` counter.
- **Custom patch editor v2** — metadata/action forms, templates, live hex validation, sha256 autofill from your SFM install, and in-place preview before building.
- **sfmptlib SDK** — write custom patches in Python with `PatchBuilder`, validate them, preview byte diffs without writing, and build `.sfmptex` packages.
- **English-only interface**, **persistent settings**, **configurable official catalog repo/branch**, and a separate **PROXY** option for the ReShade → DXVK chain.

---

## Key Features & Fixes

| Subsystem / Issue | Error Symptom | Target Binary |
|-------------------|---------------|---------------|
| **Hunk Memory** | `Engine hunk overflow!` | `bin\engine.dll` |
| **RBTree Index** | `CUtlRBTree overflow!` | `bin\engine.dll` |
| **Console Flags** | `FCVAR_CHEAT` command restrictions | `bin\engine.dll` |
| **KeyValues Pool** | `Out of keyvalue string space` | `bin\vstdlib.dll` |
| **Map Brushes** | `Map has too many brushes` | `bin\engine.dll` (8192 → 16384) |
| **Map Planes** | `Map has too many planes` | `bin\engine.dll` (65536 → 131072) |
| **Edicts** *(experimental)* | `ED_Alloc: no free edicts` | `engine.dll` — **off by default** |
| **Shadowed Lights** *(opt-in)* | `Too many shadowed lights! (n > 8)` | `bin\tools\ifm.dll` (8 → 9…127, default **70**) |
| **Graphics Chain** | ReShade + DXVK `d3d9.dll` conflict | `bin\ReShade.ini` → `[PROXY]`, or patch `shaderapidx9.dll` |

---

## Quick Start

1. Download **`SFM_Patcher_v4.exe`** (in this folder, or from [Releases](../../releases)).
2. Run it. The patcher will:
   - find your SFM installation automatically;
   - download and install DXVK and/or ReShade (each optional);
   - configure the ReShade → DXVK proxy chain (separate checkbox);
   - apply the engine patches you selected.
3. Optional: open the **Community** tab, browse patches, install with one click.
4. Launch Source Filmmaker from Steam.

One exe, no Python required.

---

## Requirements

- **OS:** Windows 10 or Windows 11 (64-bit host; SFM runs as **32-bit**)
- **Game:** [Source Filmmaker](https://store.steampowered.com/app/1840/Source_Filmmaker/) installed via **Steam**
- No Python, no manual DXVK/ReShade setup needed

---

## Command Line

```bash
SFM_Patcher_v4.exe --help
SFM_Patcher_v4.exe --cli --bin-dir "C:\...\SourceFilmmaker\game" --dry-run
SFM_Patcher_v4.exe --cli --bin-dir "..." --install-dxvk --install-reshade
SFM_Patcher_v4.exe --cli --bin-dir "..." --shadowed-lights --shadowed-limit 70
SFM_Patcher_v4.exe --cli --bin-dir "..." --performance
SFM_Patcher_v4.exe --cli --restore
```

`--performance` writes the reversible cfg preset to `usermod\cfg\`; `--restore`
removes it together with DLL backups (`bin\` **and** `bin\tools\`). See `--help`
for the full flag list.

---

## Community patches

The catalog is a GitHub repository with `patches/<id>/manifest.json` and a
generated `index.json`. Packages are distributed as GitHub Release assets, so
**no server is required**. The client:

- fetches the index from `raw.githubusercontent.com` (ETag/304);
- downloads the `.sfmptex` by `browser_download_url` and verifies sha256;
- verifies the package `id`, `version`, `manifest_sha256` and target hashes;
- applies through `sfmptlib` with backups and an uninstall journal.

The official catalog repository (default `BedrockDev/sfm-community-patcher`)
and its branch are **editable in the Community tab** and stored in settings;
whichever repo is set there is the trust root for the badges below.

**Trust levels** (computed by the catalog, never by the manifest):

| Badge | Meaning |
|---|---|
| **Official** | Published by the catalog repository itself |
| **Verified** | Curated index entry with asset + manifest sha256 |
| **Unverified** | Third-party/local patch; blocked by default |

### Publishing your own patch

Open the **Community** tab → **Publish to catalog…**, pick your built
`.sfmptex` (name, nick, version and description auto-fill from the package),
optionally add an icon, choose an output folder, and the app prepares the
catalog files (`patches/<id>/manifest.json`, `catalog.json`, optional icon and
a ready PR body) and **opens your browser** to fork the catalog and open the
Pull Request. **No token is handled by the app** — the confirm-and-merge flow
stays on github.com, in the style of the Godot Asset Library. The PR body
carries the `waiting for check` status until a curator merges it.

See [docs/community-github.md](docs/community-github.md) for the repository
layout, `index.json` schema and CI flow; [docs/sfmptex-format.md](docs/sfmptex-format.md)
for the package format and SDK.

---

## Writing a custom patch (SDK)

```python
from sfmptlib import PatchBuilder

patch = (
    PatchBuilder("com.me.shadow-lights", "Shadowed Lights 70", "1.0.0",
                 author="me", description="8 -> 70 shadowed lights (ifm.dll)")
    .add_target("bin/tools/ifm.dll")
    .add_bytes("bin/tools/ifm.dll",
               find="83 F8 08 7E 2C 6A 08", replace="83 F8 46 7E 2C 6A 46")
)
patch.validate()
patch.build("shadow-lights.sfmptex")
```

Rules: `bytes` only replaces same-length bytes in `.dll`; `ini` only writes
`.ini/.cfg/.txt` outside `bin/`; `file` only copies into content directories.
The full rule set is in [docs/sfmptex-format.md](docs/sfmptex-format.md).

---

## Updating the patcher itself

On every start the app checks the GitHub release channel of this project:

- if you are on the newest build you see **This is the latest version**;
- if a newer build exists you see **New update available: vX.Y.Z** with a
  **Download** button — the new `.exe` is downloaded next to the current one,
  verified, and you just restart to switch.

Click **Check Updates** any time to re-check.

---

## Troubleshooting

### Rendering broken / black screen
- **Cause:** DXVK incompatibility with your GPU or driver.
- **Fix:** Update GPU drivers; if still broken, delete `bin\d3d9_vlk.dll` and `bin\d3d9_dxvk.dll` to disable DXVK. Patches still work without Vulkan.

### SFM crashes on startup
- **Cause:** Patches applied to a wrong DLL version, or SFM updated after patching.
- **Fix:** Click **Restore** in the patcher, or verify game files in Steam, then re-patch.

### "Engine hunk overflow" still appears
- **Cause:** Patches not applied or SFM updated.
- **Fix:** Run the patcher again; check **Diagnostics** and report it.

### ReShade not loading
- **Cause:** `ReShade.ini` missing, proxy disabled, or DXVK not installed.
- **Fix:** Enable "Configure ReShade → DXVK proxy" and run again. Manually:
  ```ini
  [PROXY]
  EnableProxyLibrary=1
  ProxyLibrary=d3d9_vlk.dll
  ```

### Community patch says "Unverified"
- **Cause:** The patch is not in the curated index with hashes.
- **Fix:** Install only if you trust the source, and enable "Allow Unverified patches" in the Community tab. Binary changes in Unverified patches require a second opt-in.

### How to report a bug
1. Open the patcher, click **Diagnostics**.
2. Select all and copy the log.
3. Open a [GitHub issue](../../issues/new) and paste it.

---

## Rollback & Maintenance

| Goal | Procedure |
|------|-----------|
| **Undo patcher changes** | Click **Restore** in GUI, or `--cli --restore` |
| **Undo one community patch** | Community tab → select patch → **Remove** |
| **Restore vanilla Steam files** | Steam → SFM → Properties → **Verify integrity of game files** |
| **Remove graphics stack** | Delete `bin\d3d9.dll`, `bin\d3d9_vlk.dll`, and ReShade presets/shaders |

Backups are saved to **`bin\backups\`** on first patch and never overwritten.
Community packages keep their own journal in `bin\backups\sfmptlib\<id>\`.

---

## Building from Source

```bash
pip install pyinstaller
python build.py
```

Output: `dist\SFM_Patcher_v4.exe`

---

## License

**MIT License** — Copyright (c) 2026 **BedrockSFM**, **Limina Flow**. See [LICENSE](LICENSE).

Third-party components ([DXVK](https://github.com/doitsujin/dxvk), [ReShade](https://reshade.me/)) remain under their respective licenses. Source Filmmaker and the Source engine are trademarks of **Valve Corporation**.

---

<div align="center">

**Built for the SFM community · Patch responsibly · Back up before you ship**

</div>
