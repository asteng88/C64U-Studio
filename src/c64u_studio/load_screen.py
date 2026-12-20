"""
Commodore 64 Load Screen Generator, 1980s Chrome/Commodore Compositor,
Optimal Per-Cell CIELAB Quantizer with Auto-Cleanup Clashes, Mixed Hi-Res/Koala
Raster-Split Engine, and AGY Retro Arcade Illustrator Bridge.

Capabilities:
  1. Generate bespoke 1980s arcade / C64 box-art illustrations via Antigravity's
     built-in `image-generator` (Nano Banana) subagent ("Retro Arcade Illustrator"),
     or import/paste any PNG/JPG/BMP/WebP image, or synthesize instant retro backdrops.
  2. Composite a mathematically exact Commodore "Chicken-Lips" logo, gleaming
     1980s cell-harmonized metallic chrome game title, and pixel-crisp C64 bitmap
     subtitle text (zero anti-aliasing blur, zero overlap, zero attribute clashes).
  3. Quantize into genuine Commodore 64 hardware bitmaps using optimal per-cell
     CIELAB palette solving, cell-constrained dithering, and automatic attribute-
     clash cleanup:
       - Koala Painter Multicolor (160x200, 10,003-byte `.kla`, 3 cell colors + BG)
       - Standard Hi-Res Bitmap   (320x200, 9,002-byte `.art`, 2 colors per 8x8 cell)
       - Mixed Raster Split       (320x200 Hi-Res title/logo/text + 160x200 Koala art)
  4. Export `.kla` / `.art`, standalone KickAssembler `.asm` viewer (including real
     VIC-II `$D016` raster-split IRQ for Mixed mode), preview PNGs, and
     `loading_scene.py` definitions compatible with `tools/bitmap/koala_tool.py`.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .agy_cli import AgyCliConnector, AgyPromptResult
from .sprite_import import rgb_to_lab

# Authentic Pepto / Colodore C64 16-color palette (matching tools/bitmap/koala_tool.py)
C64_PALETTE_HEX: Tuple[str, ...] = (
    "#000000",  # 0  Black
    "#FFFFFF",  # 1  White
    "#68372B",  # 2  Red
    "#70A4B2",  # 3  Cyan
    "#6F3D86",  # 4  Purple
    "#588D43",  # 5  Green
    "#352879",  # 6  Blue
    "#B8C76F",  # 7  Yellow
    "#6F4F25",  # 8  Orange
    "#433900",  # 9  Brown
    "#9A6759",  # 10 Light Red
    "#444444",  # 11 Dark Grey
    "#6C6C6C",  # 12 Grey
    "#9AD284",  # 13 Light Green
    "#6C5EB5",  # 14 Light Blue
    "#959595",  # 15 Light Grey
)

C64_COLOR_NAMES: Tuple[str, ...] = (
    "Black", "White", "Red", "Cyan", "Purple", "Green", "Blue", "Yellow",
    "Orange", "Brown", "Lt Red", "Dk Grey", "Grey", "Lt Green", "Lt Blue", "Lt Grey",
)

C64_PALETTE_RGB: Tuple[Tuple[int, int, int], ...] = tuple(
    (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)) for h in C64_PALETTE_HEX
)

C64_PALETTE_LAB: Tuple[Tuple[float, float, float], ...] = tuple(
    rgb_to_lab(r, g, b) for r, g, b in C64_PALETTE_RGB
)

# Precomputed squared CIELAB distance between every pair of C64 colors (16x16)
_PALETTE_LAB_DIST2: Tuple[Tuple[float, ...], ...] = tuple(
    tuple(
        (l1[0] - l2[0]) ** 2 + (l1[1] - l2[1]) ** 2 + (l1[2] - l2[2]) ** 2
        for l2 in C64_PALETTE_LAB
    )
    for l1 in C64_PALETTE_LAB
)

_BAYER_4X4: Tuple[Tuple[float, ...], ...] = (
    (0 / 16.0 - 0.5, 8 / 16.0 - 0.5, 2 / 16.0 - 0.5, 10 / 16.0 - 0.5),
    (12 / 16.0 - 0.5, 4 / 16.0 - 0.5, 14 / 16.0 - 0.5, 6 / 16.0 - 0.5),
    (3 / 16.0 - 0.5, 11 / 16.0 - 0.5, 1 / 16.0 - 0.5, 9 / 16.0 - 0.5),
    (15 / 16.0 - 0.5, 7 / 16.0 - 0.5, 13 / 16.0 - 0.5, 5 / 16.0 - 0.5),
)

ART_STYLE_PRESETS: Dict[str, str] = {
    "1980s Arcade Box Art": (
        "Authentic 1980s airbrushed arcade cabinet / Commodore 64 game box cover illustration, "
        "dramatic dynamic composition, vivid rim lighting, bold silhouettes, rich saturated colors, "
        "painterly retro sci-fi/action aesthetic in the spirit of Bob Wakelin and classic Ocean Software covers."
    ),
    "Ocean Loader Sci-Fi": (
        "Classic 1980s European home-computer sci-fi loading screen artwork, metallic spacecraft, "
        "deep cobalt space skies, glowing cyan/magenta energy highlights, dramatic perspective, crisp contrast."
    ),
    "Synthwave Neon 1988": (
        "1988 retro-futuristic synthwave neon arcade art, glowing magenta and cyan horizon, "
        "chrome highlights, dark indigo shadows, dramatic silhouetted action foreground."
    ),
    "Fantasy Sword & Sorcery": (
        "1980s fantasy box-art illustration, heroic silhouette, dramatic torchlight and stormy skies, "
        "rich warm golds, deep blues, and crisp high-contrast lighting suitable for 16-color conversion."
    ),
    "C64 Demoscene Pixel Art": (
        "Authentic Commodore 64 multicolor pixel art loading screen, crisp hand-pixeled shapes, "
        "bold readable forms, clean shading blocks, high contrast, limited 16-color retro palette feel."
    ),
}

CHROME_STYLES: Tuple[str, ...] = (
    "Classic 80s Chrome",
    "Cyber Neon",
    "Fire Gold",
    "Commodore Rainbow",
    "Off",
)

LOGO_PLACEMENTS: Tuple[str, ...] = (
    "Top-Right",
    "Top-Left",
    "Bottom-Right",
    "Bottom-Left",
    "Off",
)

TITLE_POSITIONS: Tuple[str, ...] = ("Top", "Bottom", "Center")
BITMAP_MODES: Tuple[str, ...] = ("koala", "hires", "mixed")
DITHER_MODES: Tuple[str, ...] = ("bayer", "floyd", "atkinson", "none")

# =============================================================================
# Crisp Built-In C64 Pixel Bitmap Fonts (Zero Anti-Aliasing Blur!)
# =============================================================================

# 5x7 crisp arcade/C64 bitmap font (for 320x200 Hi-Res & Mixed Split)
_FONT_5X7: Dict[str, Tuple[str, ...]] = {
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "B": ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    "C": (".####", "#....", "#....", "#....", "#....", "#....", ".####"),
    "D": ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "F": ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    "G": (".####", "#....", "#....", "#..##", "#...#", "#...#", ".####"),
    "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "I": (".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "J": ("..###", "...#.", "...#.", "...#.", "#..#.", "#..#.", ".##.."),
    "K": ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "M": ("#...#", "##.##", "#.#.#", "#...#", "#...#", "#...#", "#...#"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "Q": (".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"),
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "V": ("#...#", "#...#", "#...#", "#...#", ".#.#.", ".#.#.", "..#.."),
    "W": ("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"),
    "X": ("#...#", ".#.#.", "..#..", "..#..", "..#..", ".#.#.", "#...#"),
    "Y": ("#...#", ".#.#.", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "Z": ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
    "0": (".###.", "#..##", "#.#.#", "#.#.#", "##..#", "#...#", ".###."),
    "1": ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "2": (".###.", "#...#", "....#", "..##.", ".#...", "#....", "#####"),
    "3": ("####.", "....#", "....#", ".###.", "....#", "....#", "####."),
    "4": ("#...#", "#...#", "#...#", "#####", "....#", "....#", "....#"),
    "5": ("#####", "#....", "####.", "....#", "....#", "#...#", ".###."),
    "6": (".###.", "#....", "####.", "#...#", "#...#", "#...#", ".###."),
    "7": ("#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."),
    "8": (".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    "9": (".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."),
    " ": (".....", ".....", ".....", ".....", ".....", ".....", "....."),
    "'": ("..#..", "..#..", ".#...", ".....", ".....", ".....", "....."),
    "-": (".....", ".....", ".....", "#####", ".....", ".....", "....."),
    ":": (".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."),
    ".": (".....", ".....", ".....", ".....", ".....", ".##..", ".##.."),
    ",": (".....", ".....", ".....", ".....", "..#..", "..#..", ".#..."),
    "!": ("..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."),
    "?": (".###.", "#...#", "....#", "..##.", "..#..", ".....", "..#.."),
    "/": ("....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."),
    "=": (".....", ".....", "#####", ".....", "#####", ".....", "....."),
    "+": (".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."),
    "(": ("...#.", "..#..", ".#...", ".#...", ".#...", "..#..", "...#."),
    ")": (".#...", "..#..", "...#.", "...#.", "...#.", "..#..", ".#..."),
    "*": (".....", "#.#.#", ".###.", "#####", ".###.", "#.#.#", "....."),
    "&": (".##..", "#..#.", ".##..", ".#.#.", "#..#.", "#..#.", ".##.#"),
}

# 4x6 crisp multicolor-native bitmap font (for 160x200 Koala — every stroke is a full integer fat pixel!)
_FONT_4X6: Dict[str, Tuple[str, ...]] = {
    "A": (".##.", "#..#", "####", "#..#", "#..#", "#..#"),
    "B": ("###.", "#..#", "###.", "#..#", "#..#", "###."),
    "C": (".###", "#...", "#...", "#...", "#...", ".###"),
    "D": ("###.", "#..#", "#..#", "#..#", "#..#", "###."),
    "E": ("####", "#...", "###.", "#...", "#...", "####"),
    "F": ("####", "#...", "###.", "#...", "#...", "#..."),
    "G": (".###", "#...", "#.##", "#..#", "#..#", ".###"),
    "H": ("#..#", "#..#", "####", "#..#", "#..#", "#..#"),
    "I": (".###", "..#.", "..#.", "..#.", "..#.", ".###"),
    "J": ("..##", "...#", "...#", "#..#", "#..#", ".##."),
    "K": ("#..#", "#.#.", "##..", "#.#.", "#..#", "#..#"),
    "L": ("#...", "#...", "#...", "#...", "#...", "####"),
    "M": ("#..#", "####", "####", "#..#", "#..#", "#..#"),
    "N": ("#..#", "##.#", "#.##", "#..#", "#..#", "#..#"),
    "O": (".##.", "#..#", "#..#", "#..#", "#..#", ".##."),
    "P": ("###.", "#..#", "###.", "#...", "#...", "#..."),
    "Q": (".##.", "#..#", "#..#", "#.##", "#..#", ".###"),
    "R": ("###.", "#..#", "###.", "#.#.", "#..#", "#..#"),
    "S": (".###", "#...", ".##.", "...#", "...#", "###."),
    "T": ("####", ".#..", ".#..", ".#..", ".#..", ".#.."),
    "U": ("#..#", "#..#", "#..#", "#..#", "#..#", ".##."),
    "V": ("#..#", "#..#", "#..#", "#..#", ".##.", ".##."),
    "W": ("#..#", "#..#", "#..#", "#..#", "####", "#..#"),
    "X": ("#..#", "#..#", ".##.", ".##.", "#..#", "#..#"),
    "Y": ("#..#", "#..#", ".##.", "..#.", "..#.", "..#."),
    "Z": ("####", "...#", "..#.", ".#..", "#...", "####"),
    "0": (".##.", "#.##", "##.#", "#..#", "#..#", ".##."),
    "1": (".#..", "##..", ".#..", ".#..", ".#..", "###."),
    "2": (".##.", "#..#", "..#.", ".#..", "#...", "####"),
    "3": ("###.", "...#", ".##.", "...#", "...#", "###."),
    "4": ("#..#", "#..#", "####", "...#", "...#", "...#"),
    "5": ("####", "#...", "###.", "...#", "...#", "###."),
    "6": (".###", "#...", "###.", "#..#", "#..#", ".##."),
    "7": ("####", "...#", "..#.", ".#..", ".#..", ".#.."),
    "8": (".##.", "#..#", ".##.", "#..#", "#..#", ".##."),
    "9": (".##.", "#..#", ".###", "...#", "...#", "###."),
    " ": ("....", "....", "....", "....", "....", "...."),
    "'": (".#..", ".#..", "....", "....", "....", "...."),
    "-": ("....", "....", "####", "....", "....", "...."),
    ":": ("....", ".#..", "....", "....", ".#..", "...."),
    ".": ("....", "....", "....", "....", "....", ".#.."),
    ",": ("....", "....", "....", "....", "..#.", ".#.."),
    "!": (".#..", ".#..", ".#..", ".#..", "....", ".#.."),
    "?": (".##.", "#..#", "..#.", ".#..", "....", ".#.."),
    "/": ("...#", "..#.", "..#.", ".#..", ".#..", "#..."),
    "=": ("....", "####", "....", "####", "....", "...."),
    "+": ("....", ".#..", "###.", ".#..", "....", "...."),
    "(": ("..#.", ".#..", ".#..", ".#..", ".#..", "..#."),
    ")": (".#..", "..#.", "..#.", "..#.", "..#.", ".#.."),
}

# 3x5 ultra-compact crisp bitmap font (fallback for very long subtitles in 160x200 Koala)
_FONT_3X5: Dict[str, Tuple[str, ...]] = {
    "A": (".#.", "#.#", "###", "#.#", "#.#"),
    "B": ("##.", "#.#", "##.", "#.#", "##."),
    "C": (".##", "#..", "#..", "#..", ".##"),
    "D": ("##.", "#.#", "#.#", "#.#", "##."),
    "E": ("###", "#..", "##.", "#..", "###"),
    "F": ("###", "#..", "##.", "#..", "#.."),
    "G": (".##", "#..", "#.#", "#.#", ".##"),
    "H": ("#.#", "#.#", "###", "#.#", "#.#"),
    "I": ("###", ".#.", ".#.", ".#.", "###"),
    "J": ("..#", "..#", "..#", "#.#", ".#."),
    "K": ("#.#", "#.#", "##.", "#.#", "#.#"),
    "L": ("#..", "#..", "#..", "#..", "###"),
    "M": ("#.#", "###", "###", "#.#", "#.#"),
    "N": ("##.", "#.#", "#.#", "#.#", "#.#"),
    "O": (".#.", "#.#", "#.#", "#.#", ".#."),
    "P": ("##.", "#.#", "##.", "#..", "#.."),
    "Q": (".#.", "#.#", "#.#", ".##", "..#"),
    "R": ("##.", "#.#", "##.", "#.#", "#.#"),
    "S": (".##", "#..", ".#.", "..#", "##."),
    "T": ("###", ".#.", ".#.", ".#.", ".#."),
    "U": ("#.#", "#.#", "#.#", "#.#", "###"),
    "V": ("#.#", "#.#", "#.#", "#.#", ".#."),
    "W": ("#.#", "#.#", "###", "###", "#.#"),
    "X": ("#.#", "#.#", ".#.", "#.#", "#.#"),
    "Y": ("#.#", "#.#", ".#.", ".#.", ".#."),
    "Z": ("###", "..#", ".#.", "#..", "###"),
    "0": ("###", "#.#", "#.#", "#.#", "###"),
    "1": (".#.", "##.", ".#.", ".#.", "###"),
    "2": ("##.", "..#", ".#.", "#..", "###"),
    "3": ("##.", "..#", ".#.", "..#", "##."),
    "4": ("#.#", "#.#", "###", "..#", "..#"),
    "5": ("###", "#..", "##.", "..#", "##."),
    "6": (".##", "#..", "###", "#.#", "###"),
    "7": ("###", "..#", ".#.", ".#.", ".#."),
    "8": ("###", "#.#", "###", "#.#", "###"),
    "9": ("###", "#.#", "###", "..#", "##."),
    " ": ("...", "...", "...", "...", "..."),
    "'": (".#.", ".#.", "...", "...", "..."),
    "-": ("...", "...", "###", "...", "..."),
    ":": ("...", ".#.", "...", ".#.", "..."),
    ".": ("...", "...", "...", "...", ".#."),
    "!": (".#.", ".#.", ".#.", "...", ".#."),
    "?": ("##.", "..#", ".#.", "...", ".#."),
    "=": ("...", "###", "...", "###", "..."),
}

# 8x10 beveled 1980s Arcade Display Bitmap Font for large chrome titles!
# Every glyph has bold 2-unit strokes, 45-degree beveled corners, and generous open inner counters
# so letters NEVER close up, lose stems, or vary across host OS fonts.
_TITLE_FONT_8X10: Dict[str, Tuple[str, ...]] = {
    "A": (
        "..####..",
        ".######.",
        "##....##",
        "##....##",
        "########",
        "########",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
    ),
    "B": (
        "######..",
        "#######.",
        "##...###",
        "##....##",
        "#######.",
        "#######.",
        "##....##",
        "##...###",
        "#######.",
        "######..",
    ),
    "C": (
        ".######.",
        "########",
        "##....##",
        "##......",
        "##......",
        "##......",
        "##......",
        "##....##",
        "########",
        ".######.",
    ),
    "D": (
        "######..",
        "#######.",
        "##...###",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##...###",
        "#######.",
        "######..",
    ),
    "E": (
        "########",
        "########",
        "##......",
        "##......",
        "######..",
        "######..",
        "##......",
        "##......",
        "########",
        "########",
    ),
    "F": (
        "########",
        "########",
        "##......",
        "##......",
        "######..",
        "######..",
        "##......",
        "##......",
        "##......",
        "##......",
    ),
    "G": (
        ".######.",
        "########",
        "##....##",
        "##......",
        "##..####",
        "##..####",
        "##....##",
        "##....##",
        "########",
        ".######.",
    ),
    "H": (
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "########",
        "########",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
    ),
    "I": (
        ".######.",
        ".######.",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        ".######.",
        ".######.",
    ),
    "J": (
        "..######",
        "..######",
        ".....##.",
        ".....##.",
        ".....##.",
        ".....##.",
        "##...##.",
        "##...##.",
        "#######.",
        ".#####..",
    ),
    "K": (
        "##....##",
        "##...##.",
        "##..##..",
        "##.##...",
        "####....",
        "####....",
        "##.##...",
        "##..##..",
        "##...##.",
        "##....##",
    ),
    "L": (
        "##......",
        "##......",
        "##......",
        "##......",
        "##......",
        "##......",
        "##......",
        "##......",
        "########",
        "########",
    ),
    "M": (
        "##....##",
        "###..###",
        "########",
        "##.##.##",
        "##.##.##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
    ),
    "N": (
        "##....##",
        "###...##",
        "####..##",
        "##.##.##",
        "##..####",
        "##...###",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
    ),
    "O": (
        ".######.",
        "########",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "########",
        ".######.",
    ),
    "P": (
        "#######.",
        "########",
        "##....##",
        "##....##",
        "########",
        "#######.",
        "##......",
        "##......",
        "##......",
        "##......",
    ),
    "Q": (
        ".######.",
        "########",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##.##.##",
        "##..####",
        "#######.",
        ".#####.#",
    ),
    "R": (
        "#######.",
        "########",
        "##....##",
        "##....##",
        "########",
        "#######.",
        "##..##..",
        "##...##.",
        "##....##",
        "##....##",
    ),
    "S": (
        ".#######",
        "########",
        "##......",
        "##......",
        ".######.",
        "..######",
        "......##",
        "......##",
        "########",
        "#######.",
    ),
    "T": (
        "########",
        "########",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
    ),
    "U": (
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "########",
        ".######.",
    ),
    "V": (
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        ".##..##.",
        ".##..##.",
        "..####..",
        "...##...",
    ),
    "W": (
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "##.##.##",
        "##.##.##",
        "########",
        "###..###",
        "##....##",
    ),
    "X": (
        "##....##",
        "##....##",
        ".##..##.",
        "..####..",
        "...##...",
        "...##...",
        "..####..",
        ".##..##.",
        "##....##",
        "##....##",
    ),
    "Y": (
        "##....##",
        "##....##",
        ".##..##.",
        "..####..",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
    ),
    "Z": (
        "########",
        "########",
        ".....##.",
        "....##..",
        "...##...",
        "..##....",
        ".##.....",
        "##......",
        "########",
        "########",
    ),
    "0": (
        ".######.",
        "########",
        "##...###",
        "##..####",
        "##.##.##",
        "####..##",
        "###...##",
        "##....##",
        "########",
        ".######.",
    ),
    "1": (
        "...###..",
        "..####..",
        ".#####..",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        ".######.",
        ".######.",
    ),
    "2": (
        ".######.",
        "########",
        "##....##",
        "......##",
        "..#####.",
        ".#####..",
        "##......",
        "##......",
        "########",
        "########",
    ),
    "3": (
        "#######.",
        "########",
        "......##",
        "......##",
        "..#####.",
        "..#####.",
        "......##",
        "......##",
        "########",
        "#######.",
    ),
    "4": (
        "##....##",
        "##....##",
        "##....##",
        "##....##",
        "########",
        "########",
        "......##",
        "......##",
        "......##",
        "......##",
    ),
    "5": (
        "########",
        "########",
        "##......",
        "##......",
        "#######.",
        "########",
        "......##",
        "......##",
        "########",
        "#######.",
    ),
    "6": (
        ".######.",
        "########",
        "##......",
        "##......",
        "#######.",
        "########",
        "##....##",
        "##....##",
        "########",
        ".######.",
    ),
    "7": (
        "########",
        "########",
        "......##",
        ".....##.",
        "....##..",
        "...##...",
        "..##....",
        "..##....",
        "..##....",
        "..##....",
    ),
    "8": (
        ".######.",
        "########",
        "##....##",
        "##....##",
        ".######.",
        ".######.",
        "##....##",
        "##....##",
        "########",
        ".######.",
    ),
    "9": (
        ".######.",
        "########",
        "##....##",
        "##....##",
        "########",
        ".#######",
        "......##",
        "......##",
        "########",
        ".######.",
    ),
    " ": ("....",) * 10,
    "'": (
        "..##",
        "..##",
        ".##.",
        ".##.",
        "....",
        "....",
        "....",
        "....",
        "....",
        "....",
    ),
    "-": (
        "......",
        "......",
        "......",
        "......",
        "######",
        "######",
        "......",
        "......",
        "......",
        "......",
    ),
    ":": (
        "....",
        "....",
        ".##.",
        ".##.",
        "....",
        "....",
        ".##.",
        ".##.",
        "....",
        "....",
    ),
    ".": (
        "....",
        "....",
        "....",
        "....",
        "....",
        "....",
        "....",
        "....",
        ".##.",
        ".##.",
    ),
    "!": (
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        ".##.",
        "....",
        "....",
        ".##.",
        ".##.",
    ),
    "?": (
        ".######.",
        "########",
        "##....##",
        ".....##.",
        "...###..",
        "...##...",
        "........",
        "........",
        "...##...",
        "...##...",
    ),
    "/": (
        "......##",
        ".....##.",
        "....##..",
        "...##...",
        "...##...",
        "..##....",
        "..##....",
        ".##.....",
        "##......",
        "##......",
    ),
    "&": (
        ".#####..",
        "#######.",
        "##...##.",
        ".#####..",
        "######..",
        "##...##.",
        "##....##",
        "##...###",
        "#######.",
        ".#####.#",
    ),
    "+": (
        "........",
        "...##...",
        "...##...",
        "...##...",
        "########",
        "########",
        "...##...",
        "...##...",
        "...##...",
        "........",
    ),
    "=": (
        "........",
        "........",
        "########",
        "########",
        "........",
        "........",
        "########",
        "########",
        "........",
        "........",
    ),
}

# Lazy 32x32x32 RGB -> (nearest C64 index, 2nd-nearest index, CIELAB tuple) LUT
_RGB5_LUT: Optional[bytes] = None
_RGB5_LUT2: Optional[bytes] = None
_RGB5_LAB: Optional[List[Tuple[float, float, float]]] = None


def _ensure_rgb5_tables() -> Tuple[bytes, bytes, List[Tuple[float, float, float]]]:
    global _RGB5_LUT, _RGB5_LUT2, _RGB5_LAB
    if _RGB5_LUT is not None and _RGB5_LUT2 is not None and _RGB5_LAB is not None:
        return _RGB5_LUT, _RGB5_LUT2, _RGB5_LAB
    lut1 = bytearray(32 * 32 * 32)
    lut2 = bytearray(32 * 32 * 32)
    labs: List[Tuple[float, float, float]] = [(0.0, 0.0, 0.0)] * (32 * 32 * 32)
    pal = C64_PALETTE_LAB
    idx = 0
    for r5 in range(32):
        r = (r5 << 3) | (r5 >> 2)
        for g5 in range(32):
            g = (g5 << 3) | (g5 >> 2)
            for b5 in range(32):
                b = (b5 << 3) | (b5 >> 2)
                L, a, bv = rgb_to_lab(r, g, b)
                labs[idx] = (L, a, bv)
                best1_i = 0
                best1_d = 1e18
                best2_i = 0
                best2_d = 1e18
                for ci in range(16):
                    p = pal[ci]
                    d = (L - p[0]) ** 2 + (a - p[1]) ** 2 + (bv - p[2]) ** 2
                    if d < best1_d:
                        best2_d = best1_d
                        best2_i = best1_i
                        best1_d = d
                        best1_i = ci
                    elif d < best2_d:
                        best2_d = d
                        best2_i = ci
                lut1[idx] = best1_i
                lut2[idx] = best2_i
                idx += 1
    _RGB5_LUT = bytes(lut1)
    _RGB5_LUT2 = bytes(lut2)
    _RGB5_LAB = labs
    return _RGB5_LUT, _RGB5_LUT2, _RGB5_LAB


def _get_rgb5_lut() -> bytes:
    return _ensure_rgb5_tables()[0]


def nearest_c64_color(r: int, g: int, b: int) -> int:
    """Fast perceptual CIELAB nearest C64 palette index (0..15) via 32^3 LUT."""
    lut = _get_rgb5_lut()
    r5 = 0 if r < 0 else (31 if r > 255 else (r >> 3))
    g5 = 0 if g < 0 else (31 if g > 255 else (g >> 3))
    b5 = 0 if b < 0 else (31 if b > 255 else (b >> 3))
    return lut[(r5 << 10) | (g5 << 5) | b5]


def _nearest_in_palette(r: float, g: float, b: float, allowed: Sequence[int]) -> int:
    """Return the C64 index in `allowed` closest to (r, g, b) in perceptual CIELAB space."""
    if len(allowed) == 1:
        return allowed[0]
    _, _, labs = _ensure_rgb5_tables()
    ri = 0 if r < 0 else (255 if r > 255 else int(r))
    gi = 0 if g < 0 else (255 if g > 255 else int(g))
    bi = 0 if b < 0 else (255 if b > 255 else int(b))
    L, a, bv = labs[((ri >> 3) << 10) | ((gi >> 3) << 5) | (bi >> 3)]
    pal = C64_PALETTE_LAB
    best_c = allowed[0]
    best_d = 1e18
    for c in allowed:
        p = pal[c]
        d = (L - p[0]) ** 2 + (a - p[1]) ** 2 + (bv - p[2]) ** 2
        if d < best_d:
            best_d = d
            best_c = c
    return best_c


@dataclass
class LoadScreenConfig:
    """All compositor & C64 hardware conversion parameters for a Load Screen."""

    mode: str = "koala"  # "koala" (160x200 multicolor), "hires" (320x200), or "mixed" (Hi-Res text + Koala art)
    dither: str = "bayer"  # "bayer", "floyd", "atkinson", "none"
    dither_strength: float = 0.55  # 0.0..1.0
    bg_color: Optional[int] = None  # None = Auto-detect optimal BG color, or 0..15
    border_color: int = 0  # 0..15
    contrast: float = 1.15
    saturation: float = 1.20
    brightness: float = 1.00
    auto_cleanup_clashes: bool = True  # Optimal cell solver + edge fringe cleanup + stray pixel despeckle
    title_text: str = ""
    credit_text: str = "BUILT WITH C64U-STUDIO"
    subtitle_text: str = ""
    chrome_style: str = "Classic 80s Chrome"
    title_position: str = "Top"  # "Top", "Bottom", "Center"
    commodore_logo: str = "Off"  # Legacy corner badge placement; kept for API compatibility
    commodore_label: str = ""
    arcade_frame: bool = False
    # Showcase Header Bar (rows 0..3): MADE ON C64U STUDIO | Commodore C= Logo | MADE FOR U + C64 Color Bar
    show_made_on_badge: bool = False
    made_on_top_text: str = "MADE ON"
    made_on_bottom_text: str = "C64U STUDIO"
    show_header_c64_logo: bool = False
    show_made_for_u_badge: bool = False
    made_for_u_text: str = "MADE FOR U"
    # Bottom Prompt Bar toggle & Main Game Title 3D Extrusion / Drop Shadow
    show_bottom_prompt: bool = True
    title_shadow: bool = True
    title_3d: bool = False


def has_studio_header_bar(config: LoadScreenConfig) -> bool:
    """Return True when any of the 3 top showcase header badges are enabled."""
    return bool(
        config.show_made_on_badge
        or config.show_header_c64_logo
        or config.show_made_for_u_badge
    )


def _effective_subtitle(config: LoadScreenConfig) -> str:
    """Return uppercase bottom prompt text when `show_bottom_prompt` is enabled, else empty."""
    if not config.show_bottom_prompt:
        return ""
    return (config.subtitle_text or "").strip().upper()


def _effective_credit(config: LoadScreenConfig) -> str:
    """Return uppercase bottom credit line (suppressed when the top-left MADE ON badge is already active)."""
    if config.show_made_on_badge:
        return ""
    return (config.credit_text or "").strip().upper()


@dataclass
class LoadScreenResult:
    """Converted Commodore 64 loading screen data & preview images."""

    mode: str  # "koala", "hires", or "mixed"
    width: int  # 160 for koala, 320 for hires/mixed
    height: int  # 200
    bg_color: int
    border_color: int
    bitmap: bytes  # 8000 bytes
    screen_ram: bytes  # 1000 bytes
    color_ram: bytes  # 1000 bytes (empty for hires)
    binary_data: bytes  # 10,003 bytes (.kla / mixed) or 9,002 bytes (.art)
    pixel_indices: List[List[int]]  # [height][width] of 0..15
    clash_cells: List[int] = field(default_factory=list)  # cells (0..999) still showing visible color compromise
    raw_clash_cells: List[int] = field(default_factory=list)  # cells that exceeded C64 limits before cleanup
    cleaned_clash_count: int = 0  # number of clash cells resolved by Auto-Cleanup Clashes
    hires_rows: Tuple[int, ...] = field(default_factory=tuple)  # character rows (0..24) in 320x200 Hi-Res (mixed mode)
    composited_image: Optional[Image.Image] = None  # 320x200 RGB pre-quantization composite
    preview_image: Optional[Image.Image] = None  # 320x200 RGB exact C64 hardware output

    @property
    def file_extension(self) -> str:
        return ".art" if self.mode == "hires" else ".kla"


# =============================================================================
# Built-In Procedural 1980s Retro Backdrop (instant zero-AI starting canvas)
# =============================================================================

def generate_procedural_retro_backdrop(
    preset: str = "Synthwave Horizon",
    width: int = 640,
    height: int = 400,
) -> Image.Image:
    """Synthesize a crisp 1980s retro arcade/synthwave backdrop so the studio is immediately usable."""
    img = Image.new("RGB", (width, height), (12, 8, 36))
    draw = ImageDraw.Draw(img)
    horizon_y = int(height * 0.58)

    if preset == "Deep Space Starfield":
        for y in range(height):
            t = y / max(1, height - 1)
            r = int(8 + 20 * (t ** 2))
            g = int(10 + 18 * t)
            b = int(34 + 62 * (1.0 - abs(t - 0.55)))
            draw.line([(0, y), (width, y)], fill=(r, g, b))
        cx, cy, rad = int(width * 0.68), int(height * 0.48), int(height * 0.22)
        for rr in range(rad, 0, -1):
            frac = rr / rad
            col = (
                int(60 + 165 * (1.0 - frac * 0.7)),
                int(40 + 115 * (1.0 - frac * 0.6)),
                int(140 + 95 * frac),
            )
            draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col)
        draw.arc([cx - rad * 1.7, cy - rad * 0.35, cx + rad * 1.7, cy + rad * 0.45], 195, 355, fill=(140, 220, 255), width=5)
        draw.arc([cx - rad * 1.7, cy - rad * 0.35, cx + rad * 1.7, cy + rad * 0.45], 5, 175, fill=(255, 220, 140), width=5)
        for i in range(140):
            sx = (i * 197 + 43) % width
            sy = (i * 131 + 19) % height
            sz = 2 if (i % 7 == 0) else 1
            col = (255, 255, 255) if (i % 3 == 0) else ((130, 220, 255) if (i % 2 == 0) else (255, 230, 150))
            draw.rectangle([sx, sy, sx + sz, sy + sz], fill=col)
        return img

    # Default: Synthwave Sunset + Perspective Neon Grid + Silhouetted Mountains
    for y in range(horizon_y):
        t = y / max(1, horizon_y - 1)
        r = int(20 + 150 * (t ** 1.6))
        g = int(12 + 45 * (t ** 2.2))
        b = int(68 + 110 * math.sin(t * math.pi * 0.7))
        draw.line([(0, y), (width, y)], fill=(min(255, r), min(255, g), min(255, b)))

    for i in range(65):
        sx = (i * 211 + 17) % width
        sy = (i * 83 + 11) % max(1, int(horizon_y * 0.65))
        draw.rectangle([sx, sy, sx + 1, sy + 1], fill=(240, 248, 255))

    sun_r = int(height * 0.22)
    sun_cx, sun_cy = width // 2, horizon_y - int(sun_r * 0.35)
    for dy in range(-sun_r, sun_r + 1):
        y = sun_cy + dy
        if y >= horizon_y or y < 0:
            continue
        if dy > 0 and (dy // 7) % 2 == 1 and dy > 10:
            continue
        span = int(math.sqrt(max(0, sun_r * sun_r - dy * dy)))
        t = (dy + sun_r) / max(1, 2 * sun_r)
        col = (255, int(245 - 175 * t), int(90 + 30 * (1.0 - t)))
        draw.line([(sun_cx - span, y), (sun_cx + span, y)], fill=col)

    pts = [
        (0, horizon_y),
        (int(width * 0.10), horizon_y - 46),
        (int(width * 0.22), horizon_y - 16),
        (int(width * 0.34), horizon_y - 68),
        (int(width * 0.46), horizon_y - 18),
        (int(width * 0.58), horizon_y - 30),
        (int(width * 0.72), horizon_y - 74),
        (int(width * 0.86), horizon_y - 28),
        (int(width * 0.94), horizon_y - 50),
        (width, horizon_y),
    ]
    draw.polygon(pts, fill=(24, 14, 58))
    draw.line(pts, fill=(140, 95, 220), width=2)

    for y in range(horizon_y, height):
        t = (y - horizon_y) / max(1, height - horizon_y - 1)
        draw.line([(0, y), (width, y)], fill=(int(24 + 28 * t), int(10 + 12 * t), int(52 + 40 * t)))

    draw.line([(0, horizon_y), (width, horizon_y)], fill=(120, 235, 255), width=3)
    for k in range(1, 12):
        frac = (k / 11.0) ** 2.1
        gy = horizon_y + int(frac * (height - horizon_y))
        draw.line([(0, gy), (width, gy)], fill=(195, 70, 225), width=2)
    vp_x = width // 2
    for j in range(-9, 10):
        bx = vp_x + int(j * width * 0.14)
        draw.line([(vp_x, horizon_y), (bx, height)], fill=(110, 220, 255), width=2)
    return img


# =============================================================================
# Pixel-Perfect C64 Overlay Drawing Helpers (Zero-Clash Bitmap Text, Logo, Chrome)
# =============================================================================

def _draw_bitmap_text_on_rgb(
    img: Image.Image,
    text: str,
    cx: int,
    y0: int,
    color_rgb: Tuple[int, int, int],
    *,
    font_map: Dict[str, Tuple[str, ...]] = _FONT_5X7,
    scale_x: int = 1,
    scale_y: int = 1,
    gap: int = 1,
    shadow_rgb: Optional[Tuple[int, int, int]] = None,
) -> Tuple[int, int, int, int]:
    """Draw pixel-exact, zero-blur bitmap text centered at `cx`, top at `y0`."""
    clean = (text or "").strip().upper()
    if not clean:
        return (cx, y0, cx, y0)
    sample = next(iter(font_map.values()))
    gw = len(sample[0])
    gh = len(sample)
    pitch = (gw + gap) * scale_x
    total_w = len(clean) * pitch - gap * scale_x
    x0 = max(0, cx - total_w // 2)
    w, h = img.size
    px = img.load()

    def _stamp(ox: int, oy: int, col: Tuple[int, int, int]) -> None:
        cur_x = x0 + ox
        for ch in clean:
            glyph = font_map.get(ch, font_map.get(" "))
            if glyph is not None:
                for gy, row_s in enumerate(glyph):
                    py0 = y0 + oy + gy * scale_y
                    for gx, bit in enumerate(row_s):
                        if bit == "#":
                            px0 = cur_x + gx * scale_x
                            for dy in range(scale_y):
                                yy = py0 + dy
                                if 0 <= yy < h:
                                    for dx in range(scale_x):
                                        xx = px0 + dx
                                        if 0 <= xx < w:
                                            px[xx, yy] = col
            cur_x += pitch

    if shadow_rgb is not None:
        _stamp(scale_x, scale_y, shadow_rgb)
    _stamp(0, 0, color_rgb)
    return (x0, y0, x0 + total_w, y0 + gh * scale_y)


def _draw_bitmap_text_on_indices(
    rows: List[List[int]],
    text: str,
    cx: int,
    y0: int,
    fg_idx: int,
    *,
    font_map: Dict[str, Tuple[str, ...]],
    gap: int = 1,
    shadow_idx: Optional[int] = None,
) -> Tuple[int, int, int, int]:
    """Draw pixel-exact bitmap text directly onto a C64 palette index grid (160x200 or 320x200)."""
    clean = (text or "").strip().upper()
    h = len(rows)
    w = len(rows[0]) if h else 0
    if not clean or w == 0:
        return (cx, y0, cx, y0)
    sample = next(iter(font_map.values()))
    gw = len(sample[0])
    gh = len(sample)
    pitch = gw + gap
    total_w = len(clean) * pitch - gap
    x0 = max(1, min(w - total_w - 1, cx - total_w // 2))

    def _stamp(ox: int, oy: int, col_i: int) -> None:
        cur_x = x0 + ox
        for ch in clean:
            glyph = font_map.get(ch, font_map.get(" "))
            if glyph is not None:
                for gy, row_s in enumerate(glyph):
                    yy = y0 + oy + gy
                    if 0 <= yy < h:
                        r_y = rows[yy]
                        for gx, bit in enumerate(row_s):
                            if bit == "#":
                                xx = cur_x + gx
                                if 0 <= xx < w:
                                    r_y[xx] = col_i
            cur_x += pitch

    if shadow_idx is not None:
        _stamp(1, 1, shadow_idx)
    _stamp(0, 0, fg_idx)
    return (x0, y0, x0 + total_w, y0 + gh)


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Locate a bold geometric TrueType font for crisp 1980s arcade title lettering."""
    assets_font = Path(__file__).resolve().parent / "assets" / "fonts" / "PetMe64.ttf"
    candidates = [
        Path("C:/Windows/Fonts/impact.ttf"),
        Path("C:/Windows/Fonts/ariblk.ttf"),
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Impact.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        assets_font,
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def render_commodore_logo_rgba(diameter: int = 96, label: str = "COMMODORE 64") -> Image.Image:
    """Render a mathematically exact Commodore 'Chicken-Lips' logo on a transparent RGBA canvas.

    Uses 4x supersampled concentric circle geometry for the blue C ring and angled
    top blue / bottom red pennant stripes, plus an optional crisp label bar.
    """
    ss = 4
    d = max(24, int(diameter))
    D = d * ss
    pad = int(D * 0.14)
    label_h = int(D * 0.34) if label.strip() else 0
    w = int(D * 1.42) + pad * 2
    h = D + pad * 2 + label_h

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    cx = pad + D // 2
    cy = pad + D // 2
    r_out = D * 0.49
    r_in = D * 0.275
    c_blue = (108, 94, 181, 255)   # C64 Light Blue ($0E)
    c_red = (154, 103, 89, 255)    # C64 Light Red ($0A)
    c_red_vivid = (214, 52, 46, 255)
    c_blue_vivid = (62, 76, 198, 255)

    ring_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(ring_layer)
    rdraw.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], fill=c_blue_vivid)
    rdraw.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in], fill=(0, 0, 0, 0))
    cut_x = cx + int(r_in * 0.42)
    cut_half_h = int(r_out * 0.46)
    rdraw.rectangle([cut_x, cy - cut_half_h, cx + int(r_out) + ss * 4, cy + cut_half_h], fill=(0, 0, 0, 0))
    canvas.alpha_composite(ring_layer)

    gap_y = max(ss * 2, int(r_out * 0.065))
    stripe_h = int(r_out * 0.34)
    left_x = cut_x + int(r_out * 0.08)
    right_top_x = cx + int(r_out * 1.48)
    right_mid_x = cx + int(r_out * 1.18)

    top_poly = [
        (left_x, cy - gap_y - stripe_h),
        (right_top_x, cy - gap_y - stripe_h),
        (right_mid_x, cy - gap_y),
        (left_x, cy - gap_y),
    ]
    bot_poly = [
        (left_x, cy + gap_y),
        (right_mid_x, cy + gap_y),
        (right_top_x, cy + gap_y + stripe_h),
        (left_x, cy + gap_y + stripe_h),
    ]
    draw.polygon(top_poly, fill=c_blue_vivid)
    draw.polygon(bot_poly, fill=c_red_vivid)
    _ = (c_blue, c_red)

    if label.strip():
        lbl_font = _load_bold_font(max(12, int(D * 0.21)))
        txt = label.strip().upper()
        bbox = draw.textbbox((0, 0), txt, font=lbl_font)
        tw = bbox[2] - bbox[0]
        tx = (w - tw) // 2
        ty = pad + D + int(label_h * 0.14)
        draw.text((tx, ty), txt, font=lbl_font, fill=(255, 255, 255, 255))

    return canvas.resize((max(16, w // ss), max(16, h // ss)), Image.Resampling.LANCZOS)


def _commodore_logo_cell_box(placement: str) -> Optional[Tuple[int, int, int, int]]:
    """Return exact 8x8 cell-aligned `(cx0, cy0, cw, ch)` in 40x25 cell coordinates."""
    if not placement or placement == "Off":
        return None
    # 6 cells wide (48px) x 5 cells tall (40px) — clean corner badge
    cw, ch = 6, 5
    if placement == "Top-Left":
        return (1, 0, cw, ch)
    if placement == "Bottom-Left":
        return (1, 25 - ch, cw, ch)
    if placement == "Bottom-Right":
        return (40 - cw - 1, 25 - ch, cw, ch)
    # Top-Right
    return (40 - cw - 1, 0, cw, ch)


def _dominant_corner_bg(rows: Sequence[Sequence[int]], cx0: int, cy0: int, cw: int, ch: int, cell_w: int) -> int:
    """Detect the dominant dark background color in the logo corner so the C= badge blends seamlessly."""
    counts: Dict[int, int] = {}
    h = len(rows)
    w = len(rows[0]) if h else 0
    for y in range(max(0, cy0 * 8), min(h, (cy0 + ch) * 8)):
        r_y = rows[y]
        for x in range(max(0, cx0 * cell_w), min(w, (cx0 + cw) * cell_w)):
            c = r_y[x]
            counts[c] = counts.get(c, 0) + 1
    if not counts:
        return 0
    dom = max(counts, key=lambda c: counts[c])
    # Blend seamlessly when the corner is already a dark C64 color (Black, Red, Purple, Blue, Brown, Dk Grey)
    if dom in (0, 2, 4, 6, 9, 11) and counts[dom] >= (cw * ch * cell_w * 8) * 0.45:
        return dom
    return 0


def _stamp_c64_commodore_logo(
    rows: List[List[int]],
    placement: str,
    *,
    is_hires: bool,
    bg_idx: int,
    label: str = "COMMODORE 64",
) -> Set[int]:
    """Stamp a crisp, mathematically exact, ZERO-CLASH Commodore logo onto C64 pixel rows.

    Returns the set of character cell indices (0..999) covered by the badge.
    """
    box = _commodore_logo_cell_box(placement)
    if box is None:
        return set()
    cx0, cy0, cw, ch = box
    cell_w = 8 if is_hires else 4
    px_x0 = cx0 * cell_w
    px_y0 = cy0 * 8
    box_w = cw * cell_w
    box_h = ch * 8

    # Seamlessly blend into dark sky corners in Hi-Res/Mixed, or use global BG in Koala for 0 clashes
    badge_bg = _dominant_corner_bg(rows, cx0, cy0, cw, ch, cell_w) if is_hires else bg_idx
    for y in range(px_y0, px_y0 + box_h):
        r_y = rows[y]
        for x in range(px_x0, px_x0 + box_w):
            r_y[x] = badge_bg

    # Geometric Commodore "Chicken-Lips" mark centered in the upper 32px (rows 0..3 of the 5-row badge)
    # Note: In Koala, horizontal pixels are 2x wide, so x-radius is halved in fat-pixel coordinates.
    aspect_x = 1.0 if is_hires else 0.5
    ring_cx = px_x0 + box_w * 0.39
    ring_cy = px_y0 + 15.5
    r_out = 12.2
    r_in = 6.7
    cut_dx = 3.2  # opening starts slightly right of center
    cut_half_y = 5.4

    # Color choices:
    # - In Koala: badge_bg + Light Blue (14) + Light Red (10) + White (1) = 4 colors => 0 CLASHES!
    # - In Hi-Res: keep each 8x8 cell strictly 2-color:
    #     * rows 0..1 (top half of C & top pennant): Light Blue (14) on Black (0)
    #     * rows 2..3 (bottom half of C): Light Blue (14) on left cells, Light Red (10) on right pennant cells!
    #     * row 4 (bottom 8px label strip): White (1) on Black (0)
    c_blue = 14  # Light Blue (bright & unmistakable on dark bg)
    c_red = 10   # Light Red (vibrant & readable on dark bg)
    c_text = 1   # White

    for y in range(px_y0 + 2, px_y0 + 30):
        dy = (y + 0.5) - ring_cy
        r_y = rows[y]
        for x in range(px_x0 + 1, px_x0 + box_w - 1):
            dx = ((x + 0.5) - ring_cx) / aspect_x
            dist = math.hypot(dx, dy)
            in_ring = (r_in <= dist <= r_out) and not (dx > cut_dx and abs(dy) < cut_half_y)

            # Upper blue pennant: dy in [-5.4, -0.9], slanted right edge
            in_top_lip = False
            if -5.4 <= dy <= -0.9:
                t = (dy - (-5.4)) / 4.5  # 0 at top -> 1 at middle gap
                right_edge = 17.5 - 3.6 * t
                if (cut_dx + 1.0) <= dx <= right_edge:
                    in_top_lip = True

            # Lower red pennant: dy in [0.9, 5.4], mirrors upper pennant symmetrically
            in_bot_lip = False
            if 0.9 <= dy <= 5.4:
                t = (dy - 0.9) / 4.5  # 0 at middle gap -> 1 at bottom
                right_edge = 13.9 + 3.6 * t
                if (cut_dx + 1.0) <= dx <= right_edge:
                    in_bot_lip = True

            if in_bot_lip:
                # In Hi-Res, ensure the red pennant starts cleanly on a cell boundary so it never clashes with blue C
                if is_hires:
                    cell_rel_x = (x - px_x0) // 8
                    if cell_rel_x >= 3:
                        r_y[x] = c_red
                    else:
                        r_y[x] = c_blue
                else:
                    r_y[x] = c_red
            elif in_ring or in_top_lip:
                r_y[x] = c_blue

    # Crisp pixel-perfect label on the dedicated bottom cell row (row 4 of the 5-row badge -> 0 clashes!)
    if label.strip():
        lbl_y = px_y0 + 33
        short_lbl = "C= 64" if not is_hires else ("C= 64" if len(label.strip()) > 7 else label.strip().upper())
        if is_hires:
            _draw_bitmap_text_on_indices(
                rows, short_lbl, px_x0 + box_w // 2, lbl_y, c_text, font_map=_FONT_5X7
            )
        else:
            _draw_bitmap_text_on_indices(
                rows, "C=64", px_x0 + box_w // 2, lbl_y, c_text, font_map=_FONT_4X6
            )

    covered: Set[int] = set()
    for cy in range(cy0, cy0 + ch):
        for cx in range(cx0, cx0 + cw):
            if 0 <= cy < 25 and 0 <= cx < 40:
                covered.add(cy * 40 + cx)
    return covered


def _chrome_c64_palette_band(y_rel: float, style: str, *, is_hires: bool) -> int:
    """Return authentic C64 palette index for 1980s metallic chrome at normalized height `y_rel` in [0..1].

    Aligned to clean horizontal bands so every 8x8 character cell uses a harmonious,
    zero-clash metallic reflection ramp!
    """
    t = max(0.0, min(1.0, y_rel))
    if style == "Cyber Neon":
        if is_hires:
            return 1 if (0.36 <= t <= 0.48 or t >= 0.86) else (4 if t < 0.36 else (0 if t < 0.56 else 3))
        if t < 0.22:
            return 4   # Purple
        if t < 0.38:
            return 10  # Light Red / Magenta highlight
        if t < 0.48:
            return 1   # White specular glare
        if t < 0.55:
            return 0   # Crisp dark horizon reflection
        if t < 0.72:
            return 14  # Light Blue
        if t < 0.88:
            return 3   # Cyan
        return 1       # White bottom rim
    if style == "Fire Gold":
        if is_hires:
            return 1 if (t < 0.16 or 0.38 <= t <= 0.49) else (7 if t < 0.38 else (0 if t < 0.56 else 8 if t < 0.78 else 7))
        if t < 0.18:
            return 1   # White top glare
        if t < 0.40:
            return 7   # Yellow
        if t < 0.49:
            return 1   # Specular bar
        if t < 0.56:
            return 2   # Deep red horizon
        if t < 0.76:
            return 8   # Orange
        return 7       # Gold bottom
    if style == "Commodore Rainbow":
        if t < 0.18:
            return 10  # Red/Lt Red
        if t < 0.36:
            return 8   # Orange
        if t < 0.52:
            return 7   # Yellow
        if t < 0.70:
            return 13  # Light Green
        if t < 0.86:
            return 3   # Cyan
        return 14      # Light Blue

def _chrome_koala_row_colors(rel_row: int, style: str) -> Tuple[int, int, int]:
    """Return `(top_col, mid_col, bot_col)` for one 8px character row in Koala mode.

    Each row uses AT MOST 2 non-black chrome colors so `top/mid/bot + Black(0) outline + BG`
    is ALWAYS <= 4 colors per 4x8 Koala cell (zero hardware color loss!).
    """
    r = max(0, min(4, rel_row))
    if style == "Cyber Neon":
        bands = (
            (1, 4, 4),    # Row 0: White top bevel -> Purple
            (10, 10, 1),  # Row 1: Magenta -> White glare
            (1, 0, 14),   # Row 2: White glare -> Black horizon -> Light Blue
            (14, 3, 3),   # Row 3: Light Blue -> Cyan
            (3, 3, 1),    # Row 4: Cyan -> White lower rim
        )
        return bands[r]
    if style == "Fire Gold":
        bands = (
            (1, 7, 7),    # Row 0: White top bevel -> Yellow
            (7, 7, 1),    # Row 1: Yellow -> White glare
            (1, 0, 8),    # Row 2: White glare -> Black horizon -> Orange
            (8, 8, 7),    # Row 3: Orange -> Yellow gold
            (7, 7, 1),    # Row 4: Gold -> White lower rim
        )
        return bands[r]
    if style == "Commodore Rainbow":
        bands = (
            (1, 10, 10),  # Row 0: White top bevel -> Light Red
            (8, 8, 7),    # Row 1: Orange -> Yellow
            (7, 7, 13),   # Row 2: Yellow -> Light Green
            (13, 3, 3),   # Row 3: Light Green -> Cyan
            (3, 14, 14),  # Row 4: Cyan -> Light Blue
        )
        return bands[r]
    # Classic 80s Chrome
    bands = (
        (1, 14, 14),      # Row 0: White top bevel -> Light Blue upper sky
        (3, 3, 1),        # Row 1: Cyan sky -> White specular glare
        (1, 0, 8),        # Row 2: White glare -> Black horizon -> Warm Orange
        (8, 8, 7),        # Row 3: Warm Orange -> Bright Yellow gold
        (7, 7, 1),        # Row 4: Yellow gold -> White lower rim
    )
    return bands[r]


def _chrome_hires_row_color(rel_row: int, style: str) -> int:
    """Return single gleaming C64 chrome foreground color for one 8px character row in Hi-Res / Mixed mode."""
    r = max(0, min(4, rel_row))
    if style == "Cyber Neon":
        return (4, 1, 14, 3, 1)[r]
    if style == "Fire Gold":
        return (7, 1, 8, 7, 1)[r]
    if style == "Commodore Rainbow":
        return (10, 8, 7, 13, 3)[r]
    return (3, 1, 8, 7, 1)[r]  # Classic 80s Chrome


def _render_chrome_title_mask(
    title: str,
    x_min: int,
    x_max: int,
    y_top: int,
    y_bot: int,
    *,
    target_w: int,
    target_h: int,
    tracking_px: int = 2,
) -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    """Render a razor-sharp, chamfered 1980s arcade display title mask using `_TITLE_FONT_8X10`.

    Guarantees wide, symmetric strokes, crisp 45-degree beveled corners, and open inner
    counters (`B, D, O, 8, A, E, G, R`) at both 160x200 (Koala) and 320x200 (Hi-Res/Mixed).
    """
    clean = (title or "").strip().upper()
    avail_w = max(24, x_max - x_min)
    avail_h = max(12, y_bot - y_top)
    is_koala_grid = target_w <= 160

    # Choose optimal crisp bitmap display font & integer scale that fits cleanly inside avail_w x avail_h
    glyphs_8x10 = [_TITLE_FONT_8X10.get(ch, _TITLE_FONT_8X10[" "]) for ch in clean]
    units_8x10 = sum(len(g[0]) for g in glyphs_8x10)
    n_gaps = max(0, len(clean) - 1)

    use_8x10 = True
    sx = 1
    sy = max(1, min(3, avail_h // 10))
    gap = 2 if is_koala_grid else 4

    max_sx = 2 if is_koala_grid else 3
    chosen = False
    for cand_sx in range(max_sx, 0, -1):
        cand_gap = max(2 if is_koala_grid else 3, cand_sx + (1 if is_koala_grid else 2))
        if units_8x10 * cand_sx + n_gaps * cand_gap <= avail_w:
            sx = cand_sx
            gap = cand_gap
            chosen = True
            break
    if not chosen and units_8x10 + n_gaps <= avail_w:
        sx = 1
        gap = 1
        chosen = True

    if not chosen:
        # Very long title fallback: crisp 5x7 display glyphs scaled cleanly so every counter stays open
        use_8x10 = False
        fmap = _FONT_5X7
        glyphs_fb = [fmap.get(ch, fmap[" "]) for ch in clean]
        units_fb = sum(len(g[0]) for g in glyphs_fb)
        sy = max(1, min(4, avail_h // 7))
        sx = 2 if (units_fb * 2 + n_gaps * 2 <= avail_w) else 1
        gap = 2 if (units_fb * sx + n_gaps * 2 <= avail_w) else 1
        active_glyphs = glyphs_fb
        gh_base = 7
    else:
        active_glyphs = glyphs_8x10
        gh_base = 10

    tot_w = sum(len(g[0]) * sx for g in active_glyphs) + n_gaps * gap
    tot_h = gh_base * sy
    start_x = (x_min + x_max - tot_w) // 2
    start_y = (y_top + y_bot - tot_h) // 2

    mask = Image.new("L", (target_w, target_h), 0)
    mpx = mask.load()

    cur_x = start_x
    for g in active_glyphs:
        gw = len(g[0])
        gh = len(g)
        for gy in range(gh):
            row_s = g[gy]
            for gx in range(gw):
                if row_s[gx] != "#":
                    continue
                # Detect outer convex corners in the source glyph for smooth 45-degree arcade chamfers!
                up = gy > 0 and g[gy - 1][gx] == "#"
                dn = gy < gh - 1 and g[gy + 1][gx] == "#"
                lt = gx > 0 and row_s[gx - 1] == "#"
                rt = gx < gw - 1 and row_s[gx + 1] == "#"
                bx = cur_x + gx * sx
                by = start_y + gy * sy
                for dy in range(sy):
                    yy = by + dy
                    if not (0 <= yy < target_h):
                        continue
                    for dx in range(sx):
                        xx = bx + dx
                        if not (0 <= xx < target_w):
                            continue
                        # Trim outermost 1px corner on scaled convex corners when sy >= 3 & sx >= 2
                        if use_8x10 and sy >= 3 and sx >= 2:
                            if not up and not lt and dx == 0 and dy == 0 and dn and rt:
                                continue
                            if not up and not rt and dx == sx - 1 and dy == 0 and dn and lt:
                                continue
                            if not dn and not lt and dx == 0 and dy == sy - 1 and up and rt:
                                continue
                            if not dn and not rt and dx == sx - 1 and dy == sy - 1 and up and lt:
                                continue
                        mpx[xx, yy] = 255
        cur_x += gw * sx + gap

    bbox = mask.getbbox() or (x_min, y_top, x_max, y_bot)
    return mask, bbox


def _title_zone_320(config: LoadScreenConfig) -> Tuple[int, int, int, int]:
    """Return `(x_min, x_max, y_top, y_bot)` in 320x200 coordinates, never overlapping optional badges."""
    logo_box = _commodore_logo_cell_box(config.commodore_logo)
    x_min, x_max = 8, 312
    has_hdr = has_studio_header_bar(config)
    has_credit = bool(_effective_credit(config))
    has_sub = bool(_effective_subtitle(config))

    if config.title_position == "Bottom":
        if has_hdr:
            y_top, y_bot = (146, 176) if has_sub else (158, 188)
        else:
            y_top, y_bot = (138, 172) if (has_credit and has_sub) else (146, 180)
        if logo_box and logo_box[1] >= 16:
            if logo_box[0] < 20:
                x_min = (logo_box[0] + logo_box[2] + 1) * 8
            else:
                x_max = (logo_box[0] - 1) * 8
    elif config.title_position == "Center":
        y_top, y_bot = (82, 114) if has_hdr else (76, 114)
    else:  # Top
        if has_hdr:
            # Rows 4..7 (y=32..62 -> exact 30px letters at sy=3, plus 3D/shadow & row-8 showcase divider!)
            y_top, y_bot = 32, 62
        else:
            y_top, y_bot = 4, 38  # Rows 0..4 (exact 5 cell rows!)
            if logo_box and logo_box[1] == 0:
                if logo_box[0] < 20:
                    x_min = (logo_box[0] + logo_box[2] + 1) * 8
                else:
                    x_max = (logo_box[0] - 1) * 8
    return (x_min, x_max, y_top, y_bot)


def _showcase_divider_color_for_cell(cx: int, *, footer: bool = False) -> int:
    """Return strictly cell-aligned C64 color index for the sleek showcase divider bar."""
    if footer:
        # Footer divider: Light Blue (14) -> Cyan (3) -> White (1) -> Cyan (3) -> Light Blue (14)
        if cx < 10 or cx >= 30:
            return 14
        if cx < 15 or cx >= 25:
            return 3
        return 1
    # Title divider: Dark Gray (11) -> Orange (8) -> White (1) -> Orange (8) -> Dark Gray (11)
    if cx < 10 or cx >= 30:
        return 11
    if cx < 15 or cx >= 25:
        return 8
    return 1


def _stamp_c64_header_bar(
    rows: List[List[int]],
    config: LoadScreenConfig,
    *,
    is_hires: bool,
    bg_idx: int = 0,
) -> Set[int]:
    """Stamp the top showcase header bar (Rows 0..3, y=0..31) with 0 hardware clashes.

    Independently controlled via checkboxes:
      - `show_made_on_badge`: Left wing (`MADE ON` white + `C64U STUDIO` cyan + top/bottom rules)
      - `show_header_c64_logo`: Center exact geometric Commodore C= logo (Light Blue C + Red/Lt-Blue pennants)
      - `show_made_for_u_badge`: Right wing (`MADE FOR U` yellow + 5-color C64 rainbow stripe bar + rules)
    """
    if not has_studio_header_bar(config):
        return set()

    h = len(rows)
    w = len(rows[0]) if h else 0
    if h < 32 or w == 0:
        return set()

    cell_w = 8 if is_hires else 4
    # Solid jet-black header backdrop across Rows 0..3 (y=0..31)
    for y in range(32):
        r_y = rows[y]
        for x in range(w):
            r_y[x] = 0

    def _pick_header_font(txt: str, max_px: int) -> Tuple[Dict[str, Tuple[str, ...]], int, int]:
        n = max(1, len(txt))
        if is_hires:
            if n * 7 - 2 <= max_px:
                return (_FONT_5X7, 7, 2)
            if n * 6 - 1 <= max_px:
                return (_FONT_5X7, 7, 1)
            if n * 5 - 1 <= max_px:
                return (_FONT_4X6, 6, 1)
            return (_FONT_3X5, 5, 1)
        if n * 5 - 1 <= max_px:
            return (_FONT_4X6, 6, 1)
        return (_FONT_3X5, 5, 1)

    # 1. Top-Left Wing: "MADE ON" (white) / "C64U STUDIO" (cyan) with Cyan top & Light-Blue bottom rules
    if config.show_made_on_badge:
        lx0 = 1 * cell_w
        lx1 = 16 * cell_w
        l_mid = (lx0 + lx1) // 2
        l_max = (lx1 - lx0) - (4 if is_hires else 2)
        for x in range(lx0, lx1):
            rows[2][x] = 3    # Row 0: Cyan top accent rule
            rows[28][x] = 14  # Row 3: Light Blue bottom accent rule
        top_txt = (config.made_on_top_text or "MADE ON").strip().upper()
        bot_txt = (config.made_on_bottom_text or "C64U STUDIO").strip().upper()
        if top_txt:
            fm, gh, gap = _pick_header_font(top_txt, l_max)
            _draw_bitmap_text_on_indices(rows, top_txt, l_mid, 8 + max(0, (8 - gh) // 2), 1, font_map=fm, gap=gap)
        if bot_txt:
            fm, gh, gap = _pick_header_font(bot_txt, l_max)
            _draw_bitmap_text_on_indices(rows, bot_txt, l_mid, 16 + max(0, (8 - gh) // 2), 3, font_map=fm, gap=gap)

    # 2. Top-Center: Mathematically exact Commodore C= Logo (cells cx=17..22, cy=0..3)
    if config.show_header_c64_logo:
        cx_px0 = 17 * cell_w
        pennant_x0 = 20 * cell_w
        aspect_x = 1.0 if is_hires else 0.5
        ring_cx = cx_px0 + 1.68 * cell_w
        ring_cy = 15.5
        r_out = 12.6
        r_in = 5.9
        cut_dx = 2.6
        cut_half_y = 6.0

        for y in range(2, 30):
            dy = (y + 0.5) - ring_cy
            r_y = rows[y]
            cy_row = y // 8
            for x in range(cx_px0, 23 * cell_w):
                dx = ((x + 0.5) - ring_cx) / aspect_x
                dist = math.hypot(dx, dy)
                in_ring = (r_in <= dist <= r_out) and not (dx > cut_dx and abs(dy) < cut_half_y)
                # Keep C-ring strictly left of pennant cell column on Row 1 so Hi-Res Row 1 cells stay 2-color!
                if in_ring and not (cy_row == 1 and x >= pennant_x0):
                    r_y[x] = 14  # Light Blue C-ring

                # Top Red (2) pennant strictly inside Row 1 (y=9..14), cx=20..22
                if 9 <= y <= 14 and x >= pennant_x0:
                    t = (y - 9) / 5.0
                    right_x = pennant_x0 + int(round((2.65 - 0.65 * t) * cell_w))
                    if x < right_x:
                        r_y[x] = 2

                # Bottom Light Blue (14) pennant strictly inside Row 2 (y=17..22), cx=20..22
                if 17 <= y <= 22 and x >= pennant_x0:
                    t = (y - 17) / 5.0
                    right_x = pennant_x0 + int(round((2.00 + 0.65 * t) * cell_w))
                    if x < right_x:
                        r_y[x] = 14

    # 3. Top-Right Wing: "MADE FOR U" (yellow) + 5-color C64 stripe bar (Red, Orange, Yellow, Green, Cyan)
    if config.show_made_for_u_badge:
        rx0 = 24 * cell_w
        rx1 = 39 * cell_w
        r_mid = (rx0 + rx1) // 2
        r_max = (rx1 - rx0) - (4 if is_hires else 2)
        for x in range(rx0, rx1):
            rows[2][x] = 3    # Row 0: Cyan top accent rule
            rows[28][x] = 14  # Row 3: Light Blue bottom accent rule
        u_txt = (config.made_for_u_text or "MADE FOR U").strip().upper()
        if u_txt:
            fm, gh, gap = _pick_header_font(u_txt, r_max)
            _draw_bitmap_text_on_indices(rows, u_txt, r_mid, 8 + max(0, (8 - gh) // 2), 7, font_map=fm, gap=gap)
        # 5 equal cell-aligned C64 color blocks (2 cells each = cx=26..35, y=17..22 -> strictly 2 colors per cell!)
        stripe_colors = (2, 8, 7, 5, 3)  # Red, Orange, Yellow, Green, Cyan
        for idx, col_i in enumerate(stripe_colors):
            sx0 = (26 + idx * 2) * cell_w
            sx1 = sx0 + 2 * cell_w
            for y in range(17, 23):
                r_y = rows[y]
                for x in range(sx0, sx1):
                    r_y[x] = col_i

    _ = bg_idx
    return set(range(0, 160))  # All 40x4 cells in rows 0..3


def _draw_rgb_header_bar(img: Image.Image, config: LoadScreenConfig) -> None:
    """Draw the matching 320x200 RGB top showcase header bar for the pre-quantization composite view."""
    if not has_studio_header_bar(config):
        return
    # Reuse the exact C64 pixel-index renderer and blit directly in exact C64 palette RGB!
    tmp_rows = [[0] * 320 for _ in range(32)]
    _stamp_c64_header_bar(tmp_rows, config, is_hires=True, bg_idx=0)
    px = img.load()
    pal = C64_PALETTE_RGB
    for y in range(32):
        r_y = tmp_rows[y]
        for x in range(320):
            px[x, y] = pal[r_y[x]]


def _stamp_c64_chrome_title(
    rows: List[List[int]],
    config: LoadScreenConfig,
    *,
    is_hires: bool,
    bg_idx: int = 0,
) -> Set[int]:
    """Stamp a razor-sharp, 100% hardware-legal 1980s metallic chrome title onto C64 pixel rows.

    Honors `config.title_3d` (chunky 3D bevel extrusion) and `config.title_shadow` (offset drop shadow),
    plus the sleek showcase horizontal divider beneath the top title when the studio header bar is active.
    """
    title = (config.title_text or "").strip().upper()
    if not title or config.chrome_style == "Off":
        return set()

    h = len(rows)
    w = len(rows[0]) if h else 0
    cell_w = 8 if is_hires else 4
    x_min_320, x_max_320, y_top, y_bot = _title_zone_320(config)
    x_min = x_min_320 if is_hires else (x_min_320 // 2)
    x_max = x_max_320 if is_hires else (x_max_320 // 2)
    has_showcase_band = has_studio_header_bar(config) and config.title_position == "Top"
    use_3d = bool(config.title_3d)
    use_shadow = bool(config.title_shadow)

    mask, bbox = _render_chrome_title_mask(
        title,
        x_min,
        x_max,
        y_top,
        y_bot,
        target_w=w,
        target_h=h,
        tracking_px=3 if is_hires else 2,
    )
    if mask.getbbox() is None:
        return set()
    mpx = mask.load()
    bx0, by0, bx1, by1 = bbox
    span_h = max(1, by1 - by0)
    row_base = by0 // 8
    horizon_y = by0 + int(span_h * 0.50)

    # Clear solid jet-black title band (Rows 4..8, y=32..71) when top showcase header is active
    if has_showcase_band:
        for y in range(32, min(h, 72)):
            r_y = rows[y]
            for x in range(w):
                r_y[x] = 0

    # Track pixels belonging to the title (foreground + outline + 3D + shadow) so cell legalizer preserves them
    owned = bytearray(w * h)

    if is_hires:
        # Strict 2-color per 8x8 cell Hi-Res/Mixed title:
        # When showcase band is active, clamp 3D/shadow to y < 64 so Row 8 (y=64..71) holds the crisp multi-color divider!
        eff_y_limit = 64 if has_showcase_band else h
        ext_pad = (5 if (use_3d and use_shadow) else (3 if (use_3d or use_shadow) else 1))
        cy_min = max(0, (by0 - 1) // 8)
        cy_max = min(24, (min(eff_y_limit - 1, by1 + ext_pad)) // 8)
        cx_min = max(0, (bx0 - 2) // 8)
        cx_max = min(39, (bx1 + ext_pad + 1) // 8)

        if has_showcase_band:
            clean_bg = 0
        else:
            dark_counts: Dict[int, int] = {}
            tot_bg_px = 0
            for y in range(cy_min * 8, (cy_max + 1) * 8):
                r_y = rows[y]
                for x in range(cx_min * 8, (cx_max + 1) * 8):
                    if mpx[x, y] == 0:
                        tot_bg_px += 1
                        c = r_y[x]
                        if c in (0, 6, 4, 2, 9, 11):
                            dark_counts[c] = dark_counts.get(c, 0) + 1
            dark_tot = sum(dark_counts.values())
            if tot_bg_px > 0 and (dark_tot / tot_bg_px) >= 0.72 and dark_counts:
                clean_bg = max(dark_counts, key=lambda c: dark_counts[c])
            else:
                clean_bg = 0

        # Precompute 3D extrusion & drop-shadow masks inside eff_y_limit
        ext_mask = bytearray(w * h)
        shd_mask = bytearray(w * h)
        if use_3d:
            for y in range(max(0, by0), min(eff_y_limit, by1 + 4)):
                row_off = y * w
                for x in range(max(0, bx0), min(w, bx1 + 4)):
                    if mpx[x, y] > 0:
                        continue
                    # 1px dark bevel groove at (+1, +1) separates solid face from 3D extruded wall
                    if x >= 1 and y >= 1 and mpx[x - 1, y - 1] > 0:
                        continue
                    for d in (2, 3):
                        if x >= d and y >= d and mpx[x - d, y - d] > 0:
                            if ((x + y) & 1) == 0:
                                ext_mask[row_off + x] = 1
                            break
        if use_shadow:
            s_offsets = ((4, 4), (5, 5)) if use_3d else ((2, 3), (3, 4))
            for y in range(max(0, by0), min(eff_y_limit, by1 + 6)):
                row_off = y * w
                for x in range(max(0, bx0), min(w, bx1 + 6)):
                    if mpx[x, y] > 0 or ext_mask[row_off + x]:
                        continue
                    # Keep 1px gap from letter face so shadow reads unmistakably as a floating drop shadow
                    if not use_3d and x >= 1 and y >= 1 and mpx[x - 1, y - 1] > 0:
                        continue
                    for ox, oy in s_offsets:
                        if x >= ox and y >= oy and mpx[x - ox, y - oy] > 0:
                            if (x & 1) == 0 and (y & 1) == 0:
                                shd_mask[row_off + x] = 1
                            break

        # Clear every 8x8 cell touched by title / 3D / shadow to clean_bg so ZERO 3rd-color clash occurs!
        touched_cells: Set[int] = set()
        for cy in range(cy_min, cy_max + 1):
            y0_c = cy * 8
            for cx in range(cx_min, cx_max + 1):
                x0_c = cx * 8
                has_fg = False
                for y in range(y0_c, min(eff_y_limit, y0_c + 8)):
                    row_off = y * w
                    for x in range(x0_c, x0_c + 8):
                        if mpx[x, y] > 0 or ext_mask[row_off + x] or shd_mask[row_off + x]:
                            has_fg = True
                            break
                    if has_fg:
                        break
                if has_fg:
                    touched_cells.add(cy * 40 + cx)
                    for y in range(y0_c, y0_c + 8):
                        r_y = rows[y]
                        for x in range(x0_c, x0_c + 8):
                            r_y[x] = clean_bg

        # Stamp 3D extrusion, drop shadow, and solid chrome face using the cell row's single legal fg_col!
        for y in range(max(0, by0), min(eff_y_limit, by1 + ext_pad + 1)):
            r_y = rows[y]
            row_off = y * w
            rel_row = max(0, min(4, (y // 8) - row_base))
            fg_col = _chrome_hires_row_color(rel_row, config.chrome_style)
            is_horizon_cut = (y == horizon_y)
            for x in range(max(0, bx0), min(w, bx1 + ext_pad + 1)):
                if mpx[x, y] > 0:
                    if is_horizon_cut and 0 < x < w - 1 and mpx[x - 1, y] > 0 and mpx[x + 1, y] > 0:
                        r_y[x] = clean_bg
                    else:
                        r_y[x] = fg_col
                elif ext_mask[row_off + x] or shd_mask[row_off + x]:
                    r_y[x] = fg_col

        # Stamp sleek cell-aligned multi-color showcase divider across Row 8 (y=68)
        if has_showcase_band:
            for cx in range(2, 38):
                d_col = _showcase_divider_color_for_cell(cx, footer=False)
                for x in range(cx * 8, (cx + 1) * 8):
                    rows[68][x] = d_col
            for cy in range(4, 9):
                for cx in range(40):
                    touched_cells.add(cy * 40 + cx)
        return touched_cells

    # --- KOALA MODE (160x200): Optional 3D Extrusion + Optional Drop Shadow + 1px Outline + Chrome ---
    on_black_bg = has_showcase_band or (bg_idx == 0)
    # Color choices for 3D extrusion & drop shadow (high contrast on black showcase band vs colorful sky):
    # - 3D extrusion attached to letter: Medium Gray (12) on upper step + Dark Gray (11) on deeper step
    # - Drop shadow offset below/right: Dark Gray (11) on black bg (so it's clearly visible!), Black (0) on colorful art
    shadow_col = 11 if on_black_bg else 0
    y_clamp = 67 if has_showcase_band else h

    # 1a. Optional Drop Shadow (deepest layer)
    if use_shadow:
        shd_offsets = ((2, 3), (2, 4)) if use_3d else ((1, 2), (1, 3), (2, 3))
        for y in range(max(0, by0), min(y_clamp, by1 + 5)):
            r_y = rows[y]
            row_off = y * w
            for x in range(max(0, bx0), min(w, bx1 + 3)):
                if mpx[x, y] > 0:
                    continue
                # On black bg without 3D, leave 1px gap so floating drop shadow clearly separates from letter!
                if on_black_bg and not use_3d and x >= 1 and y >= 1 and mpx[x - 1, y - 1] > 0:
                    continue
                hit_shd = False
                for ox, oy in shd_offsets:
                    if x >= ox and y >= oy and mpx[x - ox, y - oy] > 0:
                        hit_shd = True
                        break
                if hit_shd:
                    r_y[x] = shadow_col
                    owned[row_off + x] = 1

    # 1b. Optional 3D Extruded Bevel Depth (solid chunky bevel directly behind/under letters)
    if use_3d:
        for y in range(max(0, by0), min(y_clamp, by1 + 3)):
            r_y = rows[y]
            row_off = y * w
            for x in range(max(0, bx0), min(w, bx1 + 3)):
                if mpx[x, y] > 0:
                    continue
                if x >= 1 and y >= 1 and mpx[x - 1, y - 1] > 0:
                    r_y[x] = 12  # Medium Gray upper 3D bevel wall
                    owned[row_off + x] = 1
                elif (x >= 1 and y >= 2 and mpx[x - 1, y - 2] > 0) or (
                    x >= 2 and y >= 2 and mpx[x - 2, y - 2] > 0
                ):
                    r_y[x] = 11  # Dark Gray deeper 3D extrusion base
                    owned[row_off + x] = 1

    # 1c. Crisp 1px Black outline around letter face (only where not already covered by 3D bevel)
    if not on_black_bg or (not use_3d and not use_shadow):
        for y in range(max(0, by0 - 1), min(y_clamp, by1 + 2)):
            r_y = rows[y]
            row_off = y * w
            for x in range(max(0, bx0 - 1), min(w, bx1 + 2)):
                if mpx[x, y] > 0 or owned[row_off + x]:
                    continue
                is_edge = False
                for oy in (-1, 0, 1):
                    ny = y + oy
                    if 0 <= ny < h:
                        for ox in (-1, 0, 1):
                            nx = x + ox
                            if 0 <= nx < w and mpx[nx, ny] > 0:
                                is_edge = True
                                break
                    if is_edge:
                        break
                if is_edge:
                    r_y[x] = 0
                    owned[row_off + x] = 1

    # 2. Fill letters with strictly row-harmonized C64 chrome bands + top bevel highlight + horizon split
    for y in range(max(0, by0), min(h, by1)):
        r_y = rows[y]
        row_off = y * w
        cy = y // 8
        rel_row = max(0, min(4, cy - row_base))
        y_in_cell = y & 7
        top_c, mid_c, bot_c = _chrome_koala_row_colors(rel_row, config.chrome_style)
        if y_in_cell <= 1:
            band_c = top_c
        elif y_in_cell <= 4:
            band_c = mid_c
        else:
            band_c = bot_c
        if rel_row == 2 and mid_c == 0:
            if y_in_cell <= 2:
                band_c = top_c
            elif y_in_cell <= 4:
                band_c = 0
            else:
                band_c = bot_c

        for x in range(max(0, bx0), min(w, bx1)):
            if mpx[x, y] > 0:
                if y > 0 and mpx[x, y - 1] == 0:
                    r_y[x] = top_c
                else:
                    r_y[x] = band_c
                owned[row_off + x] = 1

    # 3. Anchor one crisp specular star glint strictly on a real foreground pixel in row 1 (where White 1 is legal!)
    glint_y = min(by1 - 2, max(by0 + 1, (row_base + 1) * 8 + 4))
    if 1 <= glint_y < h - 1:
        for gx in range(bx0 + max(1, (bx1 - bx0) // 8), min(w - 1, bx1 - 1)):
            if mpx[gx, glint_y] > 0 and mpx[gx - 1, glint_y] > 0 and mpx[gx + 1, glint_y] > 0:
                rows[glint_y][gx] = 1
                rows[glint_y][gx - 1] = 1
                rows[glint_y][gx + 1] = 1
                owned[glint_y * w + gx] = 1
                owned[glint_y * w + gx - 1] = 1
                owned[glint_y * w + gx + 1] = 1
                if mpx[gx, glint_y - 1] > 0:
                    rows[glint_y - 1][gx] = 1
                    owned[(glint_y - 1) * w + gx] = 1
                if mpx[gx, glint_y + 1] > 0:
                    rows[glint_y + 1][gx] = 1
                    owned[(glint_y + 1) * w + gx] = 1
                break

    # 3b. Sleek cell-aligned multi-color showcase divider below the Top title (Row 8, y=69)
    if has_showcase_band and h >= 72:
        for cx in range(2, 38):
            d_col = _showcase_divider_color_for_cell(cx, footer=False)
            for x in range(cx * cell_w, (cx + 1) * cell_w):
                rows[69][x] = d_col
                owned[69 * w + x] = 1

    # 4. STRICT KOALA CELL LEGALIZER: Ensure every 4x8 cell touched by the title has <= 3 non-BG colors
    #    with 100% priority given to letter face -> 3D -> shadow -> background!
    dist2 = _PALETTE_LAB_DIST2
    covered: Set[int] = set()
    cy_min = 4 if has_showcase_band else max(0, (by0 - 1) // 8)
    cy_max = 8 if has_showcase_band else min(24, (by1 + 4) // 8)
    cx_min = 0 if has_showcase_band else max(0, (bx0 - 1) // cell_w)
    cx_max = 39 if has_showcase_band else min(39, (bx1 + 3) // cell_w)

    for cy in range(cy_min, cy_max + 1):
        y0_c = cy * 8
        for cx in range(cx_min, cx_max + 1):
            x0_c = cx * cell_w
            face_non_bg: Dict[int, int] = {}
            extra_non_bg: Dict[int, int] = {}
            bg_non_bg: Dict[int, int] = {}
            has_owned = has_showcase_band
            for y in range(y0_c, y0_c + 8):
                r_y = rows[y]
                row_off = y * w
                for x in range(x0_c, x0_c + cell_w):
                    c = r_y[x]
                    if owned[row_off + x]:
                        has_owned = True
                        if c != bg_idx:
                            if mpx[x, y] > 0:
                                face_non_bg[c] = face_non_bg.get(c, 0) + 1
                            else:
                                extra_non_bg[c] = extra_non_bg.get(c, 0) + 1
                    else:
                        if c != bg_idx:
                            bg_non_bg[c] = bg_non_bg.get(c, 0) + 1
            if not has_owned:
                continue
            covered.add(cy * 40 + cx)
            all_non_bg = set(face_non_bg) | set(extra_non_bg) | set(bg_non_bg)
            if len(all_non_bg) > 3:
                # Prioritize letter face colors first, then 3D/shadow/divider colors, then background
                allowed_non_bg: List[int] = []
                for bucket in (face_non_bg, extra_non_bg, bg_non_bg):
                    for col_c in sorted(bucket, key=lambda c: (-bucket[c], c)):
                        if col_c not in allowed_non_bg:
                            allowed_non_bg.append(col_c)
                            if len(allowed_non_bg) >= 3:
                                break
                    if len(allowed_non_bg) >= 3:
                        break
                allowed = [bg_idx] + allowed_non_bg
                for y in range(y0_c, y0_c + 8):
                    r_y = rows[y]
                    row_off = y * w
                    for x in range(x0_c, x0_c + cell_w):
                        c = r_y[x]
                        if c not in allowed:
                            r_y[x] = min(allowed, key=lambda a: dist2[c][a])
    return covered


def _pick_banner_font(text: str, max_w: int, *, is_hires: bool) -> Tuple[Dict[str, Tuple[str, ...]], int, int]:
    """Select the sharpest pixel bitmap font whose rendered width fits cleanly inside `max_w`."""
    if is_hires:
        if len(text) * 6 - 1 <= max_w:
            return (_FONT_5X7, 5, 7)
        if len(text) * 5 - 1 <= max_w:
            return (_FONT_4X6, 4, 6)
        return (_FONT_3X5, 3, 5)
    if len(text) * 5 - 1 <= max_w:
        return (_FONT_4X6, 4, 6)
    return (_FONT_3X5, 3, 5)


def _stamp_c64_subtitle_banner(
    rows: List[List[int]],
    config: LoadScreenConfig,
    *,
    is_hires: bool,
    bg_idx: int,
) -> Set[int]:
    """Stamp 100% legible, cell-aligned, ZERO-CLASH credit & bottom prompt lines.

    When the top showcase header bar is active (or `show_bottom_prompt` is enabled), renders the sleek
    full-width multi-color-divider + white-text footer bar (`PRESS ANY KEY OR FIRE TO START`) on rows 23..24.
    """
    credit = _effective_credit(config)
    sub = _effective_subtitle(config)
    if not credit and not sub:
        return set()

    h = len(rows)
    w = len(rows[0]) if h else 0
    cell_w = 8 if is_hires else 4
    pad_px = 12 if is_hires else 6
    max_text_w = w - pad_px * 2 - cell_w * 2

    # Showcase Footer Bar (Rows 23..24): exact multi-color accent divider + crisp white prompt text!
    if has_studio_header_bar(config) and sub and not credit:
        row_top = 23
        y0 = row_top * 8  # 184
        y1 = min(h, y0 + 16)  # 200
        for y in range(y0, y1):
            r_y = rows[y]
            for x in range(w):
                r_y[x] = 0

        # Row 23 (y=187): Cell-aligned multi-color divider (Lt-Blue -> Cyan -> White -> Cyan -> Lt-Blue) + end caps
        div_y = y0 + 3  # 187
        for cx in range(1, 39):
            d_col = _showcase_divider_color_for_cell(cx, footer=True)
            for x in range(cx * cell_w, (cx + 1) * cell_w):
                rows[div_y][x] = d_col
        # Crisp 3px-tall square end-caps at left & right ends of divider
        cap_w = 2 if is_hires else 1
        lx_cap = 1 * cell_w
        rx_cap = 39 * cell_w - cap_w
        for dy_cap in (-1, 0, 1):
            yy = div_y + dy_cap
            if y0 <= yy < y1:
                for dx_cap in range(cap_w):
                    rows[yy][lx_cap + dx_cap] = 14
                    rows[yy][rx_cap + dx_cap] = 14

        # Row 24 (y=192..199): Crisp centered White (1) prompt text
        footer_max_w = w - (12 if is_hires else 6)
        n = max(1, len(sub))
        if is_hires:
            if n * 7 - 2 <= footer_max_w:
                fmap, gh, gap = (_FONT_5X7, 7, 2)
            elif n * 6 - 1 <= footer_max_w:
                fmap, gh, gap = (_FONT_5X7, 7, 1)
            elif n * 5 - 1 <= footer_max_w:
                fmap, gh, gap = (_FONT_4X6, 6, 1)
            else:
                fmap, gh, gap = (_FONT_3X5, 5, 1)
        else:
            if n * 5 - 1 <= footer_max_w:
                fmap, gh, gap = (_FONT_4X6, 6, 1)
            else:
                fmap, gh, gap = (_FONT_3X5, 5, 1)
        text_y = y0 + 8 + max(0, (8 - gh) // 2)
        _draw_bitmap_text_on_indices(rows, sub, w // 2, text_y, 1, font_map=fmap, gap=gap)

        return set(range(row_top * 40, min(1000, (row_top + 2) * 40)))

    banner_bg = 0 if is_hires else bg_idx
    credit_fg = 3   # C64 Cyan ($03) — crisp technical credit badge above subtitle
    sub_fg = 7      # C64 Yellow ($07) — classic bright arcade prompt
    rule_col = 7 if is_hires else 3

    covered: Set[int] = set()

    if credit and sub:
        # Clean 3-row cell-aligned stack: Row A = Credit ("BUILT WITH C64U-STUDIO"), Rows B..C = Subtitle ("PRESS ANY KEY")
        row_top = 0 if (config.title_position == "Bottom" and not has_studio_header_bar(config)) else 22
        f_cred, gw_c, gh_c = _pick_banner_font(credit, max_text_w, is_hires=is_hires)
        f_sub, gw_s, gh_s = _pick_banner_font(sub, max_text_w, is_hires=is_hires)
        w_cred = len(credit) * (gw_c + 1) - 1
        w_sub = len(sub) * (gw_s + 1) - 1
        span_w = max(w_cred, w_sub)

        cx_start = max(1, ((w - span_w) // 2 - pad_px) // cell_w)
        cx_end = min(39, ((w + span_w) // 2 + pad_px + cell_w - 1) // cell_w)
        if cx_end <= cx_start:
            cx_start, cx_end = 1, 39
        bx0 = cx_start * cell_w
        bx1 = cx_end * cell_w

        y0 = row_top * 8
        y1 = y0 + 24

        # Solid cell-aligned dark backdrop across all 3 rows (0 background clashes!)
        for y in range(y0, y1):
            r_y = rows[y]
            for x in range(bx0, bx1):
                r_y[x] = banner_bg

        # Row A (8px tall, e.g. Row 22): Credit line ("BUILT WITH C64U-STUDIO") — strictly 2 colors (bg + Cyan)!
        cred_y = y0 + max(0, (8 - gh_c) // 2)
        _draw_bitmap_text_on_indices(rows, credit, (bx0 + bx1) // 2, cred_y, credit_fg, font_map=f_cred)

        # Rows B..C (16px tall, e.g. Rows 23..24): Framed Subtitle ("PRESS ANY KEY") — strictly 2 colors in Hi-Res, 3 in Koala!
        sub_y0 = y0 + 8
        sub_y1 = y0 + 24
        for x in range(bx0 + 1, bx1 - 1):
            rows[sub_y0 + 1][x] = rule_col
            rows[sub_y1 - 2][x] = rule_col
        sub_ty = sub_y0 + (16 - gh_s) // 2
        _draw_bitmap_text_on_indices(rows, sub, (bx0 + bx1) // 2, sub_ty, sub_fg, font_map=f_sub)

        for cy in (row_top, row_top + 1, row_top + 2):
            for cx in range(cx_start, cx_end):
                covered.add(cy * 40 + cx)
        return covered

    # Single-line mode (only credit OR only subtitle is set): crisp 2-row banner
    line_txt = sub or credit
    line_fg = sub_fg if sub else credit_fg
    row_top = 0 if config.title_position == "Bottom" else 23
    y0 = row_top * 8
    y1 = y0 + 16
    fmap, gw, gh = _pick_banner_font(line_txt, max_text_w, is_hires=is_hires)
    text_w = len(line_txt) * (gw + 1) - 1
    cx_start = max(1, ((w - text_w) // 2 - pad_px) // cell_w)
    cx_end = min(39, ((w + text_w) // 2 + pad_px + cell_w - 1) // cell_w)
    if cx_end <= cx_start:
        cx_start, cx_end = 1, 39
    bx0 = cx_start * cell_w
    bx1 = cx_end * cell_w

    for y in range(y0, y1):
        r_y = rows[y]
        for x in range(bx0, bx1):
            r_y[x] = banner_bg
    for x in range(bx0 + 1, bx1 - 1):
        rows[y0 + 1][x] = rule_col
        rows[y1 - 2][x] = rule_col
    text_y = y0 + (16 - gh) // 2
    _draw_bitmap_text_on_indices(rows, line_txt, (bx0 + bx1) // 2, text_y, line_fg, font_map=fmap)

    for cy in (row_top, row_top + 1):
        for cx in range(cx_start, cx_end):
            covered.add(cy * 40 + cx)
    return covered


def _artwork_viewport_y_bounds(config: LoadScreenConfig) -> Tuple[int, int]:
    """Return `(y0, y1)` in 200px vertical coordinates for framing source artwork cleanly."""
    if not has_studio_header_bar(config):
        return (0, 200)
    has_title = bool((config.title_text or "").strip()) and config.chrome_style != "Off"
    y0 = 72 if (has_title and config.title_position == "Top") else 32
    y1 = 184 if _effective_subtitle(config) else 200
    return (y0, y1)


def _prepare_artwork_base(source: Image.Image, config: LoadScreenConfig, size: Tuple[int, int]) -> Image.Image:
    """Center-crop source artwork cleanly into the active viewport and apply brightness/contrast/saturation."""
    tw, th = size
    rgb = source.convert("RGB")
    sw, sh = rgb.size
    vy0, vy1 = _artwork_viewport_y_bounds(config)
    # Scale viewport bounds proportionally if size != 200
    py0 = int(round(vy0 * th / 200.0))
    py1 = int(round(vy1 * th / 200.0))
    vh = max(16, py1 - py0)

    # Display aspect ratio: 320px wide by (vy1 - vy0) px tall
    target_ar = 320.0 / max(1.0, float(vy1 - vy0))
    src_ar = sw / max(1, sh)
    if src_ar > target_ar + 0.01:
        new_w = int(sh * target_ar)
        x0 = (sw - new_w) // 2
        rgb = rgb.crop((x0, 0, x0 + new_w, sh))
    elif src_ar < target_ar - 0.01:
        new_h = int(sw / target_ar)
        y0 = (sh - new_h) // 2
        rgb = rgb.crop((0, y0, sw, y0 + new_h))

    fitted = rgb.resize((tw, vh), Image.Resampling.LANCZOS)
    if abs(config.brightness - 1.0) > 0.01:
        fitted = ImageEnhance.Brightness(fitted).enhance(config.brightness)
    if abs(config.contrast - 1.0) > 0.01:
        fitted = ImageEnhance.Contrast(fitted).enhance(config.contrast)
    if abs(config.saturation - 1.0) > 0.01:
        fitted = ImageEnhance.Color(fitted).enhance(config.saturation)

    if py0 == 0 and py1 == th:
        return fitted
    canvas = Image.new("RGB", (tw, th), (0, 0, 0))
    canvas.paste(fitted, (0, py0))
    return canvas


def _chrome_gradient_color(t: float, style: str) -> Tuple[int, int, int]:
    """Return 1980s airbrushed metallic chrome RGB color at vertical normalized height t in [0..1]."""
    t = max(0.0, min(1.0, t))
    if style == "Cyber Neon":
        stops = [
            (0.00, (55, 25, 130)),
            (0.28, (215, 70, 230)),
            (0.46, (255, 255, 255)),
            (0.53, (25, 18, 70)),
            (0.70, (70, 195, 230)),
            (1.00, (240, 255, 255)),
        ]
    elif style == "Fire Gold":
        stops = [
            (0.00, (255, 255, 230)),
            (0.28, (255, 230, 95)),
            (0.48, (255, 255, 255)),
            (0.56, (125, 45, 18)),
            (0.76, (245, 135, 35)),
            (1.00, (255, 235, 120)),
        ]
    elif style == "Commodore Rainbow":
        stops = [
            (0.00, (220, 65, 55)),
            (0.22, (235, 145, 55)),
            (0.45, (245, 235, 115)),
            (0.52, (255, 255, 255)),
            (0.72, (115, 210, 110)),
            (1.00, (95, 165, 235)),
        ]
    else:
        stops = [
            (0.00, (48, 64, 168)),
            (0.24, (118, 200, 235)),
            (0.45, (255, 255, 255)),
            (0.51, (38, 22, 48)),
            (0.62, (165, 88, 38)),
            (0.84, (245, 195, 85)),
            (1.00, (255, 250, 210)),
        ]

    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            f = (t - t0) / max(1e-6, t1 - t0)
            return (
                int(c0[0] + (c1[0] - c0[0]) * f),
                int(c0[1] + (c1[1] - c0[1]) * f),
                int(c0[2] + (c1[2] - c0[2]) * f),
            )
    return stops[-1][1]


def composite_load_screen(source: Image.Image, config: LoadScreenConfig) -> Image.Image:
    """Composite source artwork + showcase header badges + 3D/shadowed 1980s chrome title + crisp footer (320x200 RGB)."""
    base = _prepare_artwork_base(source, config, (320, 200))
    canvas = base.convert("RGBA")

    if config.arcade_frame:
        fdraw = ImageDraw.Draw(canvas)
        fdraw.rectangle([1, 1, 318, 198], outline=(112, 164, 178, 235), width=2)
        fdraw.rectangle([4, 4, 315, 195], outline=(245, 230, 120, 200), width=1)

    has_hdr = has_studio_header_bar(config)
    has_showcase_title_band = has_hdr and config.title_position == "Top"

    # 1. Non-overlapping gleaming 1980s chrome title (with optional 3D extrusion & drop shadow)
    title = (config.title_text or "").strip().upper()
    if title and config.chrome_style != "Off":
        if has_showcase_title_band:
            tdraw = ImageDraw.Draw(canvas)
            tdraw.rectangle([0, 32, 319, 71], fill=(0, 0, 0, 255))
        x_min, x_max, y_top, y_bot = _title_zone_320(config)
        mask, bbox = _render_chrome_title_mask(
            title, x_min, x_max, y_top, y_bot, target_w=320, target_h=200, tracking_px=3
        )
        bx0, by0, bx1, by1 = bbox
        span_h = max(1, by1 - by0)
        mpx = mask.load()
        y_cap = 67 if has_showcase_title_band else 200

        # 1a. Optional Drop Shadow
        if config.title_shadow:
            shd_layer = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
            spx = shd_layer.load()
            shd_rgba = (68, 68, 68, 235) if has_showcase_title_band else (0, 0, 0, 220)
            s_offsets = ((4, 4), (5, 5)) if config.title_3d else ((2, 3), (3, 4))
            for y in range(max(0, by0), min(y_cap, by1 + 6)):
                for x in range(max(0, bx0), min(320, bx1 + 6)):
                    if mpx[x, y] > 0:
                        continue
                    for ox, oy in s_offsets:
                        if x >= ox and y >= oy and mpx[x - ox, y - oy] > 0:
                            spx[x, y] = shd_rgba
                            break
            canvas.alpha_composite(shd_layer)

        # 1b. Optional 3D Extruded Bevel Depth
        if config.title_3d:
            ext_layer = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
            epx = ext_layer.load()
            for y in range(max(0, by0), min(y_cap, by1 + 4)):
                for x in range(max(0, bx0), min(320, bx1 + 4)):
                    if mpx[x, y] > 0:
                        continue
                    if (x >= 1 and y >= 1 and mpx[x - 1, y - 1] > 0) or (
                        x >= 2 and y >= 1 and mpx[x - 2, y - 1] > 0
                    ):
                        epx[x, y] = (108, 108, 108, 255)
                    elif (x >= 2 and y >= 2 and mpx[x - 2, y - 2] > 0) or (
                        x >= 3 and y >= 3 and mpx[x - 3, y - 3] > 0
                    ):
                        epx[x, y] = (68, 68, 68, 255)
            canvas.alpha_composite(ext_layer)

        # 1c. Crisp 1px dark outline around letter face
        outline = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
        opx = outline.load()
        for y in range(max(0, by0 - 1), min(y_cap, by1 + 2)):
            for x in range(max(0, bx0 - 1), min(320, bx1 + 2)):
                if mpx[x, y] > 0:
                    continue
                for oy in (-1, 0, 1):
                    ny = y + oy
                    if 0 <= ny < 200:
                        for ox in (-1, 0, 1):
                            nx = x + ox
                            if 0 <= nx < 320 and mpx[nx, ny] > 0:
                                opx[x, y] = (0, 0, 0, 255)
                                break
                        else:
                            continue
                        break
        canvas.alpha_composite(outline)
        grad = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(grad)
        for y in range(max(0, by0), min(200, by1)):
            col = _chrome_gradient_color((y - by0) / span_h, config.chrome_style)
            gdraw.line([(bx0, y), (bx1, y)], fill=(*col, 255))
        canvas.paste(grad, (0, 0), mask)

        if has_showcase_title_band:
            ddraw = ImageDraw.Draw(canvas)
            for cx in range(2, 38):
                c_rgb = C64_PALETTE_RGB[_showcase_divider_color_for_cell(cx, footer=False)]
                ddraw.line([(cx * 8, 69), ((cx + 1) * 8 - 1, 69)], fill=(*c_rgb, 255))

    out_rgb = canvas.convert("RGB")

    # 1d. Top Showcase Header Bar (MADE ON / C64U STUDIO | Commodore Logo | MADE FOR U + Color Bar)
    if has_hdr:
        _draw_rgb_header_bar(out_rgb, config)

    # 2. Crisp cell-aligned credit & bottom prompt banner
    credit = _effective_credit(config)
    sub = _effective_subtitle(config)
    if has_hdr and sub and not credit:
        # Reuse the exact C64 pixel-index footer bar in crisp C64 palette RGB!
        tmp_f = [[0] * 320 for _ in range(200)]
        _stamp_c64_subtitle_banner(tmp_f, config, is_hires=True, bg_idx=0)
        px_out = out_rgb.load()
        pal = C64_PALETTE_RGB
        for y in range(184, 200):
            r_y = tmp_f[y]
            for x in range(320):
                px_out[x, y] = pal[r_y[x]]
    elif credit or sub:
        sdraw = ImageDraw.Draw(out_rgb)
        if credit and sub:
            row_top = 0 if (config.title_position == "Bottom" and not has_hdr) else 22
            y0, y1 = row_top * 8, row_top * 8 + 24
            f_cred, gw_c, gh_c = _pick_banner_font(credit, 280, is_hires=True)
            f_sub, gw_s, gh_s = _pick_banner_font(sub, 280, is_hires=True)
            span_w = max(len(credit) * (gw_c + 1) - 1, len(sub) * (gw_s + 1) - 1)
            cx_start = max(1, ((320 - span_w) // 2 - 12) // 8)
            cx_end = min(39, ((320 + span_w) // 2 + 12 + 7) // 8)
            bx0, bx1 = cx_start * 8, cx_end * 8
            sdraw.rectangle([bx0, y0, bx1 - 1, y1 - 1], fill=(8, 10, 26))
            _draw_bitmap_text_on_rgb(
                out_rgb, credit, (bx0 + bx1) // 2, y0 + max(0, (8 - gh_c) // 2), (112, 164, 178), font_map=f_cred
            )
            sub_y0, sub_y1 = y0 + 8, y0 + 24
            sdraw.line([(bx0 + 1, sub_y0 + 1), (bx1 - 2, sub_y0 + 1)], fill=(184, 199, 111))
            sdraw.line([(bx0 + 1, sub_y1 - 2), (bx1 - 2, sub_y1 - 2)], fill=(184, 199, 111))
            _draw_bitmap_text_on_rgb(
                out_rgb, sub, (bx0 + bx1) // 2, sub_y0 + (16 - gh_s) // 2, (255, 245, 165), font_map=f_sub
            )
        else:
            line_txt = sub or credit
            line_rgb = (255, 245, 165) if sub else (112, 164, 178)
            row_top = 0 if (config.title_position == "Bottom" and not has_hdr) else 23
            y0, y1 = row_top * 8, row_top * 8 + 16
            fmap, gw, gh = _pick_banner_font(line_txt, 280, is_hires=True)
            text_w = len(line_txt) * (gw + 1) - 1
            cx_start = max(1, ((320 - text_w) // 2 - 12) // 8)
            cx_end = min(39, ((320 + text_w) // 2 + 12 + 7) // 8)
            bx0, bx1 = cx_start * 8, cx_end * 8
            sdraw.rectangle([bx0, y0, bx1 - 1, y1 - 1], fill=(8, 10, 26))
            sdraw.line([(bx0 + 1, y0 + 1), (bx1 - 2, y0 + 1)], fill=(184, 199, 111))
            sdraw.line([(bx0 + 1, y1 - 2), (bx1 - 2, y1 - 2)], fill=(184, 199, 111))
            _draw_bitmap_text_on_rgb(
                out_rgb, line_txt, (bx0 + bx1) // 2, y0 + (16 - gh) // 2, line_rgb, font_map=fmap
            )

    # 3. Clean cell-aligned Commodore logo
    logo_box = _commodore_logo_cell_box(config.commodore_logo)
    if logo_box is not None:
        cx0, cy0, cw, ch = logo_box
        lx, ly, lw, lh = cx0 * 8, cy0 * 8, cw * 8, ch * 8
        ldraw = ImageDraw.Draw(out_rgb)
        ldraw.rectangle([lx, ly, lx + lw - 1, ly + lh - 1], fill=(0, 0, 0))
        logo_rgba = render_commodore_logo_rgba(diameter=26, label="")
        # Center mark in top 32px of badge
        mx = lx + (lw - logo_rgba.width) // 2
        my = ly + max(1, (32 - logo_rgba.height) // 2)
        rgba_tmp = out_rgb.convert("RGBA")
        rgba_tmp.alpha_composite(logo_rgba, (mx, my))
        out_rgb = rgba_tmp.convert("RGB")
        if config.commodore_label.strip():
            _draw_bitmap_text_on_rgb(
                out_rgb, "C= 64", lx + lw // 2, ly + 33, (255, 255, 255), font_map=_FONT_5X7
            )

    return out_rgb


# =============================================================================
# Optimal Per-Cell CIELAB Solver, Cell-Constrained Dithering & Auto Clash Cleanup
# =============================================================================

def _preclean_edge_fringes(img_rgb: Image.Image) -> Image.Image:
    """Suppress 1px anti-aliased fringe halos along sharp edges while keeping thin lines & stars intact."""
    w, h = img_rgb.size
    src = list(img_rgb.getdata())
    out = list(src)
    for y in range(1, h - 1):
        off = y * w
        for x in range(1, w - 1):
            i = off + x
            r, g, b = src[i]
            lr, lg, lb = src[i - 1]
            rr, rg, rb = src[i + 1]
            # Detect a 1-pixel horizontal anti-aliased transition strictly between two distinct colors
            d_lr = abs(lr - rr) + abs(lg - rg) + abs(lb - rb)
            if d_lr >= 110:
                # Check if center pixel sits strictly between left and right (classic AA fringe)
                mid_r = (lr + rr) * 0.5
                mid_g = (lg + rg) * 0.5
                mid_b = (lb + rb) * 0.5
                d_mid = abs(r - mid_r) + abs(g - mid_g) + abs(b - mid_b)
                if d_mid < d_lr * 0.28:
                    # Snap to whichever side it is closer to
                    d_l = abs(r - lr) + abs(g - lg) + abs(b - lb)
                    d_r = abs(r - rr) + abs(g - rg) + abs(b - rb)
                    out[i] = (lr, lg, lb) if d_l <= d_r else (rr, rg, rb)
    res = Image.new("RGB", (w, h))
    res.putdata(out)
    return res


def _build_cell_buckets(
    px_flat: Sequence[Tuple[int, int, int]],
    w: int,
    h: int,
    cell_w: int,
    cell_h: int,
) -> Tuple[List[List[Tuple[int, float]]], List[Set[int]]]:
    """Group pixels inside each of the 1000 cells into `(rgb5_key, weight)` buckets + raw C64 color sets."""
    lut1, lut2, _ = _ensure_rgb5_tables()
    cell_buckets: List[List[Tuple[int, float]]] = []
    cell_raw_cands: List[Set[int]] = []

    for cy in range(25):
        y0 = cy * cell_h
        for cx in range(40):
            x0 = cx * cell_w
            bucket_map: Dict[int, float] = {}
            raw_colors: Set[int] = set()
            for y in range(y0, y0 + cell_h):
                off = y * w
                for x in range(x0, x0 + cell_w):
                    r, g, b = px_flat[off + x]
                    key = ((r >> 3) << 10) | ((g >> 3) << 5) | (b >> 3)
                    bucket_map[key] = bucket_map.get(key, 0.0) + 1.0
                    raw_colors.add(lut1[key])
            cell_buckets.append(list(bucket_map.items()))
            cell_raw_cands.append(raw_colors)
    return cell_buckets, cell_raw_cands


def _solve_cell_hires_pair(
    buckets: Sequence[Tuple[int, float]],
    raw_colors: Set[int],
    *,
    optimal: bool,
) -> Tuple[int, int, float]:
    """Find optimal 2-color `(fg, bg)` pair for an 8x8 Hi-Res cell, returning `(fg, bg, mean_err)`."""
    lut1, lut2, labs = _ensure_rgb5_tables()
    pal = C64_PALETTE_LAB

    if not buckets:
        return (1, 0, 0.0)

    if len(raw_colors) <= 2:
        cols = sorted(raw_colors)
        c0 = cols[0]
        c1 = cols[1] if len(cols) > 1 else c0
        return (c1, c0, 0.0)

    # Candidate colors: top weighted nearest + 2nd-nearest, always preserving min/max luminance extremes
    cand_weights: Dict[int, float] = {}
    darkest_c, lightest_c = 0, 1
    min_L, max_L = 1e9, -1e9
    for key, wt in buckets:
        c1 = lut1[key]
        c2 = lut2[key]
        cand_weights[c1] = cand_weights.get(c1, 0.0) + wt
        cand_weights[c2] = cand_weights.get(c2, 0.0) + wt * 0.25
        L = labs[key][0]
        if L < min_L:
            min_L = L
            darkest_c = c1
        if L > max_L:
            max_L = L
            lightest_c = c1

    ranked = sorted(cand_weights, key=lambda c: (-cand_weights[c], c))
    if not optimal:
        bg_c = ranked[0]
        fg_c = ranked[1] if len(ranked) > 1 else bg_c
        return (fg_c, bg_c, 25.0)

    cands = ranked[:6]
    for ext in (darkest_c, lightest_c):
        if ext not in cands:
            cands.append(ext)
    cands = cands[:7]

    # Precompute bucket -> candidate squared CIELAB distance table
    nc = len(cands)
    nb = len(buckets)
    wts = [b[1] for b in buckets]
    tot_w = sum(wts) or 1.0
    dtab: List[List[float]] = []
    for k in range(nc):
        pL, pa, pb = pal[cands[k]]
        row_d = [0.0] * nb
        for bi in range(nb):
            L, a, bv = labs[buckets[bi][0]]
            dL = L - pL
            da = a - pa
            db = bv - pb
            row_d[bi] = dL * dL + da * da + db * db
        dtab.append(row_d)

    # Precompute unconstrained 16-color baseline error so we measure TRUE clash penalty only
    base_err = 0.0
    for bi in range(nb):
        key, wt = buckets[bi]
        L, a, bv = labs[key]
        pL, pa, pb = pal[lut1[key]]
        dL, da, db = L - pL, a - pa, bv - pb
        base_err += wt * (dL * dL + da * da + db * db)

    best_err = 1e18
    best_i, best_j = 0, min(1, nc - 1)
    for i in range(nc):
        di = dtab[i]
        for j in range(i + 1, nc):
            dj = dtab[j]
            err = 0.0
            for bi in range(nb):
                d1 = di[bi]
                d2 = dj[bi]
                err += wts[bi] * (d1 if d1 <= d2 else d2)
            if err < best_err:
                best_err = err
                best_i, best_j = i, j

    clash_penalty = math.sqrt(max(0.0, best_err - base_err) / tot_w)
    return (cands[best_j], cands[best_i], clash_penalty)


def _solve_cell_koala_triple(
    buckets: Sequence[Tuple[int, float]],
    raw_colors: Set[int],
    bg: int,
    *,
    optimal: bool,
) -> Tuple[int, int, int, float]:
    """Find optimal 3 non-BG colors `(c1, c2, c3)` for a 4x8 Koala cell, returning `(c1, c2, c3, mean_err)`."""
    lut1, lut2, labs = _ensure_rgb5_tables()
    pal = C64_PALETTE_LAB

    non_bg = [c for c in raw_colors if c != bg]
    if len(non_bg) <= 3:
        keep = list(non_bg)
        while len(keep) < 3:
            keep.append(bg)
        return (keep[0], keep[1], keep[2], 0.0)

    cand_weights: Dict[int, float] = {}
    darkest_c, lightest_c = bg, bg
    min_L, max_L = 1e9, -1e9
    for key, wt in buckets:
        c1 = lut1[key]
        c2 = lut2[key]
        if c1 != bg:
            cand_weights[c1] = cand_weights.get(c1, 0.0) + wt
        if c2 != bg:
            cand_weights[c2] = cand_weights.get(c2, 0.0) + wt * 0.25
        L = labs[key][0]
        if L < min_L and c1 != bg:
            min_L = L
            darkest_c = c1
        if L > max_L and c1 != bg:
            max_L = L
            lightest_c = c1

    ranked = sorted(cand_weights, key=lambda c: (-cand_weights[c], c))
    if not optimal:
        keep = ranked[:3]
        while len(keep) < 3:
            keep.append(bg)
        return (keep[0], keep[1], keep[2], 25.0)

    cands = ranked[:5]
    for ext in (darkest_c, lightest_c):
        if ext != bg and ext not in cands:
            cands.append(ext)
    cands = cands[:6]

    nc = len(cands)
    nb = len(buckets)
    wts = [b[1] for b in buckets]
    tot_w = sum(wts) or 1.0

    bgL, bga, bgb = pal[bg]
    d_bg = [0.0] * nb
    for bi in range(nb):
        L, a, bv = labs[buckets[bi][0]]
        dL = L - bgL
        da = a - bga
        db = bv - bgb
        d_bg[bi] = dL * dL + da * da + db * db

    dtab: List[List[float]] = []
    for k in range(nc):
        pL, pa, pb = pal[cands[k]]
        row_d = [0.0] * nb
        for bi in range(nb):
            L, a, bv = labs[buckets[bi][0]]
            dL = L - pL
            da = a - pa
            db = bv - pb
            row_d[bi] = dL * dL + da * da + db * db
        dtab.append(row_d)

    # Precompute unconstrained 16-color baseline error so we measure TRUE clash penalty only
    base_err = 0.0
    for bi in range(nb):
        key, wt = buckets[bi]
        L, a, bv = labs[key]
        pL, pa, pb = pal[lut1[key]]
        dL, da, db = L - pL, a - pa, bv - pb
        base_err += wt * (dL * dL + da * da + db * db)

    best_err = 1e18
    best_trip = (0, min(1, nc - 1), min(2, nc - 1))
    for i in range(nc):
        di = dtab[i]
        for j in range(i + 1, nc):
            dj = dtab[j]
            for k in range(j + 1, nc):
                dk = dtab[k]
                err = 0.0
                for bi in range(nb):
                    m = d_bg[bi]
                    v = di[bi]
                    if v < m:
                        m = v
                    v = dj[bi]
                    if v < m:
                        m = v
                    v = dk[bi]
                    if v < m:
                        m = v
                    err += wts[bi] * m
                if err < best_err:
                    best_err = err
                    best_trip = (i, j, k)

    clash_penalty = math.sqrt(max(0.0, best_err - base_err) / tot_w)
    return (cands[best_trip[0]], cands[best_trip[1]], cands[best_trip[2]], clash_penalty)


def _select_optimal_koala_bg(
    cell_buckets: Sequence[Sequence[Tuple[int, float]]],
    cell_raw_cands: Sequence[Set[int]],
    active_rows: Optional[Set[int]] = None,
) -> int:
    """Choose the global Koala BG color (0..15) that minimizes actual clash error across cells."""
    freq = [0] * 16
    clash_indices: List[int] = []
    for ci, raw_c in enumerate(cell_raw_cands):
        cy = ci // 40
        if active_rows is not None and cy not in active_rows:
            continue
        w_bonus = 4 if len(raw_c) >= 4 else 1
        for c in raw_c:
            freq[c] += w_bonus
        if len(raw_c) >= 4:
            clash_indices.append(ci)

    # Always test Black (0) + top 4 most-present colors
    top_cands = sorted(range(16), key=lambda c: (-freq[c], c))[:4]
    if 0 not in top_cands:
        top_cands.append(0)
    if not clash_indices:
        return top_cands[0]

    # Sample up to 160 clash cells to evaluate true perceptual BG cost quickly
    step = max(1, len(clash_indices) // 160)
    sample = clash_indices[::step]
    best_bg = top_cands[0]
    best_cost = 1e18
    for bg in top_cands:
        cost = 0.0
        for ci in sample:
            _, _, _, err = _solve_cell_koala_triple(cell_buckets[ci], cell_raw_cands[ci], bg, optimal=True)
            cost += err
        # Slight tie-break preference for Black (0) when errors are nearly equal (cleaner shadows/banners)
        if bg == 0:
            cost *= 0.96
        if cost < best_cost:
            best_cost = cost
            best_bg = bg
    return best_bg


def _dither_cell_constrained(
    img_rgb: Image.Image,
    cell_palettes: Sequence[Tuple[int, ...]],
    dither: str,
    strength: float,
    *,
    cell_w: int,
    cell_h: int = 8,
    damp_cell_edges: bool = True,
) -> List[List[int]]:
    """Quantize an RGB image strictly to each cell's solved legal C64 palette (zero clash bleed!)."""
    w, h = img_rgb.size
    px = list(img_rgb.getdata())
    pal_rgb = C64_PALETTE_RGB
    s = max(0.0, min(1.0, float(strength)))

    if dither == "none" or s <= 0.01:
        rows: List[List[int]] = []
        for y in range(h):
            off = y * w
            cy40 = (y // cell_h) * 40
            row = [0] * w
            for x in range(w):
                r, g, b = px[off + x]
                row[x] = _nearest_in_palette(r, g, b, cell_palettes[cy40 + (x // cell_w)])
            rows.append(row)
        return rows

    if dither == "bayer":
        amp = (26.0 if damp_cell_edges else 36.0) * s
        rows = []
        for y in range(h):
            off = y * w
            brow = _BAYER_4X4[y & 3]
            cy40 = (y // cell_h) * 40
            row = [0] * w
            for x in range(w):
                r, g, b = px[off + x]
                d = brow[x & 3] * amp
                row[x] = _nearest_in_palette(r + d, g + d, b + d, cell_palettes[cy40 + (x // cell_w)])
            rows.append(row)
        return rows

    # Error-diffusion dithering (Floyd-Steinberg or Atkinson) with cell-boundary damping
    buf_r = [float(p[0]) for p in px]
    buf_g = [float(p[1]) for p in px]
    buf_b = [float(p[2]) for p in px]
    if dither == "atkinson":
        kernel = ((1, 0, 1 / 8), (2, 0, 1 / 8), (-1, 1, 1 / 8), (0, 1, 1 / 8), (1, 1, 1 / 8), (0, 2, 1 / 8))
    else:
        kernel = ((1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16))

    rows = []
    for y in range(h):
        off = y * w
        cy = y // cell_h
        cy40 = cy * 40
        row = [0] * w
        for x in range(w):
            i = off + x
            cx = x // cell_w
            allowed = cell_palettes[cy40 + cx]
            r = buf_r[i]
            g = buf_g[i]
            b = buf_b[i]
            ci = _nearest_in_palette(r, g, b, allowed)
            row[x] = ci
            pr, pg, pb = pal_rgb[ci]
            er = max(-96.0, min(96.0, (r - pr) * s))
            eg = max(-96.0, min(96.0, (g - pg) * s))
            eb = max(-96.0, min(96.0, (b - pb) * s))
            for dx, dy, wt in kernel:
                nx = x + dx
                ny = y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    # Damp error bleeding across 8x8 cell boundaries to stop bright-to-dark clash halos
                    scale = wt
                    if damp_cell_edges and ((nx // cell_w) != cx or (ny // cell_h) != cy):
                        scale *= 0.35
                    ni = ny * w + nx
                    buf_r[ni] += er * scale
                    buf_g[ni] += eg * scale
                    buf_b[ni] += eb * scale
        rows.append(row)
    return rows


def _cleanup_stray_clash_pixels(
    rows: List[List[int]],
    cell_palettes: Sequence[Tuple[int, ...]],
    clash_cell_set: Set[int],
    *,
    cell_w: int,
    cell_h: int = 8,
    protected_cells: Optional[Set[int]] = None,
) -> None:
    """Remove isolated 1-pixel color-clash speckles inside clash cells while preserving crisp lines."""
    if not clash_cell_set:
        return
    h = len(rows)
    w = len(rows[0]) if h else 0
    dist2 = _PALETTE_LAB_DIST2
    prot = protected_cells or set()

    for ci in clash_cell_set:
        if ci in prot:
            continue
        cy, cx = divmod(ci, 40)
        x0, y0 = cx * cell_w, cy * cell_h
        allowed = set(cell_palettes[ci])
        updates: List[Tuple[int, int, int]] = []
        for y in range(max(1, y0), min(h - 1, y0 + cell_h)):
            r_prev = rows[y - 1]
            r_cur = rows[y]
            r_next = rows[y + 1]
            for x in range(max(1, x0), min(w - 1, x0 + cell_w)):
                c = r_cur[x]
                n4 = (r_cur[x - 1], r_cur[x + 1], r_prev[x], r_next[x])
                # Only touch completely isolated 1px speckles (all 4 orthogonal neighbors differ)
                if c not in n4:
                    # Preserve bright isolated stars (White/Yellow on dark sky)
                    if c in (1, 7) and all(nb in (0, 6, 4) for nb in n4):
                        continue
                    # Pick majority neighbor allowed in this cell
                    counts: Dict[int, int] = {}
                    for nb in n4:
                        if nb in allowed:
                            counts[nb] = counts.get(nb, 0) + 1
                    if counts:
                        best_nb = max(counts, key=lambda k: (counts[k], -dist2[c][k]))
                        if counts[best_nb] >= 3:
                            updates.append((x, y, best_nb))
        for x, y, new_c in updates:
            rows[y][x] = new_c


def _pack_hires_cell(
    rows: List[List[int]],
    ci: int,
    bitmap: bytearray,
    screen_ram: bytearray,
) -> None:
    """Pack one 8x8 Hi-Res cell from `rows` (320x200) into `bitmap` and `screen_ram`."""
    cy, cx = divmod(ci, 40)
    x0, y0 = cx * 8, cy * 8
    dist2 = _PALETTE_LAB_DIST2
    counts: Dict[int, int] = {}
    for y in range(y0, y0 + 8):
        r_y = rows[y]
        for x in range(x0, x0 + 8):
            c = r_y[x]
            counts[c] = counts.get(c, 0) + 1
    ranked = sorted(counts, key=lambda c: (-counts[c], c))
    bg_c = ranked[0] if ranked else 0
    fg_c = ranked[1] if len(ranked) > 1 else bg_c
    screen_ram[ci] = ((fg_c & 0x0F) << 4) | (bg_c & 0x0F)
    for line in range(8):
        r_y = rows[y0 + line]
        bval = 0
        for k in range(8):
            c = r_y[x0 + k]
            if c != fg_c and c != bg_c:
                c = fg_c if dist2[c][fg_c] <= dist2[c][bg_c] else bg_c
                r_y[x0 + k] = c
            bval = (bval << 1) | (1 if c == fg_c and fg_c != bg_c else 0)
        bitmap[ci * 8 + line] = bval


def _pack_koala_cell(
    rows: List[List[int]],
    ci: int,
    bg: int,
    bitmap: bytearray,
    screen_ram: bytearray,
    color_ram: bytearray,
    *,
    double_wide_input: bool = False,
) -> None:
    """Pack one 4x8 Koala cell into `bitmap`, `screen_ram`, and `color_ram`."""
    cy, cx = divmod(ci, 40)
    step = 2 if double_wide_input else 1
    x0 = cx * 4 * step
    y0 = cy * 8
    dist2 = _PALETTE_LAB_DIST2
    counts: Dict[int, int] = {}
    for y in range(y0, y0 + 8):
        r_y = rows[y]
        for k in range(4):
            c = r_y[x0 + k * step]
            if c != bg:
                counts[c] = counts.get(c, 0) + 1
    keep = sorted(counts, key=lambda c: (-counts[c], c))[:3]
    if len(counts) > 3:
        allowed = keep + [bg]
        for y in range(y0, y0 + 8):
            r_y = rows[y]
            for k in range(4):
                xx = x0 + k * step
                c = r_y[xx]
                if c not in allowed:
                    nc = min(allowed, key=lambda a: dist2[c][a])
                    r_y[xx] = nc
                    if double_wide_input:
                        r_y[xx + 1] = nc
    while len(keep) < 3:
        keep.append(bg)
    c1, c2, c3 = keep[0], keep[1], keep[2]
    screen_ram[ci] = ((c1 & 0x0F) << 4) | (c2 & 0x0F)
    color_ram[ci] = c3 & 0x0F
    code = {bg: 0}
    code.setdefault(c1, 1)
    code.setdefault(c2, 2)
    code.setdefault(c3, 3)
    for line in range(8):
        r_y = rows[y0 + line]
        bval = 0
        for k in range(4):
            bval = (bval << 2) | code[r_y[x0 + k * step]]
        bitmap[ci * 8 + line] = bval


def _render_indices_to_image(rows: Sequence[Sequence[int]], double_wide: bool) -> Image.Image:
    """Render C64 palette index rows to an exact 320x200 RGB preview image."""
    h = len(rows)
    w = len(rows[0]) if h else 0
    pal = C64_PALETTE_RGB
    out = Image.new("RGB", (w * 2 if double_wide else w, h))
    flat: List[Tuple[int, int, int]] = []
    if double_wide:
        for row in rows:
            for c in row:
                rgb = pal[c]
                flat.append(rgb)
                flat.append(rgb)
    else:
        for row in rows:
            for c in row:
                flat.append(pal[c])
    out.putdata(flat)
    return out


def _mixed_hires_row_set(config: LoadScreenConfig) -> Tuple[int, ...]:
    """Compute which character rows (0..24) run in 320x200 Hi-Res in Mixed Raster Split mode."""
    hi: Set[int] = set()
    has_hdr = has_studio_header_bar(config)
    has_title = bool((config.title_text or "").strip()) and config.chrome_style != "Off"
    has_credit = bool(_effective_credit(config))
    has_sub = bool(_effective_subtitle(config))
    logo_box = _commodore_logo_cell_box(config.commodore_logo)

    if has_hdr:
        hi.update(range(0, 4))  # Top showcase header bar (rows 0..3)

    if has_title:
        if config.title_position == "Bottom":
            if has_hdr:
                hi.update(range(18, 23) if has_sub else range(19, 25))
            else:
                hi.update(range(17, 22) if (has_credit and has_sub) else range(18, 23))
        elif config.title_position == "Top":
            hi.update(range(4, 9) if has_hdr else range(0, 5))
    if logo_box is not None:
        _, ly0, _, lh = logo_box
        hi.update(range(ly0, min(25, ly0 + lh)))
    if has_credit and has_sub:
        if config.title_position == "Bottom" and not has_hdr:
            hi.update((0, 1, 2))
        else:
            hi.update((22, 23, 24))
    elif has_credit or has_sub:
        if config.title_position == "Bottom" and not has_hdr:
            hi.update((0, 1))
        else:
            hi.update((23, 24))
    # Default top/bottom hi-res bands even if user hasn't typed text yet
    if not hi:
        hi.update(range(0, 5))
        hi.update((22, 23, 24))
    return tuple(sorted(hi))


def convert_to_c64_load_screen(source: Image.Image, config: Optional[LoadScreenConfig] = None) -> LoadScreenResult:
    """Composite and convert any source image into a hardware-legal C64 Koala, Hi-Res, or Mixed loading screen."""
    cfg = config or LoadScreenConfig()
    composited = composite_load_screen(source, cfg)
    auto_clean = bool(cfg.auto_cleanup_clashes)

    # -------------------------------------------------------------------------
    # MODE 1: Standard Hi-Res Bitmap (320x200, 2 colors per 8x8 cell, .ART)
    # -------------------------------------------------------------------------
    if cfg.mode == "hires":
        art_320 = _prepare_artwork_base(source, cfg, (320, 200))
        if cfg.arcade_frame:
            fdraw = ImageDraw.Draw(art_320)
            fdraw.rectangle([1, 1, 318, 198], outline=(112, 164, 178), width=2)
        if auto_clean:
            art_320 = _preclean_edge_fringes(art_320)

        px_flat = list(art_320.getdata())
        cell_buckets, cell_raw_cands = _build_cell_buckets(px_flat, 320, 200, cell_w=8, cell_h=8)

        cell_palettes: List[Tuple[int, ...]] = []
        raw_clashes: List[int] = []
        remaining_clashes: List[int] = []

        for ci in range(1000):
            if len(cell_raw_cands[ci]) > 2:
                raw_clashes.append(ci)
            fg_c, bg_c, mean_err = _solve_cell_hires_pair(
                cell_buckets[ci], cell_raw_cands[ci], optimal=auto_clean
            )
            cell_palettes.append((fg_c, bg_c) if fg_c != bg_c else (bg_c,))
            if len(cell_raw_cands[ci]) > 2 and (not auto_clean or mean_err > 12.0):
                remaining_clashes.append(ci)

        rows = _dither_cell_constrained(
            art_320, cell_palettes, cfg.dither, cfg.dither_strength, cell_w=8, damp_cell_edges=auto_clean
        )

        # Stamp crisp pixel-exact, zero-clash overlays AFTER artwork quantization!
        protected: Set[int] = set()
        protected |= _stamp_c64_header_bar(rows, cfg, is_hires=True, bg_idx=0)
        protected |= _stamp_c64_chrome_title(rows, cfg, is_hires=True, bg_idx=0)
        protected |= _stamp_c64_commodore_logo(
            rows, cfg.commodore_logo, is_hires=True, bg_idx=0, label=cfg.commodore_label
        )
        protected |= _stamp_c64_subtitle_banner(rows, cfg, is_hires=True, bg_idx=0)

        if auto_clean:
            _cleanup_stray_clash_pixels(
                rows, cell_palettes, set(raw_clashes), cell_w=8, protected_cells=protected
            )

        remaining_clashes = [ci for ci in remaining_clashes if ci not in protected]
        cleaned_cnt = max(0, len(raw_clashes) - len(remaining_clashes))

        bitmap = bytearray(8000)
        screen_ram = bytearray(1000)
        for ci in range(1000):
            _pack_hires_cell(rows, ci, bitmap, screen_ram)

        binary = bytes([0x00, 0x20]) + bytes(bitmap) + bytes(screen_ram)
        preview = _render_indices_to_image(rows, double_wide=False)
        return LoadScreenResult(
            mode="hires",
            width=320,
            height=200,
            bg_color=cfg.border_color & 0x0F,
            border_color=cfg.border_color & 0x0F,
            bitmap=bytes(bitmap),
            screen_ram=bytes(screen_ram),
            color_ram=b"",
            binary_data=binary,
            pixel_indices=rows,
            clash_cells=remaining_clashes,
            raw_clash_cells=raw_clashes,
            cleaned_clash_count=cleaned_cnt,
            composited_image=composited,
            preview_image=preview,
        )

    # -------------------------------------------------------------------------
    # MODE 2: Mixed Raster Split (320x200 Hi-Res Title/Logo/Text + 160x200 Koala Art)
    # -------------------------------------------------------------------------
    if cfg.mode == "mixed":
        hires_rows_tuple = _mixed_hires_row_set(cfg)
        hires_row_set = set(hires_rows_tuple)
        koala_row_set = set(range(25)) - hires_row_set

        art_320 = _prepare_artwork_base(source, cfg, (320, 200))
        if cfg.arcade_frame:
            fdraw = ImageDraw.Draw(art_320)
            fdraw.rectangle([1, 1, 318, 198], outline=(112, 164, 178), width=2)
        if auto_clean:
            art_320 = _preclean_edge_fringes(art_320)
        art_160 = art_320.resize((160, 200), Image.Resampling.LANCZOS)

        px320 = list(art_320.getdata())
        px160 = list(art_160.getdata())
        hr_buckets, hr_raw = _build_cell_buckets(px320, 320, 200, cell_w=8, cell_h=8)
        mc_buckets, mc_raw = _build_cell_buckets(px160, 160, 200, cell_w=4, cell_h=8)

        if cfg.bg_color is None:
            bg = _select_optimal_koala_bg(mc_buckets, mc_raw, active_rows=koala_row_set or None)
        else:
            bg = int(cfg.bg_color) & 0x0F

        hr_palettes: List[Tuple[int, ...]] = [(0,)] * 1000
        mc_palettes: List[Tuple[int, ...]] = [(bg,)] * 1000
        raw_clashes = []
        remaining_clashes = []

        for ci in range(1000):
            cy = ci // 40
            if cy in hires_row_set:
                if len(hr_raw[ci]) > 2:
                    raw_clashes.append(ci)
                fg_c, bg_c, mean_err = _solve_cell_hires_pair(hr_buckets[ci], hr_raw[ci], optimal=auto_clean)
                hr_palettes[ci] = (fg_c, bg_c) if fg_c != bg_c else (bg_c,)
                if len(hr_raw[ci]) > 2 and (not auto_clean or mean_err > 12.0):
                    remaining_clashes.append(ci)
            else:
                non_bg_cnt = sum(1 for c in mc_raw[ci] if c != bg)
                if non_bg_cnt > 3:
                    raw_clashes.append(ci)
                c1, c2, c3, mean_err = _solve_cell_koala_triple(
                    mc_buckets[ci], mc_raw[ci], bg, optimal=auto_clean
                )
                mc_palettes[ci] = tuple(dict.fromkeys((bg, c1, c2, c3)))
                if non_bg_cnt > 3 and (not auto_clean or mean_err > 10.0):
                    remaining_clashes.append(ci)

        rows_hr = _dither_cell_constrained(
            art_320, hr_palettes, cfg.dither, cfg.dither_strength, cell_w=8, damp_cell_edges=auto_clean
        )
        rows_mc = _dither_cell_constrained(
            art_160, mc_palettes, cfg.dither, cfg.dither_strength, cell_w=4, damp_cell_edges=auto_clean
        )

        # Merge into unified 320x200 pixel grid (Koala rows double-wide, Hi-Res rows true 320px!)
        rows_320: List[List[int]] = []
        for y in range(200):
            cy = y // 8
            if cy in hires_row_set:
                rows_320.append(list(rows_hr[y]))
            else:
                mc_row = rows_mc[y]
                doubled: List[int] = [0] * 320
                for x in range(160):
                    c = mc_row[x]
                    doubled[x * 2] = c
                    doubled[x * 2 + 1] = c
                rows_320.append(doubled)

        # Stamp razor-sharp 320x200 Hi-Res header badges, title, credit, and subtitle!
        protected = set()
        protected |= _stamp_c64_header_bar(rows_320, cfg, is_hires=True, bg_idx=0)
        protected |= _stamp_c64_chrome_title(rows_320, cfg, is_hires=True, bg_idx=0)
        protected |= _stamp_c64_commodore_logo(
            rows_320, cfg.commodore_logo, is_hires=True, bg_idx=0, label=cfg.commodore_label
        )
        protected |= _stamp_c64_subtitle_banner(rows_320, cfg, is_hires=True, bg_idx=0)

        remaining_clashes = [ci for ci in remaining_clashes if ci not in protected]
        cleaned_cnt = max(0, len(raw_clashes) - len(remaining_clashes))

        bitmap = bytearray(8000)
        screen_ram = bytearray(1000)
        color_ram = bytearray(1000)
        for ci in range(1000):
            cy = ci // 40
            if cy in hires_row_set:
                _pack_hires_cell(rows_320, ci, bitmap, screen_ram)
            else:
                _pack_koala_cell(rows_320, ci, bg, bitmap, screen_ram, color_ram, double_wide_input=True)

        binary = bytes([0x00, 0x60]) + bytes(bitmap) + bytes(screen_ram) + bytes(color_ram) + bytes([bg])
        preview = _render_indices_to_image(rows_320, double_wide=False)
        return LoadScreenResult(
            mode="mixed",
            width=320,
            height=200,
            bg_color=bg,
            border_color=cfg.border_color & 0x0F,
            bitmap=bytes(bitmap),
            screen_ram=bytes(screen_ram),
            color_ram=bytes(color_ram),
            binary_data=binary,
            pixel_indices=rows_320,
            clash_cells=remaining_clashes,
            raw_clash_cells=raw_clashes,
            cleaned_clash_count=cleaned_cnt,
            hires_rows=hires_rows_tuple,
            composited_image=composited,
            preview_image=preview,
        )

    # -------------------------------------------------------------------------
    # MODE 3: Koala Painter Multicolor (160x200, BG + 3 colors per 4x8 cell, .KLA)
    # -------------------------------------------------------------------------
    art_320 = _prepare_artwork_base(source, cfg, (320, 200))
    if cfg.arcade_frame:
        fdraw = ImageDraw.Draw(art_320)
        fdraw.rectangle([1, 1, 318, 198], outline=(112, 164, 178), width=2)
    if auto_clean:
        art_320 = _preclean_edge_fringes(art_320)
    mc_img = art_320.resize((160, 200), Image.Resampling.LANCZOS)

    px_flat = list(mc_img.getdata())
    cell_buckets, cell_raw_cands = _build_cell_buckets(px_flat, 160, 200, cell_w=4, cell_h=8)

    if cfg.bg_color is None:
        bg = _select_optimal_koala_bg(cell_buckets, cell_raw_cands)
    else:
        bg = int(cfg.bg_color) & 0x0F

    cell_palettes = []
    raw_clashes = []
    remaining_clashes = []

    for ci in range(1000):
        non_bg_cnt = sum(1 for c in cell_raw_cands[ci] if c != bg)
        if non_bg_cnt > 3:
            raw_clashes.append(ci)
        c1, c2, c3, mean_err = _solve_cell_koala_triple(
            cell_buckets[ci], cell_raw_cands[ci], bg, optimal=auto_clean
        )
        cell_palettes.append(tuple(dict.fromkeys((bg, c1, c2, c3))))
        if non_bg_cnt > 3 and (not auto_clean or mean_err > 10.0):
            remaining_clashes.append(ci)

    rows = _dither_cell_constrained(
        mc_img, cell_palettes, cfg.dither, cfg.dither_strength, cell_w=4, damp_cell_edges=auto_clean
    )

    # Stamp crisp pixel-exact, zero-clash overlays directly onto the 160x200 Koala grid!
    protected = set()
    protected |= _stamp_c64_header_bar(rows, cfg, is_hires=False, bg_idx=bg)
    protected |= _stamp_c64_chrome_title(rows, cfg, is_hires=False, bg_idx=bg)
    protected |= _stamp_c64_commodore_logo(
        rows, cfg.commodore_logo, is_hires=False, bg_idx=bg, label=cfg.commodore_label
    )
    protected |= _stamp_c64_subtitle_banner(rows, cfg, is_hires=False, bg_idx=bg)

    if auto_clean:
        _cleanup_stray_clash_pixels(
            rows, cell_palettes, set(raw_clashes), cell_w=4, protected_cells=protected
        )

    remaining_clashes = [ci for ci in remaining_clashes if ci not in protected]
    cleaned_cnt = max(0, len(raw_clashes) - len(remaining_clashes))

    bitmap = bytearray(8000)
    screen_ram = bytearray(1000)
    color_ram = bytearray(1000)
    for ci in range(1000):
        _pack_koala_cell(rows, ci, bg, bitmap, screen_ram, color_ram, double_wide_input=False)

    binary = bytes([0x00, 0x60]) + bytes(bitmap) + bytes(screen_ram) + bytes(color_ram) + bytes([bg])
    preview = _render_indices_to_image(rows, double_wide=True)
    return LoadScreenResult(
        mode="koala",
        width=160,
        height=200,
        bg_color=bg,
        border_color=cfg.border_color & 0x0F,
        bitmap=bytes(bitmap),
        screen_ram=bytes(screen_ram),
        color_ram=bytes(color_ram),
        binary_data=binary,
        pixel_indices=rows,
        clash_cells=remaining_clashes,
        raw_clash_cells=raw_clashes,
        cleaned_clash_count=cleaned_cnt,
        composited_image=composited,
        preview_image=preview,
    )


def render_clash_heatmap(result: LoadScreenResult) -> Image.Image:
    """Return a 320x200 overlay image highlighting cells that needed C64 color-limit reduction."""
    base = (result.preview_image or Image.new("RGB", (320, 200), (0, 0, 0))).convert("RGBA")
    overlay = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    # Soft blue outline for cells that were auto-cleaned
    rem_set = set(result.clash_cells)
    for ci in result.raw_clash_cells:
        if ci not in rem_set:
            cy, cx = divmod(ci, 40)
            x0, y0 = cx * 8, cy * 8
            draw.rectangle([x0, y0, x0 + 7, y0 + 7], fill=(56, 189, 248, 42), outline=(56, 189, 248, 120))
    # Red/yellow highlight for remaining visible clash cells
    for ci in result.clash_cells:
        cy, cx = divmod(ci, 40)
        x0, y0 = cx * 8, cy * 8
        draw.rectangle([x0, y0, x0 + 7, y0 + 7], fill=(255, 60, 60, 95), outline=(255, 220, 60, 210))
    return Image.alpha_composite(base, overlay).convert("RGB")


def apply_crt_scanlines(img: Image.Image) -> Image.Image:
    """Apply subtle CRT phosphor scanlines onto a scaled preview image."""
    w, h = img.size
    out = img.convert("RGB").copy()
    draw = ImageDraw.Draw(out, "RGBA")
    for y in range(1, h, 2):
        draw.line([(0, y), (w, y)], fill=(0, 0, 0, 68))
    return out


# =============================================================================
# Exporters: KickAssembler Viewer (.asm), Koala Scene (.py), and .KLA/.ART
# =============================================================================

def _format_asm_bytes(data: bytes, per_line: int = 16) -> str:
    lines: List[str] = []
    for i in range(0, len(data), per_line):
        chunk = data[i : i + per_line]
        lines.append("    .byte " + ", ".join(f"${b:02X}" for b in chunk))
    return "\n".join(lines)


def _compute_raster_splits(hires_rows: Sequence[int]) -> List[Tuple[int, int]]:
    """Build `(raster_line, d016_value)` transitions for a Mixed Hi-Res/Koala raster-split IRQ."""
    hr_set = set(hires_rows)
    transitions: List[Tuple[int, int]] = []
    prev_val: Optional[int] = None
    for row in range(25):
        val = 0x08 if row in hr_set else 0x18
        if val != prev_val:
            # First visible screen scanline is $32 (50); fire 1 line early for clean $D016 latch
            rline = max(0x28, 0x32 + row * 8 - 1) if row > 0 else 0x2A
            transitions.append((rline, val))
            prev_val = val
    return transitions or [(0x2A, 0x18)]


def generate_load_screen_asm(
    result: LoadScreenResult,
    *,
    title: str = "C64U Load Screen",
    wait_for_key: bool = True,
) -> str:
    """Generate a self-contained KickAssembler v5.x C64 bitmap viewer (.asm) for DMA / game integration."""
    is_koala = result.mode == "koala"
    is_mixed = result.mode == "mixed"
    uses_color_ram = is_koala or is_mixed
    d016_val = "$18" if is_koala else "$08"
    mode_desc = (
        "Mixed Raster Split (320x200 Hi-Res Text/Logo + 160x200 Koala Art)"
        if is_mixed
        else ("Koala Multicolor Bitmap (160x200)" if is_koala else "Standard Hi-Res Bitmap (320x200)")
    )

    color_copy = ""
    if uses_color_ram:
        color_copy = (
            "    // Copy 1000 bytes of Color RAM -> $D800\n"
            "    ldx #$00\n"
            "copy_color:\n"
            "    lda color_data,x\n"
            "    sta $D800,x\n"
            "    lda color_data+$100,x\n"
            "    sta $D900,x\n"
            "    lda color_data+$200,x\n"
            "    sta $DA00,x\n"
            "    lda color_data+$2E8,x\n"
            "    sta $DAE8,x\n"
            "    inx\n"
            "    bne copy_color\n\n"
        )

    raster_setup = ""
    raster_irq = ""
    if is_mixed:
        splits = _compute_raster_splits(result.hires_rows)
        first_line, first_d016 = splits[0]
        d016_val = f"${first_d016:02X}"
        lines_bytes = ", ".join(f"${ln:02X}" for ln, _ in splits)
        vals_bytes = ", ".join(f"${v:02X}" for _, v in splits)
        raster_setup = (
            "    // Install VIC-II Raster Split IRQ ($D016 Hi-Res <-> Multicolor)\n"
            "    lda #$7F\n"
            "    sta $DC0D               // Disable CIA1 timer IRQs\n"
            "    sta $DD0D               // Disable CIA2 NMIs\n"
            "    lda $DC0D\n"
            "    lda $DD0D\n"
            "    lda #$00\n"
            "    sta split_idx\n"
            "    lda #<raster_irq\n"
            "    sta $FFFE\n"
            "    lda #>raster_irq\n"
            "    sta $FFFF\n"
            f"    lda #${first_line:02X}\n"
            "    sta $D012\n"
            "    lda #$01\n"
            "    sta $D01A               // Enable VIC-II raster IRQ\n"
            "    lda #$01\n"
            "    sta $D019               // Ack pending raster IRQ\n"
            "    cli\n\n"
        )
        raster_irq = (
            "raster_irq:\n"
            "    pha\n"
            "    txa\n"
            "    pha\n"
            "    ldx split_idx\n"
            "    lda split_d016,x\n"
            "    sta $D016               // Switch Hi-Res ($08) <-> Multicolor ($18)\n"
            "    inx\n"
            f"    cpx #{len(splits)}\n"
            "    bne !next+\n"
            "    ldx #$00\n"
            "!next:\n"
            "    stx split_idx\n"
            "    lda split_lines,x\n"
            "    sta $D012\n"
            "    lda #$3B                // Keep raster MSB (bit 7) clear for lines < 256\n"
            "    sta $D011\n"
            "    lda #$01\n"
            "    sta $D019\n"
            "    pla\n"
            "    tax\n"
            "    pla\n"
            "    rti\n\n"
            "split_idx:   .byte $00\n"
            f"split_lines: .byte {lines_bytes}\n"
            f"split_d016:  .byte {vals_bytes}\n\n"
        )

    wait_loop = (
        "wait_loop:\n"
        "    // Wait for Joystick Port 2 Fire or SPACE key\n"
        "    lda $DC00\n"
        "    and #$10\n"
        "    beq done\n"
        "    lda $DC01\n"
        "    and #$10\n"
        "    beq done\n"
        "    jmp wait_loop\n"
        "done:\n"
        "    jmp wait_loop\n"
        if wait_for_key
        else "hold:\n    jmp hold\n"
    )

    color_section = (
        "\n// --- Color RAM ($D800, 1000 bytes) ---\n"
        "color_data:\n" + _format_asm_bytes(result.color_ram) + "\n"
        if uses_color_ram
        else ""
    )

    return (
        f"// ============================================================================\n"
        f"// {title} — Generated by C64U Studio Load Screen Studio\n"
        f"// Mode: {mode_desc}  |  BG: ${result.bg_color:02X}  |  Border: ${result.border_color:02X}\n"
        f"// ============================================================================\n"
        f"BasicUpstart2(start)\n\n"
        f"* = $0810 \"Load Screen Viewer\"\n"
        f"start:\n"
        f"    sei\n"
        f"    lda #$35                // RAM under KERNAL/BASIC, I/O visible at $D000-$DFFF\n"
        f"    sta $01\n\n"
        f"    // Set VIC-II Bank 0 ($0000-$3FFF): Bitmap @ $2000, Screen RAM @ $0400\n"
        f"    lda $DD00\n"
        f"    and #$FC\n"
        f"    ora #$03\n"
        f"    sta $DD00\n\n"
        f"    // Copy 1000 bytes of Screen RAM -> $0400\n"
        f"    ldx #$00\n"
        f"copy_screen:\n"
        f"    lda screen_data,x\n"
        f"    sta $0400,x\n"
        f"    lda screen_data+$100,x\n"
        f"    sta $0500,x\n"
        f"    lda screen_data+$200,x\n"
        f"    sta $0600,x\n"
        f"    lda screen_data+$2E8,x\n"
        f"    sta $06E8,x\n"
        f"    inx\n"
        f"    bne copy_screen\n\n"
        f"{color_copy}"
        f"    // Configure VIC-II Bitmap Mode & Colors\n"
        f"    lda #${result.border_color:02X}\n"
        f"    sta $D020               // Border color\n"
        f"    lda #${result.bg_color:02X}\n"
        f"    sta $D021               // Background color\n"
        f"    lda #$18                // Screen @ $0400, Bitmap @ $2000\n"
        f"    sta $D018\n"
        f"    lda #{d016_val}                // {'Multicolor ON' if is_koala else 'Hi-Res (Multicolor OFF)'}\n"
        f"    sta $D016\n"
        f"    lda #$3B                // Bitmap Mode ON, 25 rows, Display ON\n"
        f"    sta $D011\n\n"
        f"{raster_setup}"
        f"{wait_loop}\n"
        f"{raster_irq}"
        f"* = $2000 \"Bitmap Data (8000 bytes)\"\n"
        f"bitmap_data:\n"
        f"{_format_asm_bytes(result.bitmap)}\n\n"
        f"* = $4000 \"Screen & Color Data\"\n"
        f"screen_data:\n"
        f"{_format_asm_bytes(result.screen_ram)}\n"
        f"{color_section}"
    )


def export_koala_scene_project(
    result: LoadScreenResult,
    target_dir: Path,
    *,
    stem: str = "loading_scene",
    source_image: Optional[Image.Image] = None,
    config: Optional[LoadScreenConfig] = None,
) -> Tuple[Path, Path, Path]:
    """Export `<stem>.py` (koala_tool.py scene), `<stem>_art.png`, and `<stem>.kla` into `target_dir`."""
    target_dir.mkdir(parents=True, exist_ok=True)
    clean_stem = re.sub(r"[^a-zA-Z0-9_]+", "_", stem.strip()).strip("_") or "loading_scene"
    art_path = target_dir / f"{clean_stem}_art.png"
    bin_path = target_dir / f"{clean_stem}{result.file_extension}"
    scene_path = target_dir / f"{clean_stem}.py"

    # Save exact cleaned preview PNG (with crisp pixel-aligned title/logo/subtitle) so koala_tool reproduces it cleanly
    art_img = result.preview_image or result.composited_image or source_image
    if art_img is not None:
        art_img.save(art_path)
    bin_path.write_bytes(result.binary_data)

    dither_mode = (config.dither if config else "bayer")
    scene_py = (
        f'"""\n'
        f"{clean_stem} — C64 Koala Loading Screen generated by C64U Studio Load Screen Studio.\n"
        f"Build with F7 (tools/bitmap/koala_tool.py) to regenerate {clean_stem}.kla.\n"
        f'"""\n'
        f"import pathlib\n"
        f"from koala_tool import blit_image\n\n"
        f'OUTPUT = "{clean_stem}"\n'
        f"FULL_RES = True\n"
        f"BG = {result.bg_color}\n\n\n"
        f"def compose(cv):\n"
        f'    art = pathlib.Path(__file__).resolve().parent / "{art_path.name}"\n'
        f'    blit_image(cv, art, dither="{dither_mode}")\n'
    )
    scene_path.write_text(scene_py, encoding="utf-8")
    return scene_path, bin_path, art_path


# =============================================================================
# Importers (Koala .KLA/.KOA, Hi-Res .ART, Game Scene .PY, Viewer .ASM) & Pixel Repacker
# =============================================================================

def decode_koala_bytes(
    data: bytes,
    *,
    border_color: Optional[int] = None,
) -> LoadScreenResult:
    """Decode a genuine C64 Koala Painter binary (10,003 bytes with 2-byte load address, or 10,001 raw)."""
    if len(data) == 10003:
        payload = data[2:]
        binary = data
    elif len(data) == 10001:
        payload = data
        binary = bytes([0x00, 0x60]) + data
    elif len(data) > 10003:
        payload = data[2:10003]
        binary = data[:10003]
    else:
        raise ValueError(f"Expected 10,003 (or 10,001) bytes for Koala .kla, got {len(data)} bytes.")

    bitmap = payload[0:8000]
    screen_ram = payload[8000:9000]
    color_ram = payload[9000:10000]
    bg = payload[10000] & 0x0F
    border = (bg if border_color is None else int(border_color)) & 0x0F

    rows: List[List[int]] = [[bg] * 160 for _ in range(200)]
    for cy in range(25):
        y0 = cy * 8
        for cx in range(40):
            ci = cy * 40 + cx
            x0 = cx * 4
            scr = screen_ram[ci]
            c1 = (scr >> 4) & 0x0F
            c2 = scr & 0x0F
            c3 = color_ram[ci] & 0x0F
            lut4 = (bg, c1, c2, c3)
            boff = ci * 8
            for line in range(8):
                bval = bitmap[boff + line]
                r_y = rows[y0 + line]
                r_y[x0] = lut4[(bval >> 6) & 3]
                r_y[x0 + 1] = lut4[(bval >> 4) & 3]
                r_y[x0 + 2] = lut4[(bval >> 2) & 3]
                r_y[x0 + 3] = lut4[bval & 3]

    preview = _render_indices_to_image(rows, double_wide=True)
    return LoadScreenResult(
        mode="koala",
        width=160,
        height=200,
        bg_color=bg,
        border_color=border,
        bitmap=bytes(bitmap),
        screen_ram=bytes(screen_ram),
        color_ram=bytes(color_ram),
        binary_data=bytes(binary),
        pixel_indices=rows,
        clash_cells=[],
        raw_clash_cells=[],
        cleaned_clash_count=0,
        composited_image=preview.copy(),
        preview_image=preview,
    )


def decode_hires_bytes(
    data: bytes,
    *,
    border_color: int = 0,
) -> LoadScreenResult:
    """Decode a genuine C64 Standard Hi-Res (.art) binary (9,002 bytes with load addr, or 9,000 raw)."""
    if len(data) == 9002:
        payload = data[2:]
        binary = data
    elif len(data) == 9000:
        payload = data
        binary = bytes([0x00, 0x20]) + data
    elif len(data) > 9002:
        payload = data[2:9002]
        binary = data[:9002]
    else:
        raise ValueError(f"Expected 9,002 (or 9,000) bytes for Hi-Res .art, got {len(data)} bytes.")

    bitmap = payload[0:8000]
    screen_ram = payload[8000:9000]
    rows: List[List[int]] = [[0] * 320 for _ in range(200)]
    for cy in range(25):
        y0 = cy * 8
        for cx in range(40):
            ci = cy * 40 + cx
            x0 = cx * 8
            scr = screen_ram[ci]
            fg_c = (scr >> 4) & 0x0F
            bg_c = scr & 0x0F
            boff = ci * 8
            for line in range(8):
                bval = bitmap[boff + line]
                r_y = rows[y0 + line]
                for k in range(8):
                    r_y[x0 + k] = fg_c if ((bval >> (7 - k)) & 1) else bg_c

    preview = _render_indices_to_image(rows, double_wide=False)
    return LoadScreenResult(
        mode="hires",
        width=320,
        height=200,
        bg_color=border_color & 0x0F,
        border_color=border_color & 0x0F,
        bitmap=bytes(bitmap),
        screen_ram=bytes(screen_ram),
        color_ram=b"",
        binary_data=bytes(binary),
        pixel_indices=rows,
        clash_cells=[],
        raw_clash_cells=[],
        cleaned_clash_count=0,
        composited_image=preview.copy(),
        preview_image=preview,
    )


def _extract_asm_byte_block(asm_text: str, label: str, max_bytes: int) -> bytes:
    """Extract `.byte $xx, ...` values following `label:` in a KickAssembler `.asm` file."""
    m = re.search(rf"^\s*{re.escape(label)}\s*:", asm_text, re.MULTILINE)
    if not m:
        return b""
    out = bytearray()
    for line in asm_text[m.end():].splitlines():
        s = line.strip()
        if not s or s.startswith("//") or s.startswith(";"):
            continue
        if s.startswith("*") or (re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*:", s) and not s.lower().startswith(".byte")):
            break
        if ".byte" in s.lower():
            for num in re.findall(r"\$([0-9A-Fa-f]{1,2})|\b(\d{1,3})\b", s.split("//", 1)[0]):
                val = int(num[0], 16) if num[0] else int(num[1])
                out.append(val & 0xFF)
                if len(out) >= max_bytes:
                    return bytes(out)
    return bytes(out)


def import_c64_load_screen(path: Path) -> LoadScreenResult:
    """Import an existing C64 game loading screen from `.kla`/`.koa`, `.art`, `.py` Koala scene, or `.asm`."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Load screen file not found: {p}")
    ext = p.suffix.lower()

    if ext in (".kla", ".koa", ".koala"):
        return decode_koala_bytes(p.read_bytes())

    if ext in (".art", ".hires"):
        return decode_hires_bytes(p.read_bytes())

    if ext == ".asm":
        txt = p.read_text(encoding="utf-8", errors="replace")
        bmp = _extract_asm_byte_block(txt, "bitmap_data", 8000)
        scr = _extract_asm_byte_block(txt, "screen_data", 1000)
        col = _extract_asm_byte_block(txt, "color_data", 1000)
        if len(bmp) < 8000 or len(scr) < 1000:
            raise ValueError(f"Could not find 8000-byte bitmap_data & 1000-byte screen_data in {p.name}.")
        m_bg = re.search(r"lda\s+#\$([0-9A-Fa-f]{1,2})\s*[\r\n]+\s*sta\s+\$D021", txt, re.IGNORECASE)
        bg = int(m_bg.group(1), 16) & 0x0F if m_bg else 0
        m_br = re.search(r"lda\s+#\$([0-9A-Fa-f]{1,2})\s*[\r\n]+\s*sta\s+\$D020", txt, re.IGNORECASE)
        border = int(m_br.group(1), 16) & 0x0F if m_br else 0
        if len(col) == 1000:
            return decode_koala_bytes(bytes([0x00, 0x60]) + bmp + scr + col + bytes([bg]), border_color=border)
        return decode_hires_bytes(bytes([0x00, 0x20]) + bmp + scr, border_color=border)

    if ext == ".py":
        # Check for already-built sibling `.kla` matching OUTPUT = "..." or <stem>.kla
        txt = p.read_text(encoding="utf-8", errors="replace")
        m_out = re.search(r'^\s*OUTPUT\s*=\s*["\']([^"\']+)["\']', txt, re.MULTILINE)
        stem = m_out.group(1) if m_out else p.stem
        for cand in (p.parent / f"{stem}.kla", p.with_suffix(".kla")):
            if cand.is_file() and cand.stat().st_size in (10001, 10003):
                return decode_koala_bytes(cand.read_bytes())
        # Otherwise run tools/bitmap/koala_tool.py to compile the scene into a `.kla`!
        import importlib.util
        import sys as _sys

        repo_root = Path(__file__).resolve().parent.parent.parent
        kt_path = repo_root / "tools" / "bitmap" / "koala_tool.py"
        if not kt_path.is_file():
            raise FileNotFoundError(f"koala_tool.py not found at {kt_path} to compile {p.name}")
        spec = importlib.util.spec_from_file_location("koala_tool", kt_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("Could not load koala_tool.py")
        kt = importlib.util.module_from_spec(spec)
        _sys.modules["koala_tool"] = kt
        spec.loader.exec_module(kt)
        kt.render(p)
        built = p.parent / f"{stem}.kla"
        if not built.is_file():
            built = p.with_suffix(".kla")
        if not built.is_file():
            raise FileNotFoundError(f"koala_tool.py did not produce {stem}.kla from {p.name}")
        return decode_koala_bytes(built.read_bytes())

    raise ValueError(f"Unsupported C64 load screen format: {p.suffix} (use .kla, .koa, .art, .py, or .asm)")


_KOALA_EXTS = frozenset({".kla", ".koa", ".koala"})
_HIRES_EXTS = frozenset({".art", ".hires"})
_SKIP_SCAN_DIRS = frozenset({".git", "__pycache__", "node_modules", "dist", "build", ".venv", "venv"})
_BUILD_KOALA_STEP_RE = re.compile(r"""\(\s*["']koala["']\s*,\s*["']([^"']+)["']\s*\)""")
_ASM_IMPORT_KLA_RE = re.compile(r"""\.import\s+binary\s+["']([^"']+\.(?:kla|koa|koala|art|hires))["']""", re.IGNORECASE)


def _resolve_game_project_root(
    loaded_file: Optional[Path] = None,
    project_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Resolve the active C64 game project directory from a loaded file or folder."""
    from .project import find_manifest

    if project_dir is not None:
        pd = Path(project_dir)
        if pd.is_dir():
            manifest = find_manifest(pd / "build.py")
            return manifest.parent if manifest is not None else pd.resolve()

    if loaded_file is not None:
        lf = Path(loaded_file)
        if lf.is_dir():
            manifest = find_manifest(lf / "build.py")
            return manifest.parent if manifest is not None else lf.resolve()
        manifest = find_manifest(lf)
        if manifest is not None:
            return manifest.parent
        if lf.parent.is_dir():
            return lf.parent.resolve()
    return None


def _is_valid_koala_or_hires_binary(p: Path) -> bool:
    ext = p.suffix.lower()
    if ext not in _KOALA_EXTS and ext not in _HIRES_EXTS:
        return False
    try:
        sz = p.stat().st_size
    except OSError:
        return False
    if ext in _KOALA_EXTS:
        return sz in (10001, 10003)
    return sz in (9000, 9002)


def _is_koala_scene_py(p: Path) -> bool:
    if p.suffix.lower() != ".py":
        return False
    name_l = p.name.lower()
    if name_l == "build.py":
        return False
    try:
        txt = p.read_text(encoding="utf-8", errors="replace")[:4096]
    except OSError:
        return False
    if any(tok in txt for tok in ("koala_tool", "blit_image", "FULL_RES", "BACKGROUND =")):
        return True
    return ("loading" in name_l or "koala" in name_l or "title_screen" in name_l) and "OUTPUT" in txt


def _is_load_screen_asm(p: Path) -> bool:
    if p.suffix.lower() != ".asm":
        return False
    try:
        txt = p.read_text(encoding="utf-8", errors="replace")[:8192]
    except OSError:
        return False
    low = txt.lower()
    if "bitmap_data:" in low and "screen_data:" in low:
        return True
    return bool(_ASM_IMPORT_KLA_RE.search(txt))


def discover_game_load_screens(
    loaded_file: Optional[Path] = None,
    project_dir: Optional[Path] = None,
) -> List[Path]:
    """Auto-detect Koala (`.kla`/`.koa`), Hi-Res (`.art`), scene `.py`, or bitmap `.asm` load screens
    belonging to the currently loaded game project.

    Results are deduplicated and sorted in priority order:
      1. The loaded file itself (if it is already a Koala/Hi-Res screen)
      2. Targets referenced by `("koala", ...)` steps in the game's `build.py` (compiled `.kla` first)
      3. `.kla` / `.koa` / `.koala` files in the project (`loading/` folder prioritized)
      4. `.art` / `.hires` files in the project
      5. Koala `.py` scene scripts (e.g. `loading/loading_scene.py`)
      6. Bitmap viewer `.asm` files containing embedded or imported bitmap data
    """
    found: List[Path] = []
    seen: Set[str] = set()

    def _add(cand: Path) -> None:
        try:
            res = cand.resolve()
        except OSError:
            return
        if not res.is_file():
            return
        key = str(res).lower()
        if key not in seen:
            seen.add(key)
            found.append(res)

    lf_path = Path(loaded_file) if loaded_file is not None else None
    if lf_path is not None and lf_path.is_file() and _is_valid_koala_or_hires_binary(lf_path):
        _add(lf_path)

    root = _resolve_game_project_root(loaded_file=lf_path, project_dir=project_dir)
    if root is None or not root.is_dir():
        return found

    # Guard against scanning an entire repository root when editing a loose standalone file
    is_repo_root = (root / ".git").exists() or (root / "src" / "c64u_studio").is_dir()

    # 1. Inspect build.py manifest for explicit ("koala", "...") steps
    build_py = root / "build.py"
    if build_py.is_file():
        try:
            btxt = build_py.read_text(encoding="utf-8", errors="replace")
        except OSError:
            btxt = ""
        for m in _BUILD_KOALA_STEP_RE.finditer(btxt):
            rel = m.group(1).strip()
            target = (root / rel).resolve()
            # Prefer already-compiled sibling .kla matching OUTPUT or stem
            if target.is_file() and target.suffix.lower() == ".py":
                try:
                    stxt = target.read_text(encoding="utf-8", errors="replace")[:4096]
                except OSError:
                    stxt = ""
                m_out = re.search(r'^\s*OUTPUT\s*=\s*["\']([^"\']+)["\']', stxt, re.MULTILINE)
                stem = m_out.group(1) if m_out else target.stem
                for kla_cand in (target.parent / f"{stem}.kla", target.with_suffix(".kla")):
                    if _is_valid_koala_or_hires_binary(kla_cand):
                        _add(kla_cand)
                if target.parent.is_dir():
                    for sib in sorted(target.parent.iterdir()):
                        if _is_valid_koala_or_hires_binary(sib):
                            _add(sib)
                _add(target)
            elif _is_valid_koala_or_hires_binary(target):
                _add(target)

    # 2. Collect project files (bounded walk so we never crawl huge repos)
    all_files: List[Path] = []
    if is_repo_root:
        try:
            all_files = [p for p in root.iterdir() if p.is_file()]
        except OSError:
            all_files = []
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in sorted(dirnames) if d not in _SKIP_SCAN_DIRS and not d.startswith(".")]
            dp = Path(dirpath)
            # Keep depth reasonable (max 4 levels inside a game project)
            try:
                rel_depth = len(dp.relative_to(root).parts)
            except ValueError:
                rel_depth = 0
            if rel_depth > 4:
                dirnames[:] = []
                continue
            for fn in sorted(filenames):
                all_files.append(dp / fn)

    def _priority_key(p: Path) -> Tuple[int, int, str]:
        try:
            rel_parts = tuple(part.lower() for part in p.relative_to(root).parts)
        except ValueError:
            rel_parts = (p.name.lower(),)
        in_loading = 0 if any("load" in part or "title" in part or "screen" in part for part in rel_parts[:-1]) else 1
        name_hit = 0 if any(k in p.stem.lower() for k in ("load", "title", "splash", "koala")) else 1
        return (in_loading, name_hit, "/".join(rel_parts))

    koala_bins = sorted((p for p in all_files if p.suffix.lower() in _KOALA_EXTS and _is_valid_koala_or_hires_binary(p)), key=_priority_key)
    hires_bins = sorted((p for p in all_files if p.suffix.lower() in _HIRES_EXTS and _is_valid_koala_or_hires_binary(p)), key=_priority_key)
    scene_pys = sorted((p for p in all_files if _is_koala_scene_py(p)), key=_priority_key)
    screen_asms = sorted((p for p in all_files if _is_load_screen_asm(p)), key=_priority_key)

    for grp in (koala_bins, hires_bins, scene_pys, screen_asms):
        for p in grp:
            _add(p)

    return found


def bresenham_line(x0: int, y0: int, x1: int, y1: int) -> List[Tuple[int, int]]:
    """Return exact integer pixel coordinates along a line segment from (x0, y0) to (x1, y1)."""
    pts: List[Tuple[int, int]] = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        pts.append((x, y))
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
    return pts


def flood_fill_indices(
    rows: List[List[int]],
    x: int,
    y: int,
    new_color: int,
    *,
    cell_w: int,
) -> Set[int]:
    """4-connected flood fill on `rows`, returning the set of modified 8x8 cell indices (0..999)."""
    h = len(rows)
    w = len(rows[0]) if h else 0
    if not (0 <= x < w and 0 <= y < h):
        return set()
    target = rows[y][x]
    new_c = new_color & 0x0F
    if target == new_c:
        return set()

    stack: List[Tuple[int, int]] = [(x, y)]
    touched: Set[int] = set()
    while stack:
        cx, cy = stack.pop()
        if not (0 <= cx < w and 0 <= cy < h):
            continue
        if rows[cy][cx] != target:
            continue
        rows[cy][cx] = new_c
        touched.add((cy // 8) * 40 + (cx // cell_w))
        if cx > 0:
            stack.append((cx - 1, cy))
        if cx + 1 < w:
            stack.append((cx + 1, cy))
        if cy > 0:
            stack.append((cx, cy - 1))
        if cy + 1 < h:
            stack.append((cx, cy + 1))
    return touched


def repack_load_screen_result(
    result: LoadScreenResult,
    *,
    dirty_cells: Optional[Set[int]] = None,
    priority_color: Optional[int] = None,
) -> LoadScreenResult:
    """Re-pack edited `result.pixel_indices` into hardware-legal C64 bitmap/screen/color RAM.

    Honors `priority_color` (the color the user just drew) so newly painted strokes are kept
    inside the cell's legal palette when enforcing C64 per-cell color limits.
    """
    rows = result.pixel_indices
    bitmap = bytearray(result.bitmap) if len(result.bitmap) == 8000 else bytearray(8000)
    screen_ram = bytearray(result.screen_ram) if len(result.screen_ram) == 1000 else bytearray(1000)
    has_color_ram = result.mode in ("koala", "mixed")
    color_ram = bytearray(result.color_ram) if (has_color_ram and len(result.color_ram) == 1000) else (
        bytearray(1000) if has_color_ram else bytearray()
    )
    bg = result.bg_color & 0x0F
    hires_set = set(result.hires_rows) if result.mode == "mixed" else set()
    dist2 = _PALETTE_LAB_DIST2
    cells = sorted(dirty_cells) if dirty_cells is not None else list(range(1000))
    clash_set = set(result.clash_cells)

    for ci in cells:
        if not (0 <= ci < 1000):
            continue
        cy, cx = divmod(ci, 40)
        y0 = cy * 8
        cell_is_hires = (result.mode == "hires") or (result.mode == "mixed" and cy in hires_set)

        if cell_is_hires:
            x0 = cx * 8
            counts: Dict[int, int] = {}
            for y in range(y0, y0 + 8):
                r_y = rows[y]
                for x in range(x0, x0 + 8):
                    c = r_y[x]
                    counts[c] = counts.get(c, 0) + 1
            ranked = sorted(counts, key=lambda c: (-counts[c], c))
            if len(ranked) > 2:
                clash_set.add(ci)
                if priority_color is not None and priority_color in counts:
                    other = next((c for c in ranked if c != priority_color), priority_color)
                    bg_c, fg_c = other, priority_color
                else:
                    bg_c, fg_c = ranked[0], ranked[1]
            else:
                clash_set.discard(ci)
                bg_c = ranked[0] if ranked else 0
                fg_c = ranked[1] if len(ranked) > 1 else bg_c
            screen_ram[ci] = ((fg_c & 0x0F) << 4) | (bg_c & 0x0F)
            for line in range(8):
                r_y = rows[y0 + line]
                bval = 0
                for k in range(8):
                    c = r_y[x0 + k]
                    if c != fg_c and c != bg_c:
                        c = fg_c if dist2[c][fg_c] <= dist2[c][bg_c] else bg_c
                        r_y[x0 + k] = c
                    bval = (bval << 1) | (1 if c == fg_c and fg_c != bg_c else 0)
                bitmap[ci * 8 + line] = bval
        else:
            double_wide_in = (result.mode == "mixed")
            step = 2 if double_wide_in else 1
            x0 = cx * 4 * step
            counts = {}
            for y in range(y0, y0 + 8):
                r_y = rows[y]
                for k in range(4):
                    c = r_y[x0 + k * step]
                    if c != bg:
                        counts[c] = counts.get(c, 0) + 1
            ranked = sorted(counts, key=lambda c: (-counts[c], c))
            if len(ranked) > 3:
                clash_set.add(ci)
                if priority_color is not None and priority_color != bg and priority_color in counts:
                    others = [c for c in ranked if c != priority_color][:2]
                    keep = [priority_color] + others
                else:
                    keep = ranked[:3]
                allowed = keep + [bg]
                for y in range(y0, y0 + 8):
                    r_y = rows[y]
                    for k in range(4):
                        xx = x0 + k * step
                        c = r_y[xx]
                        if c not in allowed:
                            nc = min(allowed, key=lambda a: dist2[c][a])
                            r_y[xx] = nc
                            if double_wide_in:
                                r_y[xx + 1] = nc
            else:
                clash_set.discard(ci)
                keep = ranked[:3]
            while len(keep) < 3:
                keep.append(bg)
            c1, c2, c3 = keep[0], keep[1], keep[2]
            screen_ram[ci] = ((c1 & 0x0F) << 4) | (c2 & 0x0F)
            color_ram[ci] = c3 & 0x0F
            code = {bg: 0}
            code.setdefault(c1, 1)
            code.setdefault(c2, 2)
            code.setdefault(c3, 3)
            for line in range(8):
                r_y = rows[y0 + line]
                bval = 0
                for k in range(4):
                    bval = (bval << 2) | code[r_y[x0 + k * step]]
                bitmap[ci * 8 + line] = bval

    result.bitmap = bytes(bitmap)
    result.screen_ram = bytes(screen_ram)
    if has_color_ram:
        result.color_ram = bytes(color_ram)
        result.binary_data = bytes([0x00, 0x60]) + result.bitmap + result.screen_ram + result.color_ram + bytes([bg])
    else:
        result.color_ram = b""
        result.binary_data = bytes([0x00, 0x20]) + result.bitmap + result.screen_ram
    result.clash_cells = sorted(clash_set)
    result.preview_image = _render_indices_to_image(rows, double_wide=(result.mode == "koala"))
    return result


# =============================================================================
# AGY "Retro Arcade Illustrator" (image-generator / Nano Banana) Integration
# =============================================================================

_IMAGE_PATH_RE = re.compile(
    r"(?:file:///)?([A-Za-z]:[\\/][^\s\"'<>|]+?\.(?:png|jpg|jpeg|webp)|/[^\s\"'<>|]+?\.(?:png|jpg|jpeg|webp))",
    re.IGNORECASE,
)


def build_retro_illustrator_prompt(
    user_brief: str,
    *,
    style_name: str = "1980s Arcade Box Art",
    output_png: Path,
    leave_title_room: bool = True,
    title_position: str = "Top",
) -> str:
    """Build a focused prompt instructing AGY to invoke `image-generator` (Retro Arcade Illustrator)."""
    style_desc = ART_STYLE_PRESETS.get(style_name, ART_STYLE_PRESETS["1980s Arcade Box Art"])
    room_note = ""
    if leave_title_room:
        if title_position == "Top":
            room_note = (
                "Leave darker, clean visual breathing room in the upper 22% of the composition "
                "so C64U Studio can composite a gleaming 1980s chrome game title banner cleanly at the top."
            )
        elif title_position == "Bottom":
            room_note = (
                "Leave darker, clean visual breathing room in the lower 22% of the composition "
                "so C64U Studio can composite a gleaming 1980s chrome game title banner cleanly at the bottom."
            )
    return (
        "TASK: Generate a Commodore 64 loading screen illustration using your built-in `image-generator` "
        "(Nano Banana) subagent with Role='Retro Arcade Illustrator'.\n\n"
        f"Artwork Brief: {user_brief.strip()}\n"
        f"Art Direction: {style_desc}\n"
        "Composition Constraints:\n"
        "- Landscape 4:3 or 16:10 full-bleed artwork with bold silhouettes, strong lighting contrast, "
        "and vivid colors that translate cleanly to a 16-color Commodore 64 bitmap.\n"
        "- Do NOT draw any text, watermarks, or logos in the image (C64U Studio will composite the exact "
        "1980s metallic chrome title and credit/prompt banners).\n"
        + (f"- {room_note}\n" if room_note else "")
        + "\nDELIVERY REQUIREMENT:\n"
        f"1. Call `invoke_subagent(TypeName='image-generator', Role='Retro Arcade Illustrator', Prompt=...)`.\n"
        f"2. Copy or save the generated PNG image directly to this exact path: {output_png}\n"
        f"3. Reply with the exact saved file path on its own line: SAVED_IMAGE: {output_png}\n"
    )


def _find_generated_image_path(
    res: AgyPromptResult,
    expected_path: Path,
    search_dir: Path,
) -> Optional[Path]:
    """Locate the generated PNG/JPG/WebP from expected_path, touched_files, search_dir, or response text."""
    if expected_path.is_file() and expected_path.stat().st_size > 128:
        return expected_path

    for fp in reversed(res.touched_files):
        if fp.is_file() and fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            return fp

    if search_dir.is_dir():
        imgs = sorted(
            (p for p in search_dir.rglob("*") if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if imgs:
            return imgs[0]

    for text in (res.response_text or "", res.stderr or ""):
        for match in _IMAGE_PATH_RE.finditer(text):
            raw = match.group(1).strip().rstrip(".,;)]")
            cand = Path(raw)
            if cand.is_file() and cand.stat().st_size > 128:
                return cand
    return None


def generate_ai_load_screen_artwork(
    agy: AgyCliConnector,
    brief: str,
    *,
    style_name: str = "1980s Arcade Box Art",
    output_dir: Optional[Path] = None,
    leave_title_room: bool = True,
    title_position: str = "Top",
    model: str = "",
    effort: str = "medium",
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[Optional[Image.Image], Optional[Path], str]:
    """Invoke AGY's Retro Arcade Illustrator (`image-generator`) to paint loading screen artwork.

    Returns ``(PIL.Image or None, saved_png_path or None, status_or_error_message)``.
    """
    if not brief.strip():
        return (None, None, "Please enter an artwork description first.")

    work_dir = output_dir or Path(tempfile.mkdtemp(prefix="c64u_loadscreen_ai_"))
    work_dir.mkdir(parents=True, exist_ok=True)
    target_png = work_dir / "retro_arcade_artwork.png"
    if target_png.exists():
        try:
            target_png.unlink()
        except OSError:
            pass

    prompt = build_retro_illustrator_prompt(
        brief,
        style_name=style_name,
        output_png=target_png,
        leave_title_room=leave_title_room,
        title_position=title_position,
    )
    if on_status:
        on_status("Launching Retro Arcade Illustrator (AGY image-generator)...")

    res = agy.run_prompt(
        prompt,
        language_mode="py",
        current_code="",
        active_file=target_png,
        open_files=[target_png],
        include_code_context=False,
        continue_conversation=False,
        exec_mode="auto",
        model=model,
        effort=effort,
        provider="agy",
        restrict_to_ide_scope=False,
        on_status=on_status,
    )

    found = _find_generated_image_path(res, target_png, work_dir)
    if found is None:
        err = res.error_message or (res.response_text or "").strip()[:240] or "No image file was produced by AGY."
        return (None, None, f"Retro Arcade Illustrator did not return an image: {err}")

    try:
        if found.resolve() != target_png.resolve():
            shutil.copy2(found, target_png)
            found = target_png
    except OSError:
        pass

    try:
        with Image.open(found) as im:
            loaded = im.convert("RGB").copy()
        return (loaded, found, f"Generated artwork via Retro Arcade Illustrator ({loaded.width}x{loaded.height})")
    except Exception as exc:
        return (None, None, f"Could not open generated image {found}: {exc}")
