# Changelog

All notable changes to **C64U Studio** are documented in this file.

---

## [0.3.10] — 2026-12-27 — Silent Windows 11 Auto-Updater Fix

### Fixes
- **Eliminated recurring Windows Terminal `find "<PID>"` popup loop during auto-updates (`updater.py`)**:
  - Replaced the `cmd.exe` batch swapper (`tasklist | find` + `ping` loop launched with conflicting `DETACHED_PROCESS | CREATE_NO_WINDOW`) with a truly hidden PowerShell `.NET` swapper (`[System.Diagnostics.Process]::GetProcessById`, `[System.IO.Directory]::Move`, `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`, `SW_HIDE`, `cwd=%TEMP%`) that spawns zero child console windows and never holds a directory handle on the install folder.
  - Preferred the full self-contained `C64U-Studio-v<ver>-windows-x64.zip` release bundle over `-portable.zip` during Windows auto-updates so bundled KickAssembler, portable JRE, and Oscar64 toolchains are preserved.
- **Clean immediate shutdown on update handoff (`update_dialog.py`)**:
  - Saves dirty tabs before staging, shuts down background servers via `action_quit()`, and exits frozen executables cleanly (`os._exit(0)`) so Windows releases `.exe`/`.dll` locks immediately.

---

## [0.3.9] — 2026-12-26 — Firmware 1.2.1 FTP Build Server, 1581 `.d81` Export, Per-Title Drive `.cfg`, VICE 3.11 Deploy & Python 3.11+

### Highlights
- **Commodore 1581 `.d81` Disk Image Exporter (`d81.py`)**:
  - Full 80-track × 40-sector (819,200-byte) reader/writer with Track 40 header (`'D'` / `'3D'`), dual-sector BAM (`T40 S1` tracks 1–40, `T40 S2` tracks 41–80), and multi-sector directory chains (`T40 S3..S39`, up to 296 files).
  - Wired into `compiler.py`, `release_packager.py` (shipping both `.d64` and `.d81`), `ftp_deploy.py`, and the IDE (`EXPORT .D81 [1581]` / `BUILD .D81 [1581]`).
- **Firmware 1.2.1 Per-Title `.cfg` Drive, SID & Cartridge Profiles (`title_config.py`)**:
  - Added `[Drive A Settings]` (`Drive`, `Drive Type` = `1541`/`1571`/`1581`, `Drive Bus ID`, optional ROM), `[Drive B Settings]`, `[Software IEC Settings]`, and `Custom Cartridge` alongside SID/video/REU/turbo settings.
  - Auto-selects `Drive Type=1581` for `.d81` exports, writes sibling `.cfg` files next to `.prg`/`.d64`/`.d81`/`.crt`, and loads `c64u_title.toml` / `c64u.toml` via stdlib `tomllib`.
- **Firmware 1.2.1 `pyftpdlib` Build-Output FTP Server (`ftp_server.py`, `cli.py`, `server.py`)**:
  - Upgraded `C64StudioFTPServer` with `list_build_artifacts()`, `set_root_dir()`, automatic root switching on IDE builds, CLI `c64u-studio serve-ftp`, and MCP tool `c64_ftp_server` (`start`/`stop`/`status`).
- **VICE 3.11 `asyncio` Binary Monitor Deploy Target & Hardware-Free CI (`vice_client.py`, `validation_report.py`, `.github/workflows/ci.yml`)**:
  - Implemented `AsyncViceMonitorClient` (VICE Binary Monitor Protocol v2 over `asyncio` streams, skipping unsolicited `0xFFFFFFFF` events) and sync `ViceDeployClient` plugged directly into `DeploymentValidator.validate_deployment()`, CLI `c64u-studio validate`, MCP `target="vice"`, and the IDE (`RUN VICE 3.11`).
  - Added GitHub Actions CI (`.github/workflows/ci.yml`) running the full hardware-free suite across Python 3.11, 3.12, and 3.13 (Ubuntu + Windows).
- **Python 3.11+ Modernization (`tomllib`, `httpx` Timeouts/Retries, `asyncio.TaskGroup`)**:
  - Raised minimum Python to `>=3.11`, added `tomllib` config loading in `env.py`, added granular `httpx.Timeout` + configurable retries + `AsyncC64UClient` in `client.py`, and added `pipeline.py` using `asyncio.TaskGroup` for parallel compile/preflight/packaging/deploy.
