# Changelog

All notable changes to **C64U Studio** are documented in this file.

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
