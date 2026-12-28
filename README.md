# C64U Studio

[![Release: v0.3.10](https://img.shields.io/badge/Release-v0.3.10-blue.svg)](https://github.com/asteng88/C64U-Studio/releases/tag/v0.3.10)
[![Build & Release (3-OS)](https://github.com/asteng88/C64U-Studio/actions/workflows/release.yml/badge.svg)](https://github.com/asteng88/C64U-Studio/actions/workflows/release.yml)
[![Platforms: Windows | Linux | macOS](https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux%20%7C%20macOS-informational.svg)](https://github.com/asteng88/C64U-Studio/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11%2B-brightgreen.svg)](https://www.python.org/)
[![Model Context Protocol](https://img.shields.io/badge/MCP-Enabled-purple.svg)](https://modelcontextprotocol.io/)
[![Hardware: Commodore 64 Ultimate](https://img.shields.io/badge/Hardware-C64U%20%2F%20Ultimate%2064-red.svg)](https://1541u-documentation.readthedocs.io/)

A modern, cross-platform **Commodore 64 Ultimate Multi-Language IDE (`C64U Studio`)**, complete 8-bit **Game Development, Sprite & Load Screen Suite**, and **MCP Hardware Integration** connecting **[Google Antigravity](https://antigravity.google/docs/mcp)** (`agy` CLI) and **Claude Code** (`claude` CLI) directly to physical **Commodore 64 Ultimate (C64U)** and **Ultimate 64** hardware over sub-second HTTP DMA and persistent FTP.

> **Code in 6502 Assembly, C/C++ (Oscar64/CC65), Python-to-6502, BASIC V2 / pBASIC, or SID — design VIC-II sprites and Koala/Hi-Res loading screens — and deploy via sub-second DMA (`F5`) or persistent FTP (`DEPLOY FTP`) to real C64U silicon.**

📖 **[Complete Illustrated User Manual (`USER_MANUAL.md`)](USER_MANUAL.md)** · 🛠️ **[Cross-Platform Setup Guide (`SETUP_GUIDE.md`)](SETUP_GUIDE.md)** · 📝 **[Full Changelog (`CHANGELOG.md`)](CHANGELOG.md)**

![C64U Studio v0.3.4 Modern IDE with Live Build Progress Bar](screenshots/manual/02_modern_ide_asm_editor.png)

---

## 🆕 What's New in v0.3.4 (Milestone Release)

* **🌍 Automated 3-OS Native Builds (Windows, Linux & macOS)**:
  * GitHub Actions matrix ([`.github/workflows/release.yml`](.github/workflows/release.yml)) natively compiles and verifies **Windows x64** (`.zip` + `.exe` GUI installer), **Linux x64** (`.tar.gz` + standalone GUI installer), and **macOS arm64** (self-contained `C64U-Studio.app` `.zip`, drag-to-Applications `.dmg`, and GUI installer) with unified `SHA256SUMS.txt` checksums.
* **🎨 C64U Load Screen Studio (AI Illustrator, Koala Importer & Dynamic Pixel Editor)**:
  * **Retro Arcade Illustrator Bridge**: Generate bespoke 1980s arcade box art via Antigravity's built-in `image-generator` (Nano Banana), import any image or clipboard paste, or losslessly import existing game screens (`.kla`, `.koa`, `.art`, `loading_scene.py`, `.asm`) — with **auto-detection** when a game is open in the Studio.
  * **Optimal Per-Cell CIELAB Solver & Auto-Cleanup Clashes**: Eliminates VIC-II attribute clashes automatically across **Koala Multicolor (`160×200`, `.kla`)**, **Hi-Res (`320×200`, `.art`)**, and **Mixed Raster Split (`320×200` Hi-Res title/credit/prompt + `160×200` Koala art)** with a real KickAssembler VIC-II `$D016` raster-split IRQ viewer.
  * **Razor-Sharp 1980s Chrome Title & Text Lines**: Chamfered arcade bitmap display font (`_TITLE_FONT_8X10`) with wide open counters, row-harmonized C64 chrome bands, 3D drop shadow, zero-clash per-cell legalizer, and crisp **`BUILT WITH C64U-STUDIO`** + **`PRESS ANY KEY`** lines.
  * **Dynamic Full-Monitor Canvas & Pixel Editor**: Starts maximized, dynamically scales the `16:10` canvas to fill your monitor, and includes a draggable **Side-by-Side Source | C64** split slider, pixel-aligned 1×–8× zoom & pan, exact single-pixel/brush hover cursor, Pen/Erase/Line/Rect/Fill/Pick/Pan tools, 16-color C64 palette strip, and 40-step Undo/Redo.
* **👾 Sprite & Animation Studio + Game Koala Auto-Detect**:
  * Unified ModernTtk + vector-icon interface; auto-detects both multi-frame game sprites (for surgical in-place code re-insertion) and the loaded game's **Koala load screen** for 1-click loading into Sprite Studio or full-screen editing in Load Screen Studio.
* **📊 Live Animated Progress Bar**:
  * Full-width ModernTtk progress bar strip right above the status bar with live streaming build steps (`build.py`, KickAssembler, Oscar64/CC65, BASIC V2, SID compiles, headless Game Check, C64U DMA upload/validation, and AI streaming) plus a dedicated footer progress bar in Load Screen Studio.
* **🎛️ Global Target Hardware Switch (`C64 Ultimate` [Default] vs `Stock C64`)**:
  * Toggle directly from the header pill (`TARGET: C64U` / `TARGET: STOCK C64`), **Settings (`Ctrl+,`)**, or the **Command Palette (`Ctrl+Shift+P`)** — automatically tailoring AI prompts and enforcing `--check-1mhz` stock compatibility during builds.
* **🛡️ Fixed-Address Safety Guard in 6502 ASM Optimizer**:
  * Automatically detects decompiled/disassembled PRGs and hardcoded immediate IRQ/NMI vectors (`$FFFA–$FFFF`, `$0314–$0319`) and disables byte-shrinking auto-fixes so optimizing disassembled games can never shift addresses and cause `BRK` crashes.
* **🧰 Streamlined ModernTtk IDE & Cross-Platform GUI Installer/Uninstaller**:
  * Clean ModernTtk-only workspace with vendored `ModernTtk` (zero dependency issues on fresh Fedora 45 / Linux / Windows / macOS installs), animated 8× high-res icon splash with sweeping edge-shine, IDE-scoped AI workspace protection, completion popups, and OS-registered Update / Uninstall support.

---

## 📸 C64U Studio v0.3.4 Gallery

| C64U Load Screen Studio (Mixed Split — 0 Clashes) | Draggable Side-by-Side Source vs. C64 Split View |
| :---: | :---: |
| ![Load Screen Studio](screenshots/manual/13_load_screen_studio.png) | ![Side-by-Side Split View](screenshots/manual/14_load_screen_split_view.png) |
| **C64 Sprite & Animation Studio (w/ Game Koala Auto-Detect)** | **Studio Settings (Target Hardware & C64U Connection)** |
| ![Sprite Studio](screenshots/manual/06_sprite_studio.png) | ![Studio Settings](screenshots/manual/04_settings_modal.png) |
| **C64U Hardware DMA, FTP & Monitor Console** | **Cross-Platform Native GUI Installer & Uninstaller** |
| ![C64U Hardware Console](screenshots/manual/07_c64u_hardware_console.png) | ![Standalone GUI Installer](screenshots/manual/15_installer_gui.png) |

---

## 🚀 Quick Start & Download

### Option 1: Prebuilt Native Installers & Bundles (Recommended)
Download the latest **v0.3.4** release for **Windows**, **Linux**, or **macOS** from **[GitHub Releases](https://github.com/asteng88/C64U-Studio/releases/latest)**:

| Platform | Standalone Bundle | GUI Installer / Uninstaller |
| :--- | :--- | :--- |
| **Windows (x64)** | `C64U-Studio-v0.3.4-windows-x64.zip` | `C64U-Studio-Installer-v0.3.4-windows-x64.exe` |
| **Linux (x64)** | `C64U-Studio-v0.3.4-linux-x64.tar.gz` | `C64U-Studio-Installer-v0.3.4-linux-x64` |
| **macOS (Apple Silicon)** | `C64U-Studio-v0.3.4-macos-arm64.dmg` / `.zip` | `C64U-Studio-Installer-v0.3.4-macos-arm64.zip` |

### Option 2: One-Command Installer Script
```bash
# Linux (Fedora 45, Ubuntu/Debian, Arch, openSUSE) & macOS:
curl -fsSL https://raw.githubusercontent.com/asteng88/c64u-studio/main/install.sh | bash
```
```powershell
# Windows PowerShell:
irm https://raw.githubusercontent.com/asteng88/c64u-studio/main/install.ps1 | iex
```

### Option 3: Run From Source
```bash
git clone https://github.com/asteng88/C64U-Studio.git
cd C64U-Studio
uv sync
uv run c64u-studio
```

---

## 🔄 Closed-Loop AI + Hardware Architecture

```text
┌──────────────────────────┐    agy / claude     ┌──────────────────────────────┐
│ Google Antigravity / AI  │ ──────────────────▶ │ C64U Studio IDE (ModernTtk)  │
│ Prompt Bar • MCP • CLI   │ ◀────────────────── │ • KickAss / ACME (6502 ASM)  │
└──────────────────────────┘  Validation Report  │ • Oscar64 / CC65 (C / C++)   │
                              + Screen/RAM Diff  │ • Python-to-6502 & BASIC V2  │
                                                 │ • Load Screen & Sprite Tools │
                                                 └──────────────┬───────────────┘
                                                                │ HTTP DMA (F5) / FTP Deploy
                                                                ▼
                                                 ┌──────────────────────────────┐
                                                 │ Physical C64 Ultimate (C64U) │
                                                 │ MOS 6510 • VIC-II • SID • REU│
                                                 └──────────────────────────────┘
```

---

## 🧭 Core Workflow & Key Shortcuts

Every project follows one unified sequence: **Load (`F3`) → Build (`F7`) → Run on C64U (`F5`)** (or export `.tap`, **HYPERLOAD** `F12`, `.d64`, EasyFlash `.crt`, or persistent **FTP Deploy**).

| Shortcut | Action |
| :--- | :--- |
| **`F3`** | Open File / Disk Browser (`.asm`, `.c`, `.py`, `.bas`, `.pbas`, `.kla`, `.art`, `.sid`, `.prg`, `.d64`, `.tap`, `.crt`, `build.py`) |
| **`F7`** | **Build** (with live ModernTtk progress bar & auto-`.cfg` generation) |
| **`F5`** | **Build + Instant DMA Run on C64U** (with Deployment Validation Report) |
| **`F9`** | **6502/6510 Interactive Step Debugger** (with C64U 1.2.1 `.MON` Sync) |
| **`Ctrl+Shift+O`** | **6502 Assembly Optimization Advisor** (with fixed-address safety guard) |
| **`Ctrl+Shift+B`** | **Visual Branch & Jump Distance Viewer** |
| **`Shift+F10`** | **C64 Sprite & Animation Studio** (w/ Game Sprite & Koala Auto-Detect) |
| **`Shift+F12` / `Alt+A`** | Focus **AI Prompt Bar** (Antigravity `agy` / Claude Code `claude`) |
| **`Ctrl+K`** | **AI CLI Setup, Model Refresh & 1-Click MCP Linker** |
| **`Ctrl+Shift+P`** | **Spotlight Command Palette** |
| **`Ctrl+,`** | **Studio Settings** (Target Hardware C64U/Stock C64, IP/Password, Themes) |
| **`F12` / `Shift+F7` / `Shift+F9`** | Export **HYPERLOAD `.tap`** / **EasyFlash `.crt`** / **1541 `.d64`** |

---

## 🚁 Featured Showcases

* **[`game_dev/Heliscape/`](game_dev/Heliscape/)**: 255-level side-scrolling tactical helicopter rescue game with 4-band raster parallax scrolling, mid-screen hardware sprite multiplexing, and 3-voice SID tracker music.
* **[`game_dev/ironfront/`](game_dev/ironfront/)**: Real-time C64 tactical strategy showcase built with the studio's sprite, Koala loading screen, tileset, and SID pipelines.
* **[`game_dev/tornado/`](game_dev/tornado/)**: Fast-action C64 game configured with C64U 1.2.1 per-title `.cfg` profiles and Koala loading screen assets.

---

## 🤖 Configuring MCP with Google Antigravity

Click **Link C64U MCP** inside **AI CLI Setup (`Ctrl+K`)** for 1-click registration, or add `c64u-studio` to your MCP config:

```json
{
  "mcpServers": {
    "c64u-studio": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/C64U-Studio", "c64u-studio", "mcp"],
      "env": {
        "C64U_HOST": "192.168.1.64",
        "KICKASS_JAR": "tools/kickassembler/KickAss.jar"
      }
    }
  }
}
```

---

## 🙏 Credits & Attribution

* **Commodore 64 Bitmap Font (`PetMe64.ttf`)**: Created by **Kreative Korporation / Kreative Software** (Rebecca G. Bettencourt) — <https://www.kreativekorp.com/software/fonts/c64/> — distributed under the **Kreative Software Relay Fonts Free Use License v1.2f** ([`LICENSE-Kreative-FreeUse-1.2f.txt`](src/c64u_studio/assets/fonts/LICENSE-Kreative-FreeUse-1.2f.txt)).
* **Hardware & Compiler Ecosystem**: **Gideon Zweijtzer** (Ultimate-II+ / Ultimate 64 / C64U), **Mads Nielsen** (KickAssembler), **DrMortalWombat** (Oscar64 C/C++ Compiler), **Marco Baye** (ACME), and the **CC65** team.

---

## 📜 License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for details.

<!-- ezinstall:start -->
## Install

**Linux & macOS:**
```sh
curl -fsSL https://raw.githubusercontent.com/asteng88/C64U-Studio/main/install.sh | sh
```

**Windows (PowerShell):**
```powershell
irm https://raw.githubusercontent.com/asteng88/C64U-Studio/main/install.ps1 | iex
```

### Uninstall

- **Windows:** Settings › Apps › Installed apps › **c64u-studio**, or:
  ```powershell
  $env:C64U_STUDIO_UNINSTALL = '1'; irm https://raw.githubusercontent.com/asteng88/C64U-Studio/main/install.ps1 | iex
  ```
- **Linux & macOS:**
  ```sh
  curl -fsSL https://raw.githubusercontent.com/asteng88/C64U-Studio/main/install.sh | sh -s -- --uninstall
  ```
<!-- ezinstall:end -->