- **Test Suite Fixes (`302 passed, 2 skipped, 0 failed`)**:
  - Added comprehensive hardware-free tests (`tests/test_modern_121_vice_d81_pipeline.py`) and fixed 8 pre-existing stale test failures (`setup_bridge` → `setup_studio`, Help menu/title/language bar assertions, and `dodgeball_88.asm` scanner expectations).

---

## [0.3.8] — 2026-12-20 — Load Screen Showcase Controls, Porter ZX Sprite Auto-Finder & Intuitive Paint Palette

### Highlights & Fixes
- **Load Screen Studio Showcase Controls & Blank Canvas**:
  - Added 6 live-updating checkboxes for the showcase layout: **Made On C64U Studio** (top-left), **Commodore Logo** (top-center), **Made For U + C64 5-Color Bar** (top-right), **Bottom Prompt Text** (`PRESS ANY KEY OR FIRE TO START` with multi-color divider), **Title Shadow**, and **3D Title** extrusion — all rendered clash-free across Koala, Mixed Split, and Hi-Res.
  - Added a **Create a New Screen** button to start from a 100% blank black C64 canvas ready for pixel drawing or fresh overlays.
- **Porter / ZX Spectrum Sprite Auto-Finder & Compile-Safe Re-Inserter**:
  - Enhanced Sprite Studio's Auto-Find (`sprite_scanner.py`) to discover variable-size 1-bpp ZX Spectrum sprites in Porter-ported C64 projects — both decompiled/inlined `.byte ... // $XXXX` ASM (e.g., all 48 Jetpac sprites with 0 false positives) and `.import binary "game.image.bin"` projects.
  - Eliminated false-positive 64-byte C64 sprite hits on active VIC-II bitmap screens (`$2000-$3FFF` via `$D011`) and claimed ZX memory images.
  - Added compile-safe in-place re-insertion (`asm_zx_addr_dump` and `bin_zx_image` via `reinsert_binary_sprite_group()`) with header-byte verification, anchored address relocation, and exact file/PRG length preservation.
