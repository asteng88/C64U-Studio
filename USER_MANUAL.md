# C64U Studio — Complete User Manual

![C64U Studio by Station 88 Retro Splash Screen](screenshots/manual/01_splash_screen.png)

> **Version 0.3.4** · Multi-Language Commodore 64 Ultimate IDE, C64U Load Screen Studio, Native C64 Sprite & Animation Studio, 6502 Debugger & Optimizer, Game Dev Suite, and Antigravity/Claude AI Hardware Integration.

Welcome to **C64U Studio** — a modern, cross-platform desktop IDE (**Windows**, **Linux**, and **macOS**) for writing, debugging, optimizing, and deploying Commodore 64 software directly to physical **Commodore 64 Ultimate (C64U)** and **Ultimate 64** hardware over high-speed HTTP DMA and persistent FTP.

Built on a unified **ModernTtk** interface with crisp vector icons, every tool in C64U Studio follows one clear workflow:

```text
LOAD [F3]  ──▶  BUILD [F7]  ──▶  RUN ON C64U [F5]  (or Export .TAP / .D64 / .CRT / FTP)
```

---

## Table of Contents

1. [Getting Started & Launching](#1-getting-started--launching)
2. [Interface Tour & Progress Bar](#2-interface-tour--progress-bar)
3. [Studio Settings, Target Hardware & C64U Connection](#3-studio-settings-target-hardware--c64u-connection)
4. [Multi-Language Code Editor](#4-multi-language-code-editor)
5. [Building, Packaging & Media Export](#5-building-packaging--media-export)
6. [C64U Hardware Console, DMA, FTP & Monitor Sync](#6-c64u-hardware-console-dma-ftp--monitor-sync)
7. [6502 Step Debugger, Assembly Optimizer & Profilers](#7-6502-step-debugger-assembly-optimizer--profilers)
8. [Game Development Suite & Made For U(ltimate)](#8-game-development-suite--made-for-ultimate)
9. [C64 Sprite & Animation Studio](#9-c64-sprite--animation-studio)
10. [C64U Load Screen Studio (Koala / Hi-Res / Mixed Split)](#10-c64u-load-screen-studio-koala--hi-res--mixed-split)
11. [Reverse Decompiler (D64 / TAP / PRG / SID)](#11-reverse-decompiler-d64--tap--prg--sid)
12. [AI Pair Programming (Antigravity `agy` & Claude Code)](#12-ai-pair-programming-antigravity-agy--claude-code)
13. [GitHub Sync, Toolchain Updates & MCP Server](#13-github-sync-toolchain-updates--mcp-server)
14. [Complete Keyboard Shortcuts Reference](#14-complete-keyboard-shortcuts-reference)
15. [Troubleshooting & Build Error Feedback](#15-troubleshooting--build-error-feedback)

---

## 1. Getting Started & Launching

### Prerequisites
- **Python 3.10+** (installed automatically via `uv` or virtual environment during setup)
- **Java Runtime (JRE/JDK)** for **KickAssembler v5.x** (6502 Assembly)
- **Optional Compilers:** **Oscar64** or **CC65** for C/C++ development; **ACME** for alternative 6502 assembly
- **Optional Hardware:** A **Commodore 64 Ultimate (C64U)** or **Ultimate 64** connected to your local network (firmware **1.2.1+** recommended for per-title `.cfg` profiles, FTP storage, and the built-in Machine Code Monitor)
- **Optional AI CLI:** **Google Antigravity CLI (`agy`)** or **Claude Code CLI (`claude`)**

### First-Time Setup
For complete cross-platform installation instructions (**Windows, Fedora 45 / Linux, and macOS**) and the zero-dependency standalone installer, see **[SETUP_GUIDE.md](SETUP_GUIDE.md)**:

```bash
# Linux (Fedora 45, Ubuntu, Arch) & macOS — one-command standalone installer:
curl -fsSL https://raw.githubusercontent.com/asteng88/c64u-studio/main/install.sh | bash
```

```powershell
# Windows PowerShell — one-command standalone installer:
irm https://raw.githubusercontent.com/asteng88/c64u-studio/main/install.ps1 | iex
```

Or from a cloned repository:

```powershell
# Windows PowerShell
.\setup.ps1

# Or cross-platform standalone installer / Python wizard
python install_c64u_studio.py
python setup_studio.py
```

### Launching C64U Studio
- **Windows One-Click Launcher (Windowless):** Double-click `C64U-Studio.bat` (or legacy alias `C64-Studio.bat`).
- **Command Line:**

```bash
# Standard launch (with authentic Station 88 Retro boot splash screen)
c64u-studio

# Skip the startup splash screen
c64u-studio --no-boot

# Open a specific source, game manifest, or binary media file immediately
c64u-studio game_dev/Heliscape/heliscape.asm

# Override C64U hardware host, port, password, or AI provider at launch
c64u-studio --host 192.168.1.64 --port 80 --password mypass --ai-provider agy
```

> **Startup Splash:** On launch, C64U Studio displays an animated 8× high-resolution icon splash that holds briefly, glides smoothly into the top-left header corner, and finishes with a sweeping metallic edge-shine animation.

---

## 2. Interface Tour & Progress Bar

![C64U Studio v0.3.4 Modern IDE](screenshots/manual/02_modern_ide_asm_editor.png)

Built with **ModernTtk** (vendored directly inside the app so zero extra GUI packages are needed), C64U Studio provides a clean, distraction-free desktop IDE layout:

1. **Top Application Header & Floating Menus:**
   - **File**, **Build**, **C64U**, **Games**, and **Help** open crisp floating dropdown menus with icons and keyboard shortcuts.
   - **Commands (`Ctrl+Shift+P`)** launches the Spotlight Command Palette.
   - **Target Hardware Pill (`TARGET: C64U` / `TARGET: STOCK C64`):** Click anytime to toggle between **C64 Ultimate** (default — REU DMA, Turbo, Dual-SID, `.cfg` profiles) and **Stock C64** (strict 64 KB / 1 MHz / no REU compatibility).
   - **Live Status Pills** show C64U connection health (`C64U: ONLINE/CHECK`) and AI provider status (`AGY READY`), alongside the **Settings (`Ctrl+,`)** button.
2. **Collapsible Left Workspace Rail:**
   - **CODE:** `Editor`, `Build Log`, `AST View`
   - **HARDWARE & AI:** `C64U Console`, `AGY AI`, `Symbols`
   - **TOOLS:** `Sprite Studio`, `Load Screen`, `Commands`, `Settings`
   - Click `<` next to **Workspace** to collapse the sidebar into a slim icon rail for extra horizontal space.
3. **Consolidated Action Ribbon:**
   - Language switcher pill (`ASM`, `C`, `PY`, `BAS`, `SID`), quick `New` / `Open` / `Save` / `GitHub` actions, build target indicator (`OUT: .PRG`), `Build [F7]`, and `Send C64U [F5]`.
4. **Multi-Tab Code Editor & 6502 Label Outline:**
   - Open multiple files simultaneously in pill tabs, switch `Labels` on/off to show the clickable subroutine/address outline on the right, and jump directly to `Step Debug`, `Branches`, or `Optimize`.
5. **Live Animated Progress Bar & Completion Popups:**
   - Whenever a lengthy operation runs — compiling (`build.py`, KickAssembler, Oscar64/CC65, SID), headless Game Check, C64U DMA upload/validation, or AI generation — a full-width **ModernTtk Progress Bar** slides in above the status bar with live phase labels, determinate percentage, and elapsed time, then displays a clear completion popup (`OK`) when finished.
6. **Bottom AI Prompt Bar & Status Bar:**
   - Type any coding, debugging, or optimization prompt directly from the bottom bar (`Shift+F12` / `Alt+A`) without leaving your code.

### Spotlight Command Palette (`Ctrl+Shift+P`)

![Spotlight Command Palette](screenshots/manual/05_command_palette.png)

Press **`Ctrl+Shift+P`** (or click **Commands** in the top bar or sidebar) to search and execute any menu command, build target, tool window, hardware target switch, or theme toggle from the keyboard.

---

## 3. Studio Settings, Target Hardware & C64U Connection

Open **Settings** via **`Ctrl+,`**, **`Help → Settings`**, or the **Settings** button in the header/sidebar.

![Studio Settings Dialog](screenshots/manual/04_settings_modal.png)

### 1. Target Hardware & C64U Connection
- **Target Machine (`C64 Ultimate` [Default] vs `Stock C64`):** Choose whether you are developing for a **Commodore 64 Ultimate / U64** (REU DMA, Turbo, Dual-SID, per-title `.cfg`) or a **Stock C64** (strict 64 KB / 1 MHz / no REU — automatically enforces `--check-1mhz` during game builds and guides AI prompts accordingly).
- **IP Address / Host:** Enter your C64U's IP address (e.g., `192.168.1.64` or `172.16.2.64`) or mDNS hostname (`c64u.local`). Any accidental `http://` prefix or trailing `/` is cleaned automatically.
- **Port:** HTTP REST API port (default `80`).
- **Network Password:** Optional C64U network password (sent via the `X-Password` header). Click the eye icon to reveal/hide.
- **Test Connection:** Probes your C64U live before saving, reporting the detected hardware product and firmware version — and warning automatically if firmware is below **1.2.1**.
- Clicking **Apply & Save** updates the live hardware client immediately, refreshes C64U connection status, and persists your configuration to `studio_settings.json`.

### 2. Appearance & Theme
- **Theme Palette:** Choose from built-in ModernTtk palettes (`fluent_dark`, `fluent_light`, and additional themes).
- **Dark Mode:** Quick toggle between dark and light palettes.
- **Smooth Animations:** Toggle ModernTtk micro-animations on or off.

### 3. AI & Editor Preferences
- **Default AI Edit Mode:** Choose `auto` *(default)*, `accept-edits`, or `plan` for Antigravity / Claude CLI runs.
- **Auto-Apply Code:** Automatically writes generated code blocks from AI responses straight into the active editor.
- **Live CLI Sync:** Watches external terminal sessions (`agy` / `claude`) and mirrors file changes into the IDE live.
- **Send Editor Context:** Includes the currently loaded file and language context with every AI prompt.

---

## 4. Multi-Language Code Editor

C64U Studio supports **five Commodore 64 languages** in a unified multi-tab editor. Switch modes using the language pill bar (`ASM`, `C`, `PY`, `BAS`, `SID`) or create a starter template using `+ .ASM`, `+ .C`, `+ .PY`, `+ .BAS`, `+ .SID` (or `File → New File...`).

| Mode | Extensions | Compiler / Toolchain | Highlights |
| :--- | :--- | :--- | :--- |
| **6502 Assembly** | `.asm`, `.s` | **KickAssembler v5.x** (default) or **ACME** | Full opcode/register highlighting, clickable **6502 Labels** outline rail, Step Debugger, Branch Viewer, and 6502 Optimization Advisor |
| **C / C++** | `.c`, `.cpp`, `.h` | **Oscar64** (default) or **CC65** | Optimizing 6502 C compiler with hardware register highlighting, post-compile ASM inspection (`Ctrl+E`), and direct DMA run |
| **Python-to-6502** | `.py` | Built-in **AST Transpiler → KickAssembler** | Write bare-metal C64 loops using intrinsics (`wait_raster`, `border_color`, `poke`, `peek`, `sid_tone`, `print_str`, `clear_screen`), press `F6` to inspect generated commented 6502 ASM |
| **BASIC V2 / pBASIC** | `.bas`, `.pbas` | Built-in **BASIC Tokenizer & Preprocessor** | Classic numbered BASIC V2 or label-based **pBASIC** (`Build → pBASIC → BASIC V2`), plus automatic line renumbering (`Build → Renumber BASIC`) |
| **SID Music** | `.sid`, `.asm` | **KickAssembler + PSID v2 Packager** | Decompile existing `.sid` tunes to editable `.asm`, edit registers/tables, recompile with `F7`, and play directly on C64U hardware (`Ctrl+P`) |

### Essential Editor Productivity Tools
- **Multi-Tab Workspace:** Open several `.asm`, `.inc`, `.c`, or `build.py` files together; unsaved tabs show a dirty marker. Use `Ctrl+S` (`Shift+F1`) to save the active tab, `Ctrl+Shift+S` to **Save All Tabs**, and `Ctrl+W` to close the active tab.
- **Find / Symbol / Line Jump (`Ctrl+F`):** Search text, type a label name, or type `:120` to jump straight to line 120.
- **Smart Comment Toggle (`Ctrl+/`):** Comments/uncomments selected lines using the active language syntax (`//` in ASM/C, `#` in Python, `REM` in BASIC).
- **Toggle ASM View (`Ctrl+E`):** Quickly flip between your Python/C source and its generated 6502 assembly output.
- **6502 Labels Rail:** Toggle the **Labels** switch on the editor toolbar to list every `.label`, subroutine, and `* = $xxxx` segment; click any item to jump instantly.

---

## 5. Building, Packaging & Media Export

### The Core Workflow
1. **Load (`F3`):** Open any source file, `build.py` manifest, game asset definition, or binary image.
2. **Build (`F7`):** Saves changes and automatically runs the right build pipeline:
   - Single `.asm` → assembles with KickAssembler/ACME (or builds the whole game if a sibling `build.py` exists).
   - `.c` / `.cpp` → compiles with Oscar64/CC65.
   - `.py` → transpiles to 6502 ASM, then assembles.
   - `.bas` → tokenizes to a C64 BASIC `.prg`.
   - `build.py` → executes every multi-step asset + code build step and writes the final `.prg` + per-title `.cfg`.
3. **Run (`F5`):** Builds if needed and pushes the `.prg` over HTTP DMA directly into C64U RAM, executing immediately and recording a Deployment Validation Report.

### Build Output Targets & Cartridge Mastering

Open **`Build → Build Target...`** (or click the `OUT: .PRG` pill on the toolbar) to pick your distribution format:

![Build Output Target Selection](screenshots/manual/09_build_target_modal.png)

| Target | Shortcut | Description |
| :--- | :---: | :--- |
| **`.PRG`** | `F7` / `F5` | Standard C64 executable binary for instant DMA execution on C64U |
| **`.TAP`** | `Shift+F2` | Standard C64 cassette tape image |
| **`HYPER.TAP`** | `F12` | **HYPERLOAD** turbo cassette image with classic flashing VIC-II border loading stripes |
| **`.D64`** | `Shift+F9` | 35-track Commodore 1541 floppy disk image |
| **`.CRT` / `.CRT 64K`** | `Shift+F7` | Bootable **EasyFlash `.crt` cartridge** image (built with CRT headers + CHIP packets and optional **Bank 63 flash save sector** for persistent high scores) |
| **`ALL`** | Build Target Modal | Masters `.tap`, `Hyper.tap`, `.d64`, and `.crt` in one pass |
| **Package Release `.ZIP`** | `Build → Package ZIP` | Bundles binaries, per-title `.cfg`, and documentation into a distributable release archive |

### Automatic C64U Firmware 1.2.1 Per-Title `.cfg` Files
Whenever you build a game project, C64U Studio automatically generates a sibling `<game>.cfg` file alongside your `.prg` / `.d64` / `.crt` (modeled with Pydantic v2) capturing video standard (PAL/NTSC), UltiSID 6581/8580 routing, joystick port, CPU speed/turbo control, `[C64 and Cartridge Settings]` REU enable/size, and cartridge settings — ensuring titles like **Heliscape** and **Tornado** always boot with the right hardware configuration on C64U 1.2.1+.

---

## 6. C64U Hardware Console, DMA, FTP & Monitor Sync

Select **C64U Console** in the left Workspace sidebar (or `4:C64U` in Retro Mode) to control your physical Commodore 64 Ultimate directly.

![C64U Hardware Console](screenshots/manual/07_c64u_hardware_console.png)

### Fast Path (HTTP DMA) vs. Persistent Storage (FTP)
- **DMA Run PRG (`F5`) / DMA Load PRG (`Shift+F3`):** Instant volatile transfer into C64 RAM over HTTP Port 80 — ideal for rapid edit-compile-test loops.
- **Persistent FTP Deploy (`C64U → Deploy FTP`):** Uploads compiled `.prg`, `.d64`, `.crt`, and sibling `.cfg` files to your C64U's SD/USB storage (e.g., `/SD/c64u-studio`) via standard-library `ftplib` so your builds survive power cycles and resets.
- **Built-in LAN FTP Server (`C64U → FTP Server`):** Starts/stops a lightweight local FTP server (`pyftpdlib`) on your PC so the C64U's native firmware 1.2.1+ FTP client can pull builds straight from your workspace.

### Live Hardware Telemetry & Control
- **CPU Control:** `Soft Reset [F8]`, `Cold Reboot`, `Pause 6510 [Shift+F4]`, and `Resume 6510 [Shift+F5]`.
- **Direct Memory Peek / Poke:** Enter any hex address (e.g., `$D020` border color, `$D018` VIC memory pointer, `$0400` screen RAM) and byte value to inspect or patch live 6510 memory non-invasively.
- **Inspect Screen (`Shift+F6`):** Reads live `$0400–$07E7` Screen RAM and `$D800–$DBE7` Color RAM and renders a 40×25 PETSCII snapshot in the Build Log.
- **KERNAL Keyboard Injection:** Type BASIC commands (e.g., `PRINT "HELLO C64U"`) or keystrokes and inject them straight into the C64 keyboard buffer.
- **Play SID (`Ctrl+P`):** Uploads and plays the active `.sid` file directly on C64U's hardware SID/UltiSID chip.

### Deployment Validation Reports & C64U 1.2.1 Monitor Sync (`Shift+F11`)
Every `F5` run (or manual `Build → Valid Report [Shift+F11]`) captures:
- Compilation result, `.prg` byte size, and entry address
- C64U firmware version check (with upgrade warning if `< 1.2.1`)
- Live 40×25 Screen RAM snapshot, VIC-II/SID/Zero-Page register telemetry, and a **structural diff against the previous run**
- **C64U 1.2.1 Built-In Machine Code Monitor Hints:** Ready-to-type `d <entry>` / `m 0400 04FF` monitor commands and synced symbol/breakpoint scripts (`Sync .MON`).

---

## 7. 6502 Step Debugger, Assembly Optimizer & Profilers

C64U Studio includes professional 6502 analysis and cycle-level profiling tools accessible directly from the editor toolbar or the **Build** menu.

### Interactive 6502/6510 Step Debugger (`F9`)

![6502 Interactive Step Debugger](screenshots/manual/11_step_debugger.png)

- Click **Step Debug** on the editor toolbar or press **`F9`**.
- **Build & Load** compiles and loads your `.prg` + `.sym` symbol table into the cycle-accurate 6502 simulator.
- **Execution Controls:** `Run [F5]`, `Step Into [F11]`, `Step Over [F10]`, `Step Out [Shift+F11]`, `Run to Sel`, and `Reset`.
- **Live CPU State Banner:** Displays `PC`, `A`, `X`, `Y`, `SP`, processor flags (`NV-BDIZC`), cycle count (`CYC`), raster line (`LINE`), and frame (`FRM`).
- **Double-Click Breakpoints:** Double-click any disassembly line to toggle breakpoints.
- **Inspector Tabs:** Switch between **Memory** (with quick jumps for `ZP`, `Stack`, `Scr`, `Code`, `VIC`, `SID` plus live `Poke` patching), **Breakpoints**, **Stack & Trace**, and **C64 Screen**.
- **`Sync .MON`:** Exports breakpoints and symbols directly for the **C64U v1.2.1 Built-In Machine Code Monitor**.

### 6502 Assembly Optimization Advisor (`Ctrl+Shift+O`)

![6502 Assembly Optimization Advisor](screenshots/manual/10_asm_optimizer.png)

- Click **Optimize** on the editor toolbar or press **`Ctrl+Shift+O`**.
- Automatically scans your 6502 assembly across thousands of instructions and identifies:
  - **Redundant Immediate Loads** (`LDA #$00` when `A` already holds `#$00`)
  - **Redundant `CMP #$00`** after `LDA`/`LDX`/`LDY`
  - **Tail-Call Elimination** (`JSR sub` + `RTS` → `JMP sub`, saving 6 cycles & 1 byte)
  - **Countdown Loops** (`INX/CPX` → `DEX/BNE`)
  - **Zero-Page Promotion** candidates for frequently accessed variables
  - **Branch Page-Crossing Penalties** (`+1 cycle` warnings) and **Load-Then-Transfer** simplifications
- Filter by **All**, **Speed**, **Size**, **Warnings**, or **Auto-Fix**.
- Click any hint to inspect the **Before / Current Code** vs. **Suggested Optimization**, **Jump to Line**, **Apply Safe Fix**, or **Apply All Safe Fixes** in one click.
- **Fixed-Address / Disassembly Safety Guard:** When optimizing a decompiled PRG or a file containing hardcoded immediate IRQ/NMI vectors (`$FFFA–$FFFF`, `$0314–$0319`), the Optimizer automatically disables byte-shrinking auto-fixes and displays a `FIXED_ADDRESS_LAYOUT` warning so downstream addresses can never drift and cause `BRK` crashes.

### Visual Branch & Jump Viewer (`Ctrl+Shift+B`) & Scanline Cycle Budget Profiler
- **Branch Viewer (`Ctrl+Shift+B`):** Visualizes conditional branches and jump distances across your `.asm` file, flagging out-of-range (`±127 byte`) relative branch hazards before assembling.
- **Scanline Cycle Budget & Bad-Line Profiler:** Automatically analyzes `wait_raster` loops and raster-split routines against PAL (**63 cycles/line**, **23 cycles on bad lines**) and NTSC (**65 cycles/line**) budgets to prevent screen tearing and raster jitter.

---

## 8. Game Development Suite & Made For U(ltimate)

The **Games** menu provides three distinct starting points depending on what you want to create, plus a full suite of asset builders and hardware simulators.

### Choosing Your Starting Point

| Menu Entry | What It Does | Uses AI? | Target Hardware |
| :--- | :--- | :---: | :--- |
| **`New Game Project`** | Scaffolds a clean `game_dev/<name>/` folder with a starter `<name>.asm` and `build.py` manifest | No | Standard stock 1 MHz C64 |
| **`Made For U [NEW]`** | Scaffolds a **Made For U(ltimate)** project with runtime **1750 REU (`$DF00–$DF0A`) & Turbo detection**, per-title `TITLE_CONFIG` (`.cfg`), and `CHECK_1MHZ = True` validation | No | C64 Ultimate enhanced + guaranteed stock 1 MHz fallback |
| **`Create AI Sprite/Game`** | Opens the **AI Game Generation Studio** modal to generate sprites, SID audio, tile screens, or a playable arcade game directly into your editor from a plain-English prompt | Yes (`agy`/`claude`) | Customizable (`.asm`, `.c`, `.py`, `.sid`, `.def`) |

### AI Game Generation Studio (`Games → Create AI Sprite/Game`)

![AI Game Generation Studio](screenshots/manual/12_ai_game_generator.png)

1. Choose a preset category: **VIC-II Sprites (24×21 / Multicolor)**, **SID Sound Effects / Game Music (.SID)**, **Charset Tiles + Game Level Screen**, or **Playable C64 Arcade Game**.
2. Pick your output target (`asm`, `c`, `py`, `sid`, or `def`).
3. Describe the art, sound, or gameplay mechanics you want, then click **Generate with Antigravity**. Code streams live into the AI Console and auto-applies to the editor ready for `F5`.

### Asset Builders & Built-In Simulators (`Games` Menu)
- **Asset Generators** (each adds a buildable definition file and wires it into `build.py`):
  - `Create Sprite Bank` · `Create Tiles + Map` · `Create ISO Terrain` · `Create Title Screen` (Koala multicolor) · `Create SID Song` · `Create Level Tables` · `Create build.py`
- **Built-In Simulators & Verification:**
  - **`C64 Screen [SIM]` (`c64sim`):** Executes your compiled `.prg` in the cycle-exact simulator and displays a live VIC-II frame screenshot.
  - **`Game Check [SIM]`:** Runs a 300-frame automated stability check detecting `BRK` crashes, stack overflows, infinite hangs, and raster errors.
  - **`1 MHz Check [MFU]`:** Verifies that a **Made For U(ltimate)** game still runs cleanly at stock 1 MHz with REU disabled.
  - **`SID Profile [SIM]`:** Measures exact per-frame CPU raster cycles consumed by your SID music driver.

---

## 9. C64 Sprite & Animation Studio

Launch the native Python **C64 Sprite & Animation Studio** via **`Shift+F10`**, **`Games → Sprite Studio`**, or the **Sprite Studio** shortcut in the left Workspace sidebar. The window opens zoomed and ready for pixel-accurate VIC-II artwork.

![Native Python C64 Sprite & Animation Studio](screenshots/manual/06_sprite_studio.png)

### Drawing & VIC-II Hardware Modes
- **Modes:** Switch seamlessly between **C64 Hi-Res (24×21, 1 bpp, 2 colors)** and **C64 Multicolor (12×21 double-wide pixels, 2 bpp, 4 colors)** — 64 bytes per hardware sprite block (`63 data bytes + 1 padding byte`).
- **Tools:** `Pen (B)`, `Erase (E)`, `Fill (G)`, `Pick (I)`, `Line (L)`, `Rect (R)`, `Oval (O)`, plus `Mirror X`, `Mirror Y`, `Fill Shape`, `Grid`, and **Onion Skin** (ghost overlay of the previous animation frame).
- **Transforms & Cleanup:** Nudge arrows (`← ↑ ↓ →`), `Flip H`, `Flip V`, `Rot 90°`, `Center`, `Invert`, and **`Tidy`** (removes stray 1-pixel noise artifacts from imported or AI-generated art).
- **Pepto C64 16-Color Palette:** Click any of the 4 active color slots (`0: Trans/BG`, `1: MC1 $D025`, `2: Main $D027`, `3: MC2 $D026`) and pick from the authentic 16-color C64 hardware palette.
- **Starter Template:** Opens with the iconic **Commodore Chickenhead** multicolor sprite ready to edit or test.

### Importing & Tidying Existing Images (`Import` Tab or `Ctrl+V`)
1. Paste any image from your clipboard (`Ctrl+V`) or load a PNG/JPG/GIF/BMP from the **Import** tab.
2. C64U Studio automatically scales to 24×21 / 12×21 and maps faded or anti-aliased pixels to the **nearest authentic C64 palette colors** (with optional Bayer/Floyd-Steinberg dithering and alpha threshold controls).
3. Click **Tidy** or refine pixel-by-pixel with the drawing tools.

### Animation Timeline & AGY-Powered AI Generation (`Animate` Tab)
- **Frame Strip:** Add (`+ Frame`), `Duplicate`, `Delete`, step `<` / `>`, adjust `FPS`, and preview live at true C64 aspect ratio.
- **Procedural Motion Generator:** Instantly generate `hover_bob`, `thruster_flicker`, `walk_cycle`, `spin`, `pulse`, or `explosion` cycles from your current sprite.
- **Keyframe Tweening:** Insert smooth intermediate frames between adjacent keyframes.
- **AGY AI Sprite & Animation Generator:** Powered directly by C64U Studio's connected **Antigravity (`agy`)** engine:
  - Type a description (e.g., *"retro arcade robot walking cycle"* or *"smooth thruster flame and hover cycle"*).
  - Click **`New Sprite (AGY)`** to generate a brand-new VIC-II sprite from scratch, or **`Animate (AGY)`** to generate smooth follow-up animation frames directly from your current frame!

### Auto-Finding & Surgically Re-Inserting Game Sprites (`Game` Tab)
Edit sprites directly inside **any `.asm` source or decompiled C64 game** without breaking addresses or labels:
1. Open your game's `.asm` file in C64U Studio (for example, a decompiled `.prg` or a custom KickAssembler project).
2. Click **`Games → Find Game Sprites`** (or **`Find in Game`** inside Sprite Studio).
3. Sprite Studio scans the code for both standard `.byte` sprite definitions **and** decompiled/relocated VIC-II sprite blocks (automatically grouping multi-frame animation sequences!).
4. Pick any detected sprite or animation group to load all frames into the editor, make your pixel/color adjustments, and click **`Re-Insert Code`**.
5. C64U Studio surgically patches the exact sprite bytes back into your `.asm` file in-place (preserving exact byte offsets and labels so `F7` compiles cleanly with zero address drift).
6. Use **`Send to Editor`**, **`c64sim`** (instant simulator preview), or **`Run on C64U`** to test your edited sprites on real silicon right away.

### Auto-Detecting & Loading Your Game's Koala Screen
When a game project is loaded in C64U Studio, Sprite Studio automatically detects its Koala / Hi-Res load screen (`.kla`, `.koa`, `.art`, `loading_scene.py`, or bitmap `.asm`) inside the **Game Koala Screen (Auto-Detect)** card on the **Game** tab (and the **Import** tab):
- Click **`Load Koala (...)`** to decode the game's Koala screen straight into Sprite Studio's importer/canvas for slicing or sprite extraction.
- Click **`Edit Full Screen`** to open the exact `.kla` file losslessly at full `160×200` / `320×200` resolution inside **Load Screen Studio**.

---

## 10. C64U Load Screen Studio (Koala / Hi-Res / Mixed Split)

Launch **C64U Load Screen Studio** from the left Workspace sidebar (**Load Screen**), **`Games → Load Screen Studio`**, or simply open any `.kla` / `.koa` / `.art` file via `F3`. The window starts maximized with a dynamically scaling `16:10` canvas that fills your monitor.

![C64U Load Screen Studio](screenshots/manual/13_load_screen_studio.png)

### Artwork Sources & Game Screen Auto-Import
- **AGY Retro Arcade Illustrator (`Generate with AGY Illustrator`):** Invokes Antigravity's `image-generator` (Nano Banana) subagent to paint custom 1980s arcade box art tailored to your chosen art style.
- **Auto-Detect & Import Existing Game Screens:** Automatically detects and loads the open game's Koala screen on launch, or click **`Find Game Koala`** / **`Import .KLA / .ART...`** to losslessly import `.kla`, `.koa`, `.art`, `loading_scene.py`, or `.asm` bitmap viewers.
- **Image / Paste / Built-In Backdrops:** Load any PNG/JPG/WebP, paste from clipboard (`Ctrl+V`), or cycle procedural 1980s backdrops (`Synthwave Horizon`, `Deep Space Starfield`).

### 1980s Chrome Title, Text Lines & Optimal Clash-Free Conversion
- **Chrome Title & Text Lines:** Renders a razor-sharp chamfered arcade bitmap display font (`_TITLE_FONT_8X10`) with gleaming 1980s chrome styles (`Classic 80s Chrome`, `Cyber Neon`, `Fire Gold`, `Commodore Rainbow`) and zero-clash **`BUILT WITH C64U-STUDIO`** credit line above **`PRESS ANY KEY`**.
- **Three C64 Hardware Formats:**
  - **Koala `160×200` (`.kla`):** 10,003-byte multicolor bitmap (`BG` + 3 colors per 4×8 cell).
  - **Hi-Res `320×200` (`.art`):** 9,002-byte standard bitmap (2 colors per 8×8 cell).
  - **Mixed Split (`320px + Koala`):** Runs top title and bottom credit/prompt rows in crisp `320×200` Hi-Res while the middle artwork runs in full-color `160×200` Koala using a real VIC-II `$D016` raster-split IRQ.
- **Auto-Cleanup Clashes:** Solves the optimal per-cell CIELAB color subset, removes anti-aliased edge fringes, constrains dithering strictly inside cell limits, and provides a `?` Clash Help guide + **Clash Map** heatmap view.

### Draggable Side-by-Side Split Slider & Full Pixel Editor

![Side-by-Side Split Slider View](screenshots/manual/14_load_screen_split_view.png)

- **View Modes:** Switch between **`C64 Preview`**, **`Side-by-Side`** (drag the `◀▶` divider handle left/right to compare source artwork vs. quantized C64 output), and **`Clash Map`**.
- **Pixel-Aligned Zoom, Pan & Editing:** Zoom from `1×` to `8×` (mouse wheel or `+`/`-`), pan with Middle-Click or `Space+Drag`, hover to see the exact individual pixel/brush footprint and `(Px, Cell, Color)` readout, and edit directly with **`Pen (P)`**, **`Erase (E)`**, **`Line (L)`**, **`Rect (R)`**, **`Fill (F)`**, **`Pick (I / Right-Click)`**, 16-color C64 palette swatches, and 40-step **`Undo (Ctrl+Z)` / `Redo (Ctrl+Y)`** — with real-time hardware-legal repacking!
- **One-Click Deployment & Export:** **`Run on C64U (DMA)`**, **`Export .KLA / .ART`**, **`Add to Project`** (generates `loading_scene.py` and registers it in `build.py`), **`Send ASM to Editor`**, and **`Save PNG`**.

---

## 11. Reverse Decompiler (D64 / TAP / PRG / SID)

C64U Studio can reverse-decompile Commodore 64 binary media into clean, re-assemblable **KickAssembler v5.x** source code:

1. Press **`F3`** (`File → Load File`) and choose any **`.prg`**, **`.d64`**, **`.tap`**, or **`.sid`** file.
2. For multi-stage `.d64` disks and `.tap` cassettes, C64U Studio inspects all stages and lets you choose to decompile the **Loader**, the **Main Game**, or **Both**.
3. The decompiler generates richly commented 6502 assembly with:
   - Automatic annotations for **VIC-II (`$D000–$D02E`)**, **SID (`$D400–$D418`)**, **CIA (`$DC00/$DD00`)**, and **KERNAL ROM** routines.
   - Exact origin alignment (`:BasicUpstart2` + `* = $080d`) so the decompiled code re-assembles cleanly with `F7` and passes 300-frame `Game Check` with zero label drift.
   - Full compatibility with **Find Game Sprites** (`Shift+F10`) so you can visually edit sprites inside decompiled binaries and re-insert them cleanly.

---

## 12. AI Pair Programming (Antigravity `agy` & Claude Code)

Open **AGY AI** from the left Workspace rail (or press **`Shift+F12` / `Alt+A`**) to collaborate directly with **Google Antigravity (`agy`)** or **Claude Code (`claude`)** inside the IDE.

![AGY AI Console](screenshots/manual/08_agy_ai_console.png)

### Guided Setup & MCP Linking (`Ctrl+K`)
- Click **Setup** (or `Help → AGY CLI Setup [Ctrl+K]`) to check installation status for both `agy` and `claude`.
- Supports **1-click Auto-Download & Install**, authentication guidance, **Check for Updates & Refresh Available Models** (automatically populating newly released models into the dropdown), and **1-click `c64u-studio` MCP Server Registration** (`agy mcp add`).

### Console Controls & Workflow
- **CLI:** Switch between **Antigravity (`agy`)** and **Claude Code (`claude`)**.
- **TARGET:** Choose `asm`, `c`, `py`, or `def` so prompts include tailored C64 hardware guidance.
- **MODE:** Defaults to **`auto`** (with `accept-edits` and `plan` options).
- **MODEL & EFFORT:** Selecting a model automatically synchronizes the **EFFORT** tier so model and effort always stay aligned (e.g., selecting a High-tier model locks Effort to `high`).
- **Toggles:** `EDITOR CTX` (send current editor code), `CONTINUE (-c)` (continue previous thread), `AUTO-APPLY` (write returned code directly into your editor), and `LIVE CLI SYNC` (mirror external terminal edits).
- **Bottom Action Buttons:** `Apply Last Code to Editor` and `Apply & DMA Run [F5]` let you deploy AI-written code to real C64U hardware in a single click.
- **Compile-Error Auto-Fix Modal:** Whenever an `F7` or `F5` build fails, C64U Studio offers a 1-click **Auto-Fix with AI** button that sends the exact compiler error and source context to your active AI provider.
- **Strict IDE-Workspace Scope:** AI prompts and CLI executions are scoped strictly to the files and game folder currently open in C64U Studio, preventing the AI from wandering into unrelated directories on your computer.

---

## 13. GitHub Sync, Toolchain Updates & MCP Server

### GitHub Upload & Sync Assistant (`Ctrl+Shift+G`)
Open **`File → GitHub Upload [Ctrl+Shift+G]`** (or click **GitHub** on the toolbar) to inspect git status, stage game files, write commit messages, and push your C64 projects straight to GitHub without leaving the IDE.

> **Program-Only Protection:** GitHub Sync is scoped strictly to the **C64 programs and games you create** — it automatically protects C64U Studio's own installation folder and repository. Even when a game lives inside `game_dev/<your_game>/`, C64U Studio ignores its own enclosing `.git` repository and lets you initialize a clean, standalone Git repository dedicated solely to your program.

### KickAssembler Version Check (`Help → KickAss Ver`)
Checks your bundled `tools/kickassembler/KickAss.jar` against upstream releases and provides a 1-click updater.

### Headless MCP Server (`c64u-mcp`)
When linked via `Ctrl+K`, AI agents can drive your physical C64U directly using all 18 registered Model Context Protocol tools:

| Category | MCP Tools |
| :--- | :--- |
| **Build & Execution** | `c64_build_and_run`, `c64_run_binary`, `c64_build_crt`, `c64_package_release` |
| **Persistent Storage** | `c64_ftp_deploy` |
| **SID Audio** | `c64_play_sid`, `c64_compile_sid` |
| **Hardware Inspection & Control** | `c64_status`, `c64_inspect_screen`, `c64_read_memory`, `c64_write_memory`, `c64_control`, `c64_send_keys` |
| **Profiling, Monitor & Soak Tests** | `c64_list_symbols`, `c64_raster_profile`, `c64_monitor_sync`, `c64_start_soak_test`, `c64_job_status` |

---

## 14. Complete Keyboard Shortcuts Reference

### Core Workflow & File Management
| Shortcut | Action |
| :--- | :--- |
| **`F3`** | Open File / Disk Browser (`LOAD "$",8`) |
| **`Ctrl+N`** | New 6502 KickAssembler (`.asm`) Starter Template |
| **`Ctrl+S`** / **`Shift+F1`** | Save Active Editor Tab |
| **`Ctrl+Shift+S`** | Save All Open Tabs |
| **`Ctrl+W`** | Close Active Editor Tab |
| **`Ctrl+Shift+G`** | Open GitHub Upload & Sync Assistant |
| **`F7`** | **Build** (KickAss / Oscar64 / Python-to-6502 / BASIC / `build.py` / SID) |
| **`F5`** | **Build + Instant DMA Run on C64U** (with Validation Report) |
| **`F6`** | Transpile Python / C → 6502 Assembly |

### Media Export & Packaging
| Shortcut | Action |
| :--- | :--- |
| **`Shift+F2`** | Export Standard Cassette (`.tap`) |
| **`F12`** | Export **HYPERLOAD** Turbo Cassette (`Hyper.tap`) |
| **`Shift+F9`** | Export 1541 Floppy Disk (`.d64`) |
| **`Shift+F7`** | Export **EasyFlash Cartridge (`.crt`)** |

### Editor, Debugging & Analysis
| Shortcut | Action |
| :--- | :--- |
| **`Ctrl+F`** | Find Text, Symbol, or `:line` Jump |
| **`Ctrl+/`** | Toggle Line Comments |
| **`Ctrl+E`** | Toggle Generated 6502 ASM Focus View |
| **`F9`** | Open **6502/6510 Interactive Step Debugger** |
| **`Ctrl+Shift+B`** | Open **Branch & Jump Distance Viewer** |
| **`Ctrl+Shift+O`** | Open **6502 Assembly Optimization Advisor** |
| **`Shift+F10`** | Launch **Native Python C64 Sprite & Animation Studio** |
| **`Shift+F11`** | Capture **Deployment Validation Report & Diff** |

### C64U Hardware Control
| Shortcut | Action |
| :--- | :--- |
| **`F4`** | Ping / Verify C64U Network Connection & Firmware |
| **`Shift+F3`** | DMA Load `.prg` into C64 RAM without executing |
| **`Shift+F4`** / **`Shift+F5`** | Pause / Resume MOS 6510 CPU |
| **`Shift+F6`** | Capture Live C64 Screen Dump (`$0400` + `$D800`) |
| **`F8`** | Soft Reset C64U Machine |
| **`Ctrl+P`** | Upload & Play `.sid` on C64U Hardware SID |

### Navigation, AI & Help
| Shortcut | Action |
| :--- | :--- |
| **`Ctrl+Shift+P`** | Open Spotlight **Command Palette** (Modern Mode) |
| **`Ctrl+,`** | Open **Studio Settings** |
| **`Shift+F12`** / **`Alt+A`** | Focus **AI Prompt Bar** & `AGY AI` Console |
| **`Ctrl+K`** | Open **Antigravity / Claude CLI Setup & MCP Wizard** |
| **`F1`** | Quick Reference Guide & Font Credits |
| **`F2`** | Built-In C64 Code Presets |
| **`F10`** / **`Alt+F/B/C/G/H`** | Open On-Screen Menu Deck (Keyboard Navigation) |
| **`F11`** | Toggle Borderless Fullscreen Mode |
| **`Shift+F8`** / **`Ctrl+Q`** | Quit C64U Studio |

---

## 15. Troubleshooting & Build Error Feedback

- **Automatic Build Error Log (`BUILD_ERRORS.md`):** Every time a compile, assembly, or build error occurs, C64U Studio automatically appends a structured entry (timestamp, file, language, error snippet, and context) to [`BUILD_ERRORS.md`](BUILD_ERRORS.md) in the workspace root so recurring issues can be reviewed and fed back into improving your code and C64U Studio itself.
- **C64U Unreachable:** Open **Settings (`Ctrl+,`)**, verify your C64U's IP address and network password (if enabled in the Ultimate menu under *Network Services*), and click **Test Connection**. Ensure your PC and C64U are on the same LAN/subnet.
- **Firmware Below 1.2.1:** DMA execution (`F5`) still works on older firmware, but upgrading your C64U to **1.2.1+** unlocks per-title `.cfg` profiles, built-in FTP client/server support, and the native Machine Code Monitor.
- **AI Models Missing After CLI Upgrade:** Press **`Ctrl+K`** and click **Check for Updates / Refresh Models** to immediately repopulate the model selector with newly available models.

---

*C64U Studio · Built by Station 88 Retro · Open this manual anytime inside the app via **Help → User Manual**.*