- **Intuitive Sprite Studio Paint Palette & 1×1-Pixel `Stacked Hi-Res` (`hires_stack`) Mode**:
  - Left-clicking any of the 16 C64 palette colors now selects a brush to paint or flood-fill individual pixels without recoloring existing pixels (right-clicking explicitly swaps the active slot's color).
  - Replaced `Active Color Slots` with **Colors Used in Sprite** featuring a dark **`Transparent (Erase)`** button and labeled C64 hardware register chips.
  - Added 1×1-pixel **Stacked Hi-Res (`hires_stack`, up to 4 independent colors via `$D027..$D02A`)** as the auto-upgrade target from `hires`, fixing the 2-pixel-wide painting issue when coloring 1px Hi-Res / Jetpac sprites, plus two-phase `flood_fill` and exact 2×1 hover cursor alignment for `overlay` multicolor slots.

---

## [0.3.7] — 2026-12-19 — Windows Deferred In-App Self-Updater & macOS Editor Deletion Fix

### Fixes
- **Windows In-App Auto-Updater (`[WinError 32]` Fix)**:
  - Updated `replace_executable_in_place()` (`updater.py`) and `UpdateDialog` (`update_dialog.py`) to detect locked running Windows onedir directories (`WinError 32`), stage the extracted release to `<install_dir>.new`, and launch a detached hidden post-exit swapper script that waits for Studio to exit, swaps the directories cleanly with automatic rollback, removes `.old`, and relaunches `C64U-Studio.exe`.
  - Also updated macOS in-app archive replacement to swap the complete `C64U-Studio.app` bundle cleanly.
- **macOS Editor Sample-Code Deletion, Focus Handoff & Native `Cmd` Shortcuts**:
  - Fixed `ModernCombobox._close_popup()` (`modernttk/widgets/inputs.py`) to restore parent key-window focus on macOS Cocoa/Aqua after closing the language dropdown popup, plus added `_focus_editor_after_switch()` in `action_select_language()`.
  - Added cross-platform Select All (`Cmd+A` / `Ctrl+A` selecting `"1.0"` to `"end-1c"`), explicit selection deletion on `<BackSpace>` and `<Delete>`, `Cmd+BackSpace` (delete to start of line), native macOS `Cmd+C/X/V/Z/Shift+Z/S/F/W/Q` shortcuts, and right-click **Select All** / **Clear Editor** items.
  - Updated `action_select_language()` to cleanly replace unmodified sample templates when switching between languages.

---

## [0.3.6] — 2026-12-19 — Batteries-Included 3-OS Toolchains, macOS Fixes & Rock-Solid C64U Networking

### Highlights & Fixes
- **Batteries-Included 3-OS Release Bundles (Zero Extra Installs Required)**:
  - Automated CI ([`.github/workflows/release.yml`](.github/workflows/release.yml)) now bundles **KickAssembler (`KickAss.jar`)**, a compact **`jlink` Java 21 JRE** (`tools/java/`), and the **native Oscar64 C/C++ compiler + C64 headers** (`tools/oscar64/`) directly inside all Windows, Linux, and macOS (`.app` / `.dmg`) releases, with symlink-safe staging in `build_exe.py`.
  - Upgraded `env.py`, `compiler.py`, and `install_c64u_studio.py` to discover bundled JREs, Homebrew keg-only OpenJDK (`/opt/homebrew/opt/openjdk/bin/java`), macOS JVMs, `/opt/homebrew/bin/cl65`, and native `oscar64`, plus automatic portable Adoptium Temurin 21 JRE fallback and `cc65` in macOS Homebrew prerequisites.
- **Reliable C64U Hardware Connections (Windows, Linux & macOS)**:
  - Hardened `C64UClient` (`client.py`) with direct-LAN `trust_env=False` (bypassing OS/VPN proxies), IPv4-first `HTTPTransport(local_address="0.0.0.0")` (eliminating IPv6 `AAAA` mDNS stalls), `Connection: close` (preventing C64U lwIP socket exhaustion), automatic transient retries, `/v1/info` → `/v1/version` → `/v1/about` fallbacks, plain-text HTTP 200 resilience, and clear HTTP `401`/`403` password diagnostics.
  - Raised `check_bridge_status()` timeout from `1.2 s` to `3.5 s`, eliminated duplicate startup pings, added a request sequence guard so stale timeouts never overwrite `ONLINE` status, and added `_mark_bridge_online()` on successful DMA runs.
- **macOS BASIC 80% Build Stall & Read-Only `.app` Bundle Fix**:
  - Fixed `OSError: Read-only file system` when compiling unsaved files from Finder-launched macOS `.app` bundles (`cwd == '/'`) by switching frozen macOS launches to `~/C64U-Studio`, resolving writable build output paths (`~/C64U-Studio/build/`), logging every BASIC build start, and guaranteeing `finish_progress()` runs on every error path.
- **macOS `agy` Auto-Installation & Terminal Authentication Fix**:
  - Sanitized PyInstaller `DYLD_*` / `PYTHONHOME` overrides and enriched macOS Finder `PATH` in `agy_cli.py`, added verified-TLS script download fallback + `xattr` quarantine removal + live Build Log/progress streaming during install.
  - Replaced broken macOS `osascript` quotes (which also hit TCC Automation blocks) with an executable `.command` launcher opened via `open -a Terminal`, launching `agy login` directly from **Auth Terminal**.
- **Streamlined IDE Action Toolbar**:
  - Replaced the wide 5-language pill bar (`ASM | C | PY | BAS | SID`) with a compact `StudioCombobox` dropdown and removed the redundant `ASM` toggle switch on the toolbar row.

---

## [0.3.5] — 2026-12-19 — Linux Editor Speedup, macOS SSL Bundle & Dark Mode Button Contrast

### Fixes & Performance
- **Linux IDE Typing Latency (176× Faster Per Keystroke)**:
  - Replaced synchronous full-file syntax re-highlighting, full gutter rebuilds, full label-rail scans, and full-buffer `<<Modified>>` syncs on every `<KeyRelease>` with a fast local-line (`cur_ln ± 1`) highlighter, instant navigation-key fast-path (`_NAV_KEYSYMS`), viewport-scoped highlighting for large files (`> 600` lines), incremental gutter line updates, debounced (`240 ms` / `280 ms`) deferred refreshes, and reduced idle animation polling (`250 ms`).
  - Measured typing latency on an 8,061-line 6502 assembly file dropped from `165.18 ms` to `0.94 ms` per keystroke (`0.004 ms` on navigation keys).
- **macOS Frozen Installer & Auto-Updater TLS/SSL Verification Fix**:
  - Added verified `SSLContext` (`CERT_REQUIRED`) discovery across `install_c64u_studio.py` and `c64u_studio/updater.py` resolving `SSL_CERT_FILE`, bundled PyInstaller `assets/cacert.pem` / `certifi`, OS CA stores (`/etc/ssl/cert.pem`, `/private/etc/ssl/cert.pem`), and the macOS System Root Keychain (`security find-certificate`), eliminating `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate` on macOS.
  - Updated `build_exe.py` and `.github/workflows/release.yml` (`--with certifi`) to bundle `cacert.pem` into all frozen Studio and Installer builds across Windows, Linux, and macOS.
- **macOS Dark Mode High-Contrast Buttons Across Installer & Studio**:
  - Replaced all raw `tk.Button` widgets (which macOS Aqua overrides with a light native capsule, making white text illegible in Dark Mode) with cross-platform `tk.Label`-backed `_CrossPlatformFlatButton` / `FlatColorButton` and ModernTtk `StudioButton` widgets across the standalone installer, completion dialogs, Load Screen Studio, Sprite Studio, and IDE tool windows.
  - Added native macOS font selection (`Helvetica Neue` / `Menlo`) and removed white Aqua focus borders on installer checkboxes and radiobuttons.

---

## [0.3.4] — 2026-12-19 — Milestone Release: 3-OS Native CI, Load Screen Studio, Dynamic Editor & Progress Engine

### Highlights
- **3-OS Automated Native Releases (Windows, Linux & macOS)** via [`.github/workflows/release.yml`](.github/workflows/release.yml):
  - Native PyInstaller builds on `windows-latest` (`x64`), `ubuntu-latest` (`x64`), and `macos-latest` (`arm64`) with unified `SHA256SUMS.txt` and automatic GitHub Release publishing on `v*` tags.
  - Self-contained macOS `C64U-Studio.app` bundle (`tools/`, `examples/`, `icons/`, `USER_MANUAL.md`, and `C64U-Studio-Setup` bundled inside `Contents/Resources/`), native `.dmg` drag-to-Applications image, and macOS `.app`-safe extraction in `install_c64u_studio.py`.
- **C64U Load Screen Studio (Major Upgrade)**:
  - Integrated **Retro Arcade Illustrator** (`image-generator` / Nano Banana) bridge alongside image import, clipboard paste, procedural retro backdrops, and lossless **Import of existing game screens** (`.kla`, `.koa`, `.art`, `loading_scene.py`, `.asm`).
  - **Optimal Per-Cell CIELAB Quantizer** with **Auto-Cleanup Clashes** (edge-fringe cleanup, optimal per-cell subset solving, cell-constrained dithering, stray pixel cleanup, and interactive `?` Clash Help).
  - **Mixed Raster Split Mode (`320×200` Hi-Res Text + `160×200` Koala Art)** with KickAssembler-verified VIC-II `$D016` raster-split IRQ `.asm` exporter.
  - **Refined 1980s Chrome Title & Text Lines**: Bespoke chamfered `_TITLE_FONT_8X10` display bitmap font with open inner counters, row-harmonized C64 chrome bands, 3D drop shadow, per-cell legalizer (0 title clashes), editable **`BUILT WITH C64U-STUDIO`** credit line above **`PRESS ANY KEY`**, and removal of the C64 logo overlay for full-width title real estate.
  - **Full Pixel Editor & Dynamic Monitor Scaling**: Starts maximized with an aspect-preserving (`16:10`) canvas that dynamically scales to fill large/ultrawide monitors (e.g., `1680×1050` on 3440×1440), pixel-aligned 1×–8× zoom & pan, exact single-pixel/brush hover cursor, draggable **Side-by-Side Source | C64** split slider, Pen/Erase/Line/Rect/Fill/Pick/Pan tools, 16-color C64 palette bar, and 40-step Undo/Redo.
  - **Auto-Detection**: Opening Load Screen Studio with a game loaded automatically detects and loads that game's Koala screen, plus a 1-click **Find Game Koala** button.
- **Sprite & Animation Studio Upgrades**:
  - **Game Koala Screen Auto-Detect**: Automatically detects the loaded game's `.kla` / `.art` / `loading_scene.py` screen on open and during scans, with 1-click **Load Game Koala** (directly into Sprite Studio's importer/canvas) and **Edit Full Screen** handoff to Load Screen Studio.
  - Unified **ModernTtk + vector icons** styling across both Sprite Studio and Load Screen Studio.
- **Live Animated Progress Bar for Lengthy Operations**:
  - Docked full-width ModernTtk progress bar strip right above the Studio status bar (hidden when idle) with determinate `%` + elapsed timer + live line-by-line streaming progress for `build.py`, KickAssembler, Oscar64/CC65, BASIC V2, SID compiles, C64U DMA upload & validation, and AI streaming, plus a dedicated footer progress bar in Load Screen Studio.
- **Global Target Hardware Switch (`C64 Ultimate` [Default] vs `Stock C64 (64KB / 1 MHz)`)**:
  - Clickable **`TARGET: C64U` / `TARGET: STOCK C64`** header pill, Settings modal segmented switcher, Command Palette toggle, persistent setting in `studio_settings.json`, AI prompt rule injection, and automatic `--check-1mhz` enforcement in `tools/build/build_tool.py` when Stock C64 is selected.
- **6502 ASM Optimizer Fixed-Address Safety Guard (`asm_advisor.py`)**:
  - Detects decompiled/disassembled PRG layouts and hardcoded immediate IRQ/NMI vectors (`$FFFA–$FFFF`, `$0314–$0319`) and automatically disables byte-shrinking auto-fixes (displaying a `FIXED_ADDRESS_LAYOUT` warning) so optimizing disassembled games can never shift downstream addresses and cause `BRK` crashes.
  - Fixed `.byte` data-block barriers, Z/N flag-owner lookahead across `sta`/`stx`/`sty`, and `,y` zero-page checks.
- **File Extension Completeness & Startup Cleanup**:
  - Added full support for `.bas`, `.pbas`, `.crt`, `.kla`, `.koa`, `.koala`, `.art`, `.hires`, `.cc`, `.cxx`, `.h`, `.vs`, `.lbl`, `.cfg` across file browsers, editor routing (opening `.kla`/`.art` launches Load Screen Studio), AI code-fence detection, monitor sync, and validation reports.
  - Cleaned up startup flow (`_init_startup_services`).

---

## [0.3.3] — 2026-12-19 — Modern-Only IDE & Initial Load Screen Studio

- Stripped legacy Retro IDE UI code and settings (~4,100 lines removed) for a single, clean, cohesive **ModernTtk** desktop interface throughout C64U Studio.
- Introduced **C64U Load Screen Studio** with Koala/Hi-Res conversion and AGY Retro Arcade Illustrator support.

---

## [0.3.1] — 2026-12-18 — OS-Registered Uninstaller, Completion Popups & Scoped AI

- Added full **Update / Overwrite vs. Uninstall** lifecycle in `install_c64u_studio.py` with Windows Uninstall Registry (`HKCU\...\Uninstall\C64U-Studio`) and Linux/macOS manifest registration.
- Compiled windowed (no console) standalone GUI installers with a Desktop shortcut checkbox (default ON) and high-res app/setup icons.
- Strictly scoped AI CLI prompts, sandbox working directories, and file access to the programs opened in C64U Studio.
- Added **8× high-res icon splash screen** (2-second hold, smooth dock animation into the top-left header, and sweeping metallic edge-shine animation).
- Added completion popup dialogs (`OK` button) on Build, Save, DMA Run, and AI completion.
- Fixed Python 3.14+/3.15 Linux multiprocessing fork-bomb OOM in frozen PyInstaller builds and bounded Oscar64 `make -j` jobs.

---

## [0.3.0] — 2026-12-18 — Bundled ModernTtk & Cross-Platform GUI Installer

- Vendored `ModernTtk` (including `_icon_atlas.bin`) directly inside `src/c64u_studio/_vendor/modernttk/` for zero-failure installs on fresh Linux (Fedora 45 / Ubuntu / Arch), Windows, and macOS machines.
- Added cross-platform Tkinter GUI to `install_c64u_studio.py` with existing-directory detection and ask-before-overwrite prompts.
