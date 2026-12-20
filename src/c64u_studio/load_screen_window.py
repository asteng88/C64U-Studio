"""
Native C64U Load Screen Studio Window for C64U Studio (ModernTtk Fluent UI).

Provides a visual Commodore 64 Load Screen Generator & Pixel Editor powered by:
  - Antigravity's built-in Retro Arcade Illustrator (`image-generator` / Nano Banana)
  - Image Import, Clipboard Paste (`Ctrl+V`), built-in 1980s backdrops, AND direct
    Import of previously written C64 Koala (`.kla`/`.koa`), Hi-Res (`.art`),
    `loading_scene.py`, and `.asm` game load screens
  - Real-time 1980s Metallic Chrome Title & Mathematically Exact Commodore Logo compositor
  - Optimal Per-Cell CIELAB Quantizer with Auto-Cleanup Clashes across:
      * Koala Painter (160x200 `.kla`)
      * Hi-Res Bitmap (320x200 `.art`)
      * Mixed Raster Split (320x200 Hi-Res Title/Logo/Text + 160x200 Koala Art)
  - Interactive Draggable Side-by-Side Split Slider, Pixel-Aligned Zoom (1x-8x), Pan,
    Exact Pixel Hover Cursor, 8x8 Cell Grid, and full C64 Pixel Editor (Pen, Erase,
    Line, Rect, Fill, Pick, Undo/Redo, 16-Color Hardware Palette)
  - 1-Click DMA Run on C64U, Game Project export (`loading_scene.py`), and KickAssembler `.asm` transfer
"""

from __future__ import annotations

import re
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, List, Optional, Set, Tuple

from PIL import Image, ImageGrab, ImageTk

from .compiler import CrossCompiler
from .load_screen import (
    ART_STYLE_PRESETS,
    C64_COLOR_NAMES,
    C64_PALETTE_HEX,
    CHROME_STYLES,
    DITHER_MODES,
    TITLE_POSITIONS,
    LoadScreenConfig,
    LoadScreenResult,
    apply_crt_scanlines,
    bresenham_line,
    convert_to_c64_load_screen,
    discover_game_load_screens,
    export_koala_scene_project,
    flood_fill_indices,
    generate_ai_load_screen_artwork,
    generate_load_screen_asm,
    generate_procedural_retro_backdrop,
    import_c64_load_screen,
    render_clash_heatmap,
    repack_load_screen_result,
)
from .modern_ui import (
    FlatColorButton,
    StudioBadge,
    StudioButton,
    StudioCheckbox,
    StudioCombobox,
    StudioEntry,
    StudioScrollbar,
    StudioSegmentedButton,
    StudioSwitch,
    mtk,
)
from .platform_ui import maximize_window
from .project import add_step, find_manifest


_MODE_DISPLAY_TO_KEY = {
    "Koala 160x200": "koala",
    "Hi-Res 320x200": "hires",
    "Mixed Split": "mixed",
}
_MODE_KEY_TO_DISPLAY = {v: k for k, v in _MODE_DISPLAY_TO_KEY.items()}

_VIEW_DISPLAY_TO_KEY = {
    "C64 Preview": "c64",
    "Side-by-Side": "split",
    "Clash Map": "clash",
}
_VIEW_KEY_TO_DISPLAY = {v: k for k, v in _VIEW_DISPLAY_TO_KEY.items()}


class LoadScreenStudioWindow:
    """First-class C64U Load Screen Generator & Pixel Editor window (ModernTtk + Vector Icons)."""

    PREVIEW_W = 640
    PREVIEW_H = 400
    ZOOM_LEVELS: Tuple[float, ...] = (1.0, 2.0, 3.0, 4.0, 6.0, 8.0)
    MAX_UNDO = 40

    def __init__(self, parent: Any) -> None:
        self.parent = parent
        self.modern = True
        self.win: Optional[tk.Toplevel] = None
        self._source_image: Image.Image = generate_procedural_retro_backdrop("Synthwave Horizon")
        self._source_path: Optional[Path] = None
        self._last_result: Optional[LoadScreenResult] = None
        self._preview_photo: Optional[ImageTk.PhotoImage] = None
        self._recompute_after_id: Optional[str] = None
        self._ai_busy = False
        self._backdrop_cycle = 0
        self._suppress_recompute = False

        # Direct-import / hand-edited mode state
        self._imported_screen_path: Optional[Path] = None
        self._has_pixel_edits: bool = False

        # Interactive Side-by-Side split slider, Pixel-Aligned Zoom & Pan state
        self._canvas_w: int = self.PREVIEW_W
        self._canvas_h: int = self.PREVIEW_H
        self._resize_after_id: Optional[str] = None
        self._split_ratio: float = 0.5
        self._dragging_split: bool = False
        self._zoom: float = 1.0
        self._pan_x: float = 0.0  # Logical 320x200 origin X
        self._pan_y: float = 0.0  # Logical 320x200 origin Y
        self._view_crop: Tuple[int, int, int, int] = (0, 0, 320, 200)  # Exact integer crop shared by image + grid + hover!
        self._panning: bool = False
        self._space_held: bool = False
        self._pan_start_canvas: Tuple[int, int] = (0, 0)
        self._pan_start_offset: Tuple[float, float] = (0.0, 0.0)

        # Pixel Editor tool state
        self._active_tool: str = "pen"  # pen, erase, line, rect, fill, pick, pan
        self._active_color: int = 1  # C64 White
        self._brush_size: int = 1
        self._stroke_active: bool = False
        self._stroke_start_px: Optional[Tuple[int, int]] = None
        self._stroke_last_px: Optional[Tuple[int, int]] = None
        self._hover_pixel: Optional[Tuple[int, int]] = None
        self._undo_stack: List[Tuple[List[List[int]], int]] = []
        self._redo_stack: List[Tuple[List[List[int]], int]] = []
        self._tool_buttons: dict[str, Any] = {}
        self._swatch_buttons: List[tk.Button] = []
        self._mode_seg: Any = None
        self._view_seg: Any = None
        self._metrics_badge: Any = None

    def _palette(self) -> dict[str, str]:
        p = mtk.ThemeManager.instance().palette
        return {
            "bg": p.bg,
            "card": p.surface,
            "card_alt": getattr(p, "surface_alt", p.surface),
            "border": p.border,
            "fg": p.fg,
            "muted": p.fg_muted,
            "accent": p.primary,
            "accent_fg": "#FFFFFF",
            "success": p.success,
            "warn": p.warning,
            "danger": p.danger,
            "input_bg": p.input_bg,
            "font": getattr(p, "font_family", "Segoe UI" if tk.TkVersion else "DejaVu Sans"),
        }

    def _default_game_title(self) -> str:
        loaded = getattr(self.parent, "loaded_file", None)
        if loaded is not None:
            stem = loaded.stem
            if stem.lower() == "build" and loaded.parent.name:
                stem = loaded.parent.name
            cleaned = re.sub(r"[_\-]+", " ", stem).strip().upper()
            if cleaned and cleaned != "UNTITLED":
                return cleaned
        return "C64U STUDIO"

    def show(self) -> tk.Toplevel:
        if self.win is not None and self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()
            return self.win

        pal = self._palette()
        self._pal = pal
        win = tk.Toplevel(self.parent.root)
        self.win = win
        if hasattr(self.parent, "_apply_application_icon"):
            self.parent._apply_application_icon(win)
        win.title("C64U Load Screen Studio — AI Illustrator, Koala Importer & Pixel Editor")
        win.configure(bg=pal["bg"])
        win.minsize(1140, 740)
        win.geometry("1260x840")

        # Tk state variables
        self.var_style = tk.StringVar(master=win, value="1980s Arcade Box Art")
        self.var_title = tk.StringVar(master=win, value=self._default_game_title())
        self.var_credit = tk.StringVar(master=win, value="BUILT WITH C64U-STUDIO")
        self.var_subtitle = tk.StringVar(master=win, value="PRESS ANY KEY OR FIRE TO START")
        self.var_chrome = tk.StringVar(master=win, value="Classic 80s Chrome")
        self.var_title_pos = tk.StringVar(master=win, value="Top")
        self.var_made_on = tk.BooleanVar(master=win, value=True)
        self.var_header_c64_logo = tk.BooleanVar(master=win, value=True)
        self.var_made_for_u = tk.BooleanVar(master=win, value=True)
        self.var_bottom_prompt = tk.BooleanVar(master=win, value=True)
        self.var_title_shadow = tk.BooleanVar(master=win, value=True)
        self.var_title_3d = tk.BooleanVar(master=win, value=True)
        self.var_frame = tk.BooleanVar(master=win, value=False)
        self.var_mode = tk.StringVar(master=win, value="koala")
        self.var_dither = tk.StringVar(master=win, value="bayer")
        self.var_dither_str = tk.DoubleVar(master=win, value=0.55)
        self.var_auto_clean = tk.BooleanVar(master=win, value=True)
        self.var_bg = tk.StringVar(master=win, value="Auto")
        self.var_border = tk.StringVar(master=win, value="0: Black")
        self.var_contrast = tk.DoubleVar(master=win, value=1.15)
        self.var_saturation = tk.DoubleVar(master=win, value=1.20)
        self.var_view = tk.StringVar(master=win, value="c64")
        self.var_scanlines = tk.BooleanVar(master=win, value=True)
        self.var_cell_grid = tk.BooleanVar(master=win, value=False)
        self.var_brush = tk.StringVar(master=win, value="1px")
        self.var_zoom_lbl = tk.StringVar(master=win, value="1x")
        self.var_cursor_info = tk.StringVar(
            master=win, value="Color: 1 White (#FFFFFF)  |  Hover canvas to inspect pixel & cell"
        )
        self.var_status = tk.StringVar(
            master=win,
            value="Ready — Generate AI artwork, import an existing .KLA/.ART game screen, or zoom & paint pixel-by-pixel.",
        )
        self.var_metrics = tk.StringVar(master=win, value="Koala 160x200 | 10,003 bytes")

        self._build_layout(win, pal)

        # Bind live recompute on conversion parameters
        for var in (
            self.var_title,
            self.var_credit,
            self.var_subtitle,
            self.var_chrome,
            self.var_title_pos,
            self.var_made_on,
            self.var_header_c64_logo,
            self.var_made_for_u,
            self.var_bottom_prompt,
            self.var_title_shadow,
            self.var_title_3d,
            self.var_frame,
            self.var_dither,
            self.var_auto_clean,
            self.var_bg,
            self.var_border,
        ):
            var.trace_add("write", lambda *_: self._on_conversion_param_changed())

        self.var_mode.trace_add("write", lambda *_: self._on_mode_var_changed())
        self.var_view.trace_add("write", lambda *_: self._on_view_var_changed())
        for disp_var in (self.var_scanlines, self.var_cell_grid):
            disp_var.trace_add("write", lambda *_: self.redraw_preview())
        self.var_brush.trace_add("write", lambda *_: self._on_brush_changed())

        # Keyboard shortcuts (guarded so typing in inputs never hijacks keys)
        win.bind("<Control-v>", lambda _e: self._paste_clipboard_image())
        win.bind("<Control-V>", lambda _e: self._paste_clipboard_image())
        win.bind("<Control-z>", lambda _e: self.action_undo())
        win.bind("<Control-Z>", lambda _e: self.action_undo())
        win.bind("<Control-y>", lambda _e: self.action_redo())
        win.bind("<Control-Y>", lambda _e: self.action_redo())
        win.bind("<KeyPress-space>", self._on_space_press)
        win.bind("<KeyRelease-space>", self._on_space_release)
        win.bind("<Key>", self._on_shortcut_key)

        self.recompute_now()
        if getattr(self.parent, "loaded_file", None) is not None:
            self.action_detect_game_koala(auto=True)
        maximize_window(win)
        return win

    def _on_conversion_param_changed(self) -> None:
        if self._suppress_recompute:
            return
        self._schedule_recompute(60)

    def _on_mode_var_changed(self) -> None:
        key = self.var_mode.get() or "koala"
        disp = _MODE_KEY_TO_DISPLAY.get(key, "Koala 160x200")
        if self._mode_seg is not None and self._mode_seg.get() != disp:
            self._mode_seg.set(disp, notify=False)
        if not self._suppress_recompute:
            self._schedule_recompute(60)

    def _on_view_var_changed(self) -> None:
        key = self.var_view.get() or "c64"
        disp = _VIEW_KEY_TO_DISPLAY.get(key, "C64 Preview")
        if self._view_seg is not None and self._view_seg.get() != disp:
            self._view_seg.set(disp, notify=False)
        self.redraw_preview()

    def _on_brush_changed(self) -> None:
        raw = (self.var_brush.get() or "1px").replace("px", "").strip()
        try:
            self._brush_size = max(1, min(4, int(raw)))
        except ValueError:
            self._brush_size = 1

    def _is_typing_widget(self, w: Any) -> bool:
        return isinstance(w, (tk.Entry, tk.Text))

    def _on_space_press(self, event: tk.Event) -> None:
        if self._is_typing_widget(event.widget):
            return
        self._space_held = True
        if hasattr(self, "preview_canvas"):
            self.preview_canvas.configure(cursor="fleur")

    def _on_space_release(self, _event: tk.Event) -> None:
        self._space_held = False
        self._sync_canvas_cursor()

    def _on_shortcut_key(self, event: tk.Event) -> None:
        if self._is_typing_widget(event.widget):
            return
        ch = (event.char or "").lower()
        key_map = {
            "p": "pen",
            "e": "erase",
            "l": "line",
            "r": "rect",
            "f": "fill",
            "i": "pick",
            "h": "pan",
        }
        if ch in key_map:
            self.set_tool(key_map[ch])
        elif ch in ("+", "="):
            self.zoom_in()
        elif ch == "-":
            self.zoom_out()
        elif ch == "0":
            self.zoom_reset()
        elif ch == "g":
            self.var_cell_grid.set(not self.var_cell_grid.get())

    def _build_layout(self, win: tk.Toplevel, pal: dict[str, str]) -> None:
        ui_font = pal["font"]

        # 1. Unified ModernTtk Header Bar
        hdr = mtk.Frame(win, surface_role="surface", padx=14, pady=8)
        hdr.pack(fill="x", padx=12, pady=(10, 6))
        mtk.Label(
            hdr,
            text="C64U Load Screen Studio",
            surface_role="surface",
            bold=True,
            font_size_delta=3,
        ).pack(side="left")
        mtk.Label(
            hdr,
            text="  •  AGY Illustrator, Koala Importer & Pixel Editor",
            surface_role="surface",
            muted=True,
        ).pack(side="left")
        self._metrics_badge = StudioBadge(
            hdr,
            text=self.var_metrics.get(),
            bootstyle="success-subtle",
            height=24,
            padx=10,
        )
        self._metrics_badge.pack(side="right")

        # 2. Bottom Status + ModernTtk Icon Action Footer (side="bottom" first so ALWAYS visible!)
        footer_wrap = mtk.Frame(win, surface_role="bg")
        footer_wrap.pack(side="bottom", fill="x", padx=12, pady=(4, 10))

        status_bar = mtk.Frame(footer_wrap, surface_role="surface", padx=12, pady=5)
        status_bar.pack(fill="x", pady=(0, 6))
        self._progress_bar = mtk.ProgressBar(
            status_bar,
            value=0.0,
            maximum=100.0,
            mode="indeterminate",
            show_percent=False,
            bootstyle="primary",
            width=220,
            height=12,
        )
        self._progress_bar.stop()
        mtk.Label(
            status_bar,
            textvariable=self.var_status,
            surface_role="surface",
            anchor="w",
            font_size_delta=-1,
        ).pack(side="left", fill="x", expand=True)

        btn_bar = mtk.Frame(footer_wrap, surface_role="bg")
        btn_bar.pack(fill="x")

        self.btn_run_c64u = StudioButton(
            btn_bar,
            text="Run on C64U (DMA)",
            icon="play",
            bootstyle="success-pill",
            height=34,
            padx=14,
            command=self.action_run_on_c64u,
        )
        self.btn_run_c64u.pack(side="left", padx=(0, 8))

        self.btn_export_bin = StudioButton(
            btn_bar,
            text="Export .KLA / .ART",
            icon="download",
            bootstyle="primary-pill",
            height=34,
            padx=14,
            command=self.action_export_binary,
        )
        self.btn_export_bin.pack(side="left", padx=(0, 8))

        self.btn_export_project = StudioButton(
            btn_bar,
            text="Add to Project",
            icon="package_plus",
            bootstyle="info-subtle-pill",
            height=34,
            padx=12,
            command=self.action_export_to_project,
        )
        self.btn_export_project.pack(side="left", padx=(0, 8))

        self.btn_send_asm = StudioButton(
            btn_bar,
            text="Send ASM to Editor",
            icon="code",
            bootstyle="secondary-subtle-pill",
            height=34,
            padx=12,
            command=self.action_send_asm_to_editor,
        )
        self.btn_send_asm.pack(side="left", padx=(0, 8))

        self.btn_save_png = StudioButton(
            btn_bar,
            text="Save PNG",
            icon="save",
            bootstyle="secondary-outline-pill",
            height=34,
            padx=12,
            command=self.action_save_preview_png,
        )
        self.btn_save_png.pack(side="left")

        StudioButton(
            btn_bar,
            text="Close",
            icon="close",
            bootstyle="secondary-outline-pill",
            height=34,
            padx=12,
            command=win.destroy,
        ).pack(side="right")

        # 3. Main Two-Pane Body
        body = mtk.Frame(win, surface_role="bg")
        body.pack(side="top", fill="both", expand=True, padx=12, pady=2)

        # Left Controls Column (ModernTtk Cards inside scrollable canvas)
        left_outer = mtk.Frame(body, surface_role="bg", width=455)
        left_outer.pack(side="left", fill="y", padx=(0, 10))
        left_outer.pack_propagate(False)

        left_canvas = tk.Canvas(left_outer, bg=pal["bg"], highlightthickness=0, bd=0)
        left_sb = StudioScrollbar(left_outer, orient="vertical", command=left_canvas.yview)
        left_inner = mtk.Frame(left_canvas, surface_role="bg")
        left_inner.bind("<Configure>", lambda _e: left_canvas.configure(scrollregion=left_canvas.bbox("all")))
        left_win_id = left_canvas.create_window((0, 0), window=left_inner, anchor="nw")
        left_canvas.bind("<Configure>", lambda e: left_canvas.itemconfigure(left_win_id, width=e.width))
        left_canvas.configure(yscrollcommand=left_sb.set)
        left_canvas.pack(side="left", fill="both", expand=True)
        left_sb.pack(side="right", fill="y")

        def _card(title: str) -> tk.Widget:
            c = mtk.Card(left_inner, title=title, padding=10)
            c.pack(fill="x", pady=(0, 8))
            return c.body

        # Card 1: AGY Retro Arcade Illustrator & Game Screen Source
        c_ai = _card("1. Retro Arcade Illustrator & Game Screen")
        mtk.Label(
            c_ai,
            text="Artwork Prompt (AGY Nano Banana image-generator):",
            surface_role="surface",
            muted=True,
            font_size_delta=-1,
            anchor="w",
        ).pack(fill="x")
        self.txt_prompt = tk.Text(
            c_ai,
            height=3,
            bg=pal["input_bg"],
            fg=pal["fg"],
            insertbackground=pal["fg"],
            relief="flat",
            wrap="word",
            font=(ui_font, 9),
            highlightbackground=pal["border"],
            highlightthickness=1,
            padx=8,
            pady=5,
        )
        self.txt_prompt.pack(fill="x", pady=(2, 6))
        self.txt_prompt.insert(
            "1.0",
            "High-drama 1980s retro arcade action scene with bold silhouetted heroes, glowing neon spotlights, and dynamic energy motion",
        )

        row_style = mtk.Frame(c_ai, surface_role="surface")
        row_style.pack(fill="x", pady=(0, 6))
        mtk.Label(row_style, text="Art Style", surface_role="surface", bold=True).pack(side="left", padx=(0, 8))
        StudioCombobox(
            row_style,
            values=list(ART_STYLE_PRESETS.keys()),
            textvariable=self.var_style,
            width=260,
            height=30,
        ).pack(side="right", fill="x", expand=True)

        self.btn_generate_ai = StudioButton(
            c_ai,
            text="Generate with AGY Illustrator",
            icon="sparkles",
            bootstyle="primary-pill",
            height=32,
            padx=12,
            command=self.action_generate_ai_artwork,
        )
        self.btn_generate_ai.pack(fill="x", pady=(0, 5))

        self.btn_new_screen = StudioButton(
            c_ai,
            text="Create a New Screen",
            icon="file_plus",
            bootstyle="info-subtle-pill",
            height=30,
            padx=12,
            command=self.action_create_new_screen,
        )
        self.btn_new_screen.pack(fill="x", pady=(0, 5))

        row_koala = mtk.Frame(c_ai, surface_role="surface")
        row_koala.pack(fill="x", pady=(0, 5))
        self.btn_detect_koala = StudioButton(
            row_koala,
            text="Find Game Koala",
            icon="search",
            bootstyle="success-subtle-pill",
            height=30,
            padx=10,
            command=lambda: self.action_detect_game_koala(auto=False),
        )
        self.btn_detect_koala.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self.btn_import_koala = StudioButton(
            row_koala,
            text="Import .KLA / .ART...",
            icon="folder_open",
            bootstyle="info-subtle-pill",
            height=30,
            padx=10,
            command=self.action_import_c64_screen,
        )
        self.btn_import_koala.pack(side="left", fill="x", expand=True)

        row_src = mtk.Frame(c_ai, surface_role="surface")
        row_src.pack(fill="x")
        StudioButton(
            row_src,
            text="Image",
            icon="file_image",
            bootstyle="secondary-subtle-pill",
            height=28,
            padx=8,
            command=self.action_import_image,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        StudioButton(
            row_src,
            text="Paste",
            icon="clipboard_paste",
            bootstyle="secondary-subtle-pill",
            height=28,
            padx=8,
            command=self._paste_clipboard_image,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        StudioButton(
            row_src,
            text="Backdrop",
            icon="sun",
            bootstyle="secondary-subtle-pill",
            height=28,
            padx=8,
            command=self.action_cycle_backdrop,
        ).pack(side="left", fill="x", expand=True)

        # Card 2: Showcase Header Badges, 3D Chrome Title & Bottom Prompt
        c_comp = _card("2. Header Badges, 3D Chrome Title & Footer")
        row_t = mtk.Frame(c_comp, surface_role="surface")
        row_t.pack(fill="x", pady=(0, 5))
        mtk.Label(row_t, text="Title", surface_role="surface", bold=True, width=8, anchor="w").pack(side="left")
        StudioEntry(row_t, textvariable=self.var_title, placeholder="DODGEBALL '88", width=300, height=30).pack(
            side="right", fill="x", expand=True
        )

        row_ch = mtk.Frame(c_comp, surface_role="surface")
        row_ch.pack(fill="x", pady=(0, 6))
        mtk.Label(row_ch, text="Chrome", surface_role="surface", muted=True).pack(side="left", padx=(0, 4))
        StudioCombobox(
            row_ch, values=list(CHROME_STYLES), textvariable=self.var_chrome, width=170, height=28
        ).pack(side="left", padx=(0, 8))
        mtk.Label(row_ch, text="Pos", surface_role="surface", muted=True).pack(side="left", padx=(0, 4))
        StudioCombobox(
            row_ch, values=list(TITLE_POSITIONS), textvariable=self.var_title_pos, width=90, height=28
        ).pack(side="right")

        # Main Game Title Effects (Drop Shadow, 3D Extrusion, Arcade Frame)
        row_fx = mtk.Frame(c_comp, surface_role="surface")
        row_fx.pack(fill="x", pady=(0, 6))
        self.chk_title_shadow = StudioCheckbox(
            row_fx, text="Title Shadow", variable=self.var_title_shadow, bootstyle="primary"
        )
        self.chk_title_shadow.pack(side="left", padx=(0, 10))
        self.chk_title_3d = StudioCheckbox(
            row_fx, text="3D Title", variable=self.var_title_3d, bootstyle="primary"
        )
        self.chk_title_3d.pack(side="left", padx=(0, 10))
        StudioCheckbox(row_fx, text="Frame", variable=self.var_frame, bootstyle="primary").pack(side="left")

        # Top Showcase Header Bar Checkboxes
        mtk.Label(c_comp, text="Top Header Bar Badges", surface_role="surface", muted=True).pack(
            anchor="w", pady=(2, 3)
        )
        row_hdr1 = mtk.Frame(c_comp, surface_role="surface")
        row_hdr1.pack(fill="x", pady=(0, 4))
        self.chk_made_on = StudioCheckbox(
            row_hdr1, text="Made On C64U Studio", variable=self.var_made_on, bootstyle="primary"
        )
        self.chk_made_on.pack(side="left", padx=(0, 10))
        self.chk_header_c64_logo = StudioCheckbox(
            row_hdr1, text="Commodore Logo", variable=self.var_header_c64_logo, bootstyle="primary"
        )
        self.chk_header_c64_logo.pack(side="left")

        row_hdr2 = mtk.Frame(c_comp, surface_role="surface")
        row_hdr2.pack(fill="x", pady=(0, 6))
        self.chk_made_for_u = StudioCheckbox(
            row_hdr2,
            text="Made For U + C64 Color Bar",
            variable=self.var_made_for_u,
            bootstyle="primary",
        )
        self.chk_made_for_u.pack(side="left")

        # Bottom Prompt Bar Checkbox + Editable Prompt Text
        row_p_chk = mtk.Frame(c_comp, surface_role="surface")
        row_p_chk.pack(fill="x", pady=(0, 4))
        self.chk_bottom_prompt = StudioCheckbox(
            row_p_chk,
            text="Bottom Prompt Text",
            variable=self.var_bottom_prompt,
            bootstyle="primary",
        )
        self.chk_bottom_prompt.pack(side="left")

        row_sub = mtk.Frame(c_comp, surface_role="surface")
        row_sub.pack(fill="x", pady=(0, 4))
        mtk.Label(row_sub, text="Prompt", surface_role="surface", bold=True, width=8, anchor="w").pack(side="left")
        StudioEntry(
            row_sub,
            textvariable=self.var_subtitle,
            placeholder="PRESS ANY KEY OR FIRE TO START",
            width=300,
            height=30,
        ).pack(side="right", fill="x", expand=True)

        # Card 3: C64 Hardware Bitmap Conversion & Quantizer
        c_c64 = _card("3. C64 Bitmap Format & Clash Cleanup")
        self._mode_seg = StudioSegmentedButton(
            c_c64,
            values=list(_MODE_DISPLAY_TO_KEY.keys()),
            default=_MODE_KEY_TO_DISPLAY.get(self.var_mode.get(), "Koala 160x200"),
            pill=True,
            bootstyle="primary",
            height=30,
            command=lambda disp: self.var_mode.set(_MODE_DISPLAY_TO_KEY.get(disp, "koala")),
        )
        self._mode_seg.pack(fill="x", pady=(0, 7))

        row_cl = mtk.Frame(c_c64, surface_role="surface")
        row_cl.pack(fill="x", pady=(0, 6))
        self.chk_auto_clean = StudioSwitch(
            row_cl,
            text="Auto-Cleanup Clashes",
            variable=self.var_auto_clean,
            bootstyle="success",
        )
        self.chk_auto_clean.pack(side="left")
        btn_help_cl = StudioButton(
            row_cl,
            text="",
            icon="badge_help",
            bootstyle="secondary-ghost-pill",
            height=26,
            width=30,
            padx=4,
            command=self._show_clash_help,
        )
        btn_help_cl.pack(side="right")
        mtk.Tooltip(btn_help_cl, text="What are C64 color clashes?")

        row_d = mtk.Frame(c_c64, surface_role="surface")
        row_d.pack(fill="x", pady=(0, 5))
        mtk.Label(row_d, text="Dither", surface_role="surface", muted=True).pack(side="left", padx=(0, 4))
        StudioCombobox(row_d, values=list(DITHER_MODES), textvariable=self.var_dither, width=105, height=28).pack(
            side="left", padx=(0, 8)
        )
        bg_choices = ["Auto"] + [f"{i}: {name}" for i, name in enumerate(C64_COLOR_NAMES)]
        mtk.Label(row_d, text="BG", surface_role="surface", muted=True).pack(side="left", padx=(0, 4))
        StudioCombobox(row_d, values=bg_choices, textvariable=self.var_bg, width=130, height=28).pack(
            side="right", fill="x", expand=True
        )

        row_b = mtk.Frame(c_c64, surface_role="surface")
        row_b.pack(fill="x", pady=(0, 5))
        mtk.Label(row_b, text="Border", surface_role="surface", muted=True).pack(side="left", padx=(0, 4))
        StudioCombobox(
            row_b,
            values=[f"{i}: {name}" for i, name in enumerate(C64_COLOR_NAMES)],
            textvariable=self.var_border,
            width=125,
            height=28,
        ).pack(side="left", padx=(0, 8))
        mtk.Label(row_b, text="Dither %", surface_role="surface", muted=True).pack(side="left", padx=(0, 4))
        tk.Scale(
            row_b,
            from_=0.0,
            to=1.0,
            resolution=0.05,
            orient="horizontal",
            variable=self.var_dither_str,
            showvalue=False,
            bg=pal["card"],
            fg=pal["fg"],
            highlightthickness=0,
            troughcolor=pal["input_bg"],
            activebackground=pal["accent"],
            command=lambda _v: self._schedule_recompute(90),
        ).pack(side="left", fill="x", expand=True)

        for lbl_txt, var in (("Contrast", self.var_contrast), ("Saturation", self.var_saturation)):
            r_sl = mtk.Frame(c_c64, surface_role="surface")
            r_sl.pack(fill="x", pady=1)
            mtk.Label(r_sl, text=lbl_txt, surface_role="surface", muted=True, width=10, anchor="w").pack(side="left")
            tk.Scale(
                r_sl,
                from_=0.5,
                to=2.0,
                resolution=0.05,
                orient="horizontal",
                variable=var,
                showvalue=True,
                bg=pal["card"],
                fg=pal["fg"],
                highlightthickness=0,
                troughcolor=pal["input_bg"],
                activebackground=pal["accent"],
                command=lambda _v: self._schedule_recompute(90),
            ).pack(side="left", fill="x", expand=True)

        # =====================================================================
        # Right Live Preview + Pixel-Aligned Zoom/Pan + Pixel Editor Panel
        # =====================================================================
        # Use a true expanding Frame (not mtk.Card, which sizes to reqheight) so the canvas fills 100% of monitor height!
        right_in = mtk.Frame(body, surface_role="surface", padx=10, pady=10)
        right_in.configure(highlightbackground=pal["border"], highlightthickness=1)
        right_in.pack(side="left", fill="both", expand=True)

        # Row 1: View Mode Segmented Switcher + Cell Grid / Scanlines Switches
        view_bar = mtk.Frame(right_in, surface_role="surface")
        view_bar.pack(fill="x", pady=(0, 6))

        self._view_seg = StudioSegmentedButton(
            view_bar,
            values=list(_VIEW_DISPLAY_TO_KEY.keys()),
            default=_VIEW_KEY_TO_DISPLAY.get(self.var_view.get(), "C64 Preview"),
            pill=True,
            bootstyle="info",
            height=28,
            command=lambda disp: self.var_view.set(_VIEW_DISPLAY_TO_KEY.get(disp, "c64")),
        )
        self._view_seg.pack(side="left")

        StudioSwitch(view_bar, text="Scanlines", variable=self.var_scanlines, bootstyle="primary").pack(side="right")
        StudioSwitch(view_bar, text="8x8 Grid", variable=self.var_cell_grid, bootstyle="info").pack(
            side="right", padx=(0, 12)
        )

        # Row 2: ModernTtk Icon Pixel Editor Toolbar + Undo/Redo + Zoom
        edit_bar = mtk.Frame(right_in, surface_role="surface_alt", padx=8, pady=5)
        edit_bar.pack(fill="x", pady=(0, 6))

        self._tool_buttons = {}
        for tid, lbl, ic, tip in (
            ("pen", "Pen", "pencil", "Pen Tool (P)"),
            ("erase", "Erase", "eraser", "Eraser (E)"),
            ("line", "Line", "move_diagonal", "Line Tool (L)"),
            ("rect", "Rect", "square", "Rectangle Tool (R)"),
            ("fill", "Fill", "paint_bucket", "Flood Fill (F)"),
            ("pick", "Pick", "pipette", "Color Picker (I / Right-Click)"),
            ("pan", "Pan", "move", "Pan Viewport (H / Space+Drag)"),
        ):
            b = StudioButton(
                edit_bar,
                text=lbl,
                icon=ic,
                bootstyle="secondary-subtle-pill",
                height=28,
                padx=8,
                command=lambda t=tid: self.set_tool(t),
            )
            b.pack(side="left", padx=(0, 3))
            mtk.Tooltip(b, text=tip)
            self._tool_buttons[tid] = b

        StudioCombobox(
            edit_bar,
            values=["1px", "2px", "3px", "4px"],
            textvariable=self.var_brush,
            width=64,
            height=28,
        ).pack(side="left", padx=(4, 6))

        self.btn_undo = StudioButton(
            edit_bar,
            text="",
            icon="undo",
            bootstyle="secondary-subtle-pill",
            height=28,
            width=32,
            padx=6,
            command=self.action_undo,
        )
        self.btn_undo.pack(side="left", padx=(0, 3))
        mtk.Tooltip(self.btn_undo, text="Undo (Ctrl+Z)")

        self.btn_redo = StudioButton(
            edit_bar,
            text="",
            icon="redo",
            bootstyle="secondary-subtle-pill",
            height=28,
            width=32,
            padx=6,
            command=self.action_redo,
        )
        self.btn_redo.pack(side="left", padx=(0, 4))
        mtk.Tooltip(self.btn_redo, text="Redo (Ctrl+Y)")

        # Right side of edit bar: Zoom Out, Zoom %, Zoom In, Fit
        btn_fit = StudioButton(
            edit_bar,
            text="Fit",
            icon="maximize",
            bootstyle="secondary-outline-pill",
            height=28,
            padx=8,
            command=self.zoom_reset,
        )
        btn_fit.pack(side="right", padx=(3, 0))
        mtk.Tooltip(btn_fit, text="Reset Zoom (0)")

        btn_zin = StudioButton(
            edit_bar,
            text="",
            icon="zoom_in",
            bootstyle="secondary-subtle-pill",
            height=28,
            width=30,
            padx=5,
            command=self.zoom_in,
        )
        btn_zin.pack(side="right", padx=(2, 0))
        mtk.Tooltip(btn_zin, text="Zoom In (+ / Wheel Up)")

        mtk.Label(
            edit_bar,
            textvariable=self.var_zoom_lbl,
            surface_role="surface_alt",
            bold=True,
            width=4,
            anchor="center",
        ).pack(side="right", padx=2)

        btn_zout = StudioButton(
            edit_bar,
            text="",
            icon="zoom_out",
            bootstyle="secondary-subtle-pill",
            height=28,
            width=30,
            padx=5,
            command=self.zoom_out,
        )
        btn_zout.pack(side="right")
        mtk.Tooltip(btn_zout, text="Zoom Out (- / Wheel Down)")

        # Row 3: 16-Color C64 Hardware Palette Swatches + Live Pixel/Cell Inspector
        # Packed side="bottom" BEFORE the center canvas host so it always anchors cleanly to the bottom!
        pal_wrap = mtk.Frame(right_in, surface_role="surface_alt", padx=8, pady=6)
        pal_wrap.pack(side="bottom", fill="x")

        swatch_row = mtk.Frame(pal_wrap, surface_role="surface_alt")
        swatch_row.pack(fill="x", pady=(0, 4))
        self._swatch_buttons = []
        for idx, hex_col in enumerate(C64_PALETTE_HEX):
            fg_txt = "#000000" if idx in (1, 3, 7, 13, 15) else "#FFFFFF"
            sw = FlatColorButton(
                swatch_row,
                text=f"{idx:X}",
                command=lambda ci=idx: self.set_active_color(ci),
                bg=hex_col,
                fg=fg_txt,
                activebackground=hex_col,
                activeforeground=fg_txt,
                relief="flat",
                bd=0,
                highlightthickness=2,
                highlightbackground=pal["border"],
                width=2,
                pady=2,
                font=(ui_font, 8, "bold"),
                cursor="hand2",
            )
            sw.pack(side="left", fill="x", expand=True, padx=1)
            mtk.Tooltip(sw, text=f"{idx}: {C64_COLOR_NAMES[idx]} ({hex_col})")
            self._swatch_buttons.append(sw)

        info_row = mtk.Frame(pal_wrap, surface_role="surface_alt")
        info_row.pack(fill="x")
        mtk.Label(
            info_row,
            textvariable=self.var_cursor_info,
            surface_role="surface_alt",
            muted=True,
            font_size_delta=-1,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        mtk.Label(
            info_row,
            text="Wheel=Zoom • Mid/Space+Drag=Pan • Right-Click=Pick",
            surface_role="surface_alt",
            muted=True,
            font_size_delta=-1,
        ).pack(side="right")

        # Dynamic Aspect-Preserving Canvas Host (fills ALL remaining monitor real estate!)
        self.canvas_host = mtk.Frame(right_in, surface_role="surface")
        self.canvas_host.pack(side="top", fill="both", expand=True, pady=(2, 6))

        self.preview_canvas = tk.Canvas(
            self.canvas_host,
            width=self._canvas_w,
            height=self._canvas_h,
            bg="#000000",
            highlightbackground=pal["border"],
            highlightthickness=1,
        )
        self.preview_canvas.place(relx=0.5, rely=0.5, anchor="center")
        self.canvas_host.bind("<Configure>", self._on_canvas_host_resize)

        self.preview_canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.preview_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.preview_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.preview_canvas.bind("<Motion>", self._on_canvas_hover)
        self.preview_canvas.bind("<Leave>", self._on_canvas_leave)
        self.preview_canvas.bind("<ButtonPress-3>", self._on_canvas_right_click)
        self.preview_canvas.bind("<ButtonPress-2>", self._on_canvas_mid_press)
        self.preview_canvas.bind("<B2-Motion>", self._on_canvas_mid_drag)
        self.preview_canvas.bind("<ButtonRelease-2>", self._on_canvas_mid_release)
        self.preview_canvas.bind("<MouseWheel>", self._on_canvas_wheel)
        self.preview_canvas.bind("<Button-4>", lambda e: self.zoom_in(anchor=(e.x, e.y)))
        self.preview_canvas.bind("<Button-5>", lambda e: self.zoom_out(anchor=(e.x, e.y)))

        self.set_tool("pen")
        self.set_active_color(1)

    def _compute_dynamic_canvas_size(self, avail_w: int, avail_h: int) -> Tuple[int, int]:
        """Compute the largest exact 16:10 (320x200 C64) canvas size that fits inside `(avail_w, avail_h)`."""
        pad_w = max(320, int(avail_w) - 8)
        pad_h = max(200, int(avail_h) - 8)
        unit = max(20, min(pad_w // 16, pad_h // 10))
        return (unit * 16, unit * 10)

    def _on_canvas_host_resize(self, event: tk.Event) -> None:
        if self.win is None or not self.win.winfo_exists():
            return
        w_avail = int(getattr(event, "width", 0))
        h_avail = int(getattr(event, "height", 0))
        if w_avail < 120 or h_avail < 100:
            return
        new_w, new_h = self._compute_dynamic_canvas_size(w_avail, h_avail)
        if new_w == self._canvas_w and new_h == self._canvas_h:
            return
        self._canvas_w = new_w
        self._canvas_h = new_h
        self.preview_canvas.configure(width=new_w, height=new_h)
        if self._resize_after_id is not None:
            try:
                self.win.after_cancel(self._resize_after_id)
            except tk.TclError:
                pass
        self._resize_after_id = self.win.after(20, self._finish_resize_redraw)

    def _finish_resize_redraw(self) -> None:
        self._resize_after_id = None
        self.redraw_preview()

    # -------------------------------------------------------------------------
    # Tool, Palette, Pixel-Aligned Zoom & Pan Controls
    # -------------------------------------------------------------------------

    def set_tool(self, tool: str) -> None:
        if tool not in ("pen", "erase", "line", "rect", "fill", "pick", "pan"):
            return
        self._active_tool = tool
        for tid, btn in self._tool_buttons.items():
            btn.configure(bootstyle="primary-pill" if tid == tool else "secondary-subtle-pill")
        self._sync_canvas_cursor()

    def set_active_color(self, color_idx: int) -> None:
        self._active_color = int(color_idx) & 0x0F
        pal = self._pal
        for i, btn in enumerate(self._swatch_buttons):
            if i == self._active_color:
                btn.configure(highlightbackground="#FFFFFF", relief="solid", bd=2)
            else:
                btn.configure(highlightbackground=pal["border"], relief="flat", bd=0)
        self.var_cursor_info.set(
            f"Color: {self._active_color} {C64_COLOR_NAMES[self._active_color]} ({C64_PALETTE_HEX[self._active_color]})"
        )
        if self._hover_pixel is not None:
            self._draw_pixel_hover_cursor(self._hover_pixel[0], self._hover_pixel[1])

    def _sync_canvas_cursor(self) -> None:
        if not hasattr(self, "preview_canvas"):
            return
        if self._space_held or self._active_tool == "pan":
            self.preview_canvas.configure(cursor="fleur")
        elif self._active_tool == "pick":
            self.preview_canvas.configure(cursor="tcross")
        else:
            self.preview_canvas.configure(cursor="crosshair")

    def _compute_view_crop(self) -> Tuple[int, int, int, int]:
        """Compute exact integer logical 320x200 crop box shared identically by image, grid, and hover cursor."""
        res = self._last_result
        step_x = 2 if (res is not None and res.mode == "koala") else 1
        vis_w = max(step_x * 4, int(round((320.0 / self._zoom) / step_x)) * step_x)
        vis_w = min(320, vis_w)
        vis_h = max(8, min(200, int(round(200.0 / self._zoom))))
        x0 = int(round(self._pan_x / step_x)) * step_x
        y0 = int(round(self._pan_y))
        x0 = max(0, min(320 - vis_w, x0))
        y0 = max(0, min(200 - vis_h, y0))
        return (x0, y0, x0 + vis_w, y0 + vis_h)

    def _clamp_pan(self) -> None:
        vis_w = 320.0 / self._zoom
        vis_h = 200.0 / self._zoom
        self._pan_x = max(0.0, min(max(0.0, 320.0 - vis_w), self._pan_x))
        self._pan_y = max(0.0, min(max(0.0, 200.0 - vis_h), self._pan_y))

    def set_zoom(self, new_zoom: float, *, anchor: Optional[Tuple[int, int]] = None) -> None:
        old_zoom = self._zoom
        clamped = max(1.0, min(8.0, float(new_zoom)))
        if abs(clamped - old_zoom) < 1e-4:
            return
        ax, ay = anchor if anchor is not None else (self._canvas_w // 2, self._canvas_h // 2)
        lx, ly = self._canvas_to_logical(ax, ay)

        self._zoom = clamped
        new_vis_w = 320.0 / self._zoom
        new_vis_h = 200.0 / self._zoom
        self._pan_x = lx - (ax / max(1, self._canvas_w)) * new_vis_w
        self._pan_y = ly - (ay / max(1, self._canvas_h)) * new_vis_h
        self._clamp_pan()
        z_txt = f"{int(self._zoom)}x" if abs(self._zoom - round(self._zoom)) < 0.05 else f"{self._zoom:.1f}x"
        self.var_zoom_lbl.set(z_txt)
        self.redraw_preview()

    def zoom_in(self, anchor: Optional[Tuple[int, int]] = None) -> None:
        for z in self.ZOOM_LEVELS:
            if z > self._zoom + 0.05:
                self.set_zoom(z, anchor=anchor)
                return

    def zoom_out(self, anchor: Optional[Tuple[int, int]] = None) -> None:
        for z in reversed(self.ZOOM_LEVELS):
            if z < self._zoom - 0.05:
                self.set_zoom(z, anchor=anchor)
                return

    def zoom_reset(self) -> None:
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._view_crop = (0, 0, 320, 200)
        self.var_zoom_lbl.set("1x")
        self.redraw_preview()

    def set_split_ratio(self, ratio: float) -> None:
        """Move the interactive Side-by-Side Source | C64 split handle (0.03..0.97)."""
        self._split_ratio = max(0.03, min(0.97, float(ratio)))
        self.redraw_preview()

    # -------------------------------------------------------------------------
    # Exact Shared-Crop Coordinate Mapping & Undo / Redo Stack
    # -------------------------------------------------------------------------

    def _canvas_to_logical(self, cx: int, cy: int) -> Tuple[float, float]:
        vx0, vy0, vx1, vy1 = self._view_crop
        lx = vx0 + (cx / max(1, self._canvas_w)) * (vx1 - vx0)
        ly = vy0 + (cy / max(1, self._canvas_h)) * (vy1 - vy0)
        return (lx, ly)

    def _logical_to_canvas(self, lx: float, ly: float) -> Tuple[float, float]:
        vx0, vy0, vx1, vy1 = self._view_crop
        cx = ((lx - vx0) / max(1, vx1 - vx0)) * self._canvas_w
        cy = ((ly - vy0) / max(1, vy1 - vy0)) * self._canvas_h
        return (cx, cy)

    def _canvas_to_native_pixel(self, cx: int, cy: int) -> Optional[Tuple[int, int]]:
        res = self._last_result
        if res is None:
            return None
        lx, ly = self._canvas_to_logical(cx, cy)
        py = int(ly)
        if not (0 <= py < res.height):
            return None
        if res.mode == "koala":
            px = int(lx // 2)
        else:
            px = int(lx)
        if not (0 <= px < res.width):
            return None
        return (px, py)

    def _pixel_footprint_logical_box(self, px: int, py: int) -> Tuple[float, float, float, float]:
        """Return exact logical 320x200 `(lx0, ly0, lx1, ly1)` of the pixel(s) that clicking at `(px, py)` affects."""
        res = self._last_result
        if res is None:
            return (0.0, 0.0, 2.0, 1.0)
        # Single-pixel tools (Pick / Fill) highlight the exact 1 target pixel; Pen/Erase/Line/Rect honor brush size
        bsize = self._brush_size if self._active_tool in ("pen", "erase", "line", "rect") else 1
        r0 = -(bsize // 2)
        r1 = r0 + bsize
        y0 = max(0, py + r0)
        y1 = min(res.height, py + r1)
        if res.mode == "koala":
            x0 = max(0, px + r0) * 2
            x1 = min(res.width, px + r1) * 2
            return (float(x0), float(y0), float(x1), float(y1))
        if res.mode == "mixed" and (py // 8) not in set(res.hires_rows):
            x0 = max(0, (px + r0) & ~1)
            x1 = min(res.width, ((px + r1 - 1) & ~1) + 2)
            return (float(x0), float(y0), float(x1), float(y1))
        x0 = max(0, px + r0)
        x1 = min(res.width, px + r1)
        return (float(x0), float(y0), float(x1), float(y1))

    def _draw_pixel_hover_cursor(self, px: int, py: int) -> None:
        """Draw crisp high-contrast highlight around the EXACT individual pixel(s) being targeted."""
        if not hasattr(self, "preview_canvas"):
            return
        self.preview_canvas.delete("pixel_hover")
        res = self._last_result
        if res is None or self._active_tool == "pan" or self._space_held:
            return
        lx0, ly0, lx1, ly1 = self._pixel_footprint_logical_box(px, py)
        cx0, cy0 = self._logical_to_canvas(lx0, ly0)
        cx1, cy1 = self._logical_to_canvas(lx1, ly1)
        if cx1 <= 0 or cx0 >= self._canvas_w or cy1 <= 0 or cy0 >= self._canvas_h:
            return

        # Dual-ring cursor: crisp outer white + inner active color (or black contrast) so always readable!
        preview_col = C64_PALETTE_HEX[res.bg_color if self._active_tool == "erase" else self._active_color]
        self.preview_canvas.create_rectangle(
            cx0, cy0, cx1, cy1, outline="#FFFFFF", width=2, tags="pixel_hover"
        )
        if (cx1 - cx0) >= 6 and (cy1 - cy0) >= 6:
            self.preview_canvas.create_rectangle(
                cx0 + 2, cy0 + 2, cx1 - 2, cy1 - 2, outline=preview_col, width=1.5, tags="pixel_hover"
            )

    def _push_undo_snapshot(self) -> None:
        res = self._last_result
        if res is None:
            return
        snap = ([list(r) for r in res.pixel_indices], res.bg_color)
        self._undo_stack.append(snap)
        if len(self._undo_stack) > self.MAX_UNDO:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def action_undo(self) -> None:
        res = self._last_result
        if res is None or not self._undo_stack:
            return
        self._redo_stack.append(([list(r) for r in res.pixel_indices], res.bg_color))
        prev_rows, prev_bg = self._undo_stack.pop()
        if len(prev_rows) == res.height and prev_rows and len(prev_rows[0]) == res.width:
            res.pixel_indices = prev_rows
            res.bg_color = prev_bg
            repack_load_screen_result(res)
            self._update_metrics_label()
            self.redraw_preview()
            self.var_status.set("↶ Undid last pixel edit.")

    def action_redo(self) -> None:
        res = self._last_result
        if res is None or not self._redo_stack:
            return
        self._undo_stack.append(([list(r) for r in res.pixel_indices], res.bg_color))
        nxt_rows, nxt_bg = self._redo_stack.pop()
        if len(nxt_rows) == res.height and nxt_rows and len(nxt_rows[0]) == res.width:
            res.pixel_indices = nxt_rows
            res.bg_color = nxt_bg
            repack_load_screen_result(res)
            self._update_metrics_label()
            self.redraw_preview()
            self.var_status.set("↷ Redid pixel edit.")

    # -------------------------------------------------------------------------
    # Pixel Painting & Hardware-Legal Cell Repacking
    # -------------------------------------------------------------------------

    def _paint_brush_point(self, px: int, py: int, color_idx: int) -> Set[int]:
        res = self._last_result
        if res is None:
            return set()
        rows = res.pixel_indices
        w, h = res.width, res.height
        col = color_idx & 0x0F
        cell_w = 4 if res.mode == "koala" else 8
        hires_set = set(res.hires_rows) if res.mode == "mixed" else set()
        touched: Set[int] = set()
        r0 = -(self._brush_size // 2)
        r1 = r0 + self._brush_size
        for dy in range(r0, r1):
            yy = py + dy
            if not (0 <= yy < h):
                continue
            cy = yy // 8
            is_mixed_mc = res.mode == "mixed" and cy not in hires_set
            for dx in range(r0, r1):
                xx = px + dx
                if not (0 <= xx < w):
                    continue
                if is_mixed_mc:
                    xx2 = xx & ~1
                    rows[yy][xx2] = col
                    if xx2 + 1 < w:
                        rows[yy][xx2 + 1] = col
                    touched.add(cy * 40 + (xx2 // 8))
                else:
                    rows[yy][xx] = col
                    touched.add(cy * 40 + (xx // cell_w))
        return touched

    def _apply_stroke_points(self, pts: List[Tuple[int, int]], color_idx: int) -> None:
        res = self._last_result
        if res is None or not pts:
            return
        touched: Set[int] = set()
        for px, py in pts:
            touched |= self._paint_brush_point(px, py, color_idx)
        if touched:
            self._has_pixel_edits = True
            repack_load_screen_result(res, dirty_cells=touched, priority_color=color_idx)
            self._update_metrics_label()
            self.redraw_preview()

    def _near_split_handle(self, cx: int) -> bool:
        if self.var_view.get() != "split":
            return False
        sx = int(round(self._split_ratio * self._canvas_w))
        return abs(cx - sx) <= 14

    def _on_canvas_press(self, event: tk.Event) -> None:
        if self._near_split_handle(event.x):
            self._dragging_split = True
            self.set_split_ratio(event.x / max(1, self._canvas_w))
            return

        if self._space_held or self._active_tool == "pan":
            self._panning = True
            self._pan_start_canvas = (event.x, event.y)
            self._pan_start_offset = (self._pan_x, self._pan_y)
            return

        pt = self._canvas_to_native_pixel(event.x, event.y)
        res = self._last_result
        if pt is None or res is None:
            return
        px, py = pt

        if self._active_tool == "pick":
            self.set_active_color(res.pixel_indices[py][px])
            self.set_tool("pen")
            return

        if self._active_tool == "fill":
            self._push_undo_snapshot()
            cell_w = 4 if res.mode == "koala" else 8
            touched = flood_fill_indices(res.pixel_indices, px, py, self._active_color, cell_w=cell_w)
            if touched:
                self._has_pixel_edits = True
                repack_load_screen_result(res, dirty_cells=touched, priority_color=self._active_color)
                self._update_metrics_label()
                self.redraw_preview()
            return

        if self._active_tool in ("pen", "erase"):
            self._push_undo_snapshot()
            self._stroke_active = True
            self._stroke_start_px = pt
            self._stroke_last_px = pt
            draw_col = res.bg_color if self._active_tool == "erase" else self._active_color
            self._apply_stroke_points([pt], draw_col)
            return

        if self._active_tool in ("line", "rect"):
            self._stroke_active = True
            self._stroke_start_px = pt
            self._stroke_last_px = pt

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._dragging_split:
            self.set_split_ratio(event.x / max(1, self._canvas_w))
            return

        if self._panning:
            vx0, vy0, vx1, vy1 = self._view_crop
            dx = (event.x - self._pan_start_canvas[0]) / max(1, self._canvas_w) * (vx1 - vx0)
            dy = (event.y - self._pan_start_canvas[1]) / max(1, self._canvas_h) * (vy1 - vy0)
            self._pan_x = self._pan_start_offset[0] - dx
            self._pan_y = self._pan_start_offset[1] - dy
            self._clamp_pan()
            self.redraw_preview()
            return

        if not self._stroke_active or self._last_result is None:
            return
        pt = self._canvas_to_native_pixel(event.x, event.y)
        if pt is None:
            return
        self._hover_pixel = pt

        if self._active_tool in ("pen", "erase"):
            prev = self._stroke_last_px or pt
            pts = bresenham_line(prev[0], prev[1], pt[0], pt[1])
            self._stroke_last_px = pt
            draw_col = self._last_result.bg_color if self._active_tool == "erase" else self._active_color
            self._apply_stroke_points(pts, draw_col)
        elif self._active_tool in ("line", "rect") and self._stroke_start_px is not None:
            self._stroke_last_px = pt
            self._draw_shape_rubberband(self._stroke_start_px, pt)

    def _on_canvas_release(self, event: tk.Event) -> None:
        if self._dragging_split:
            self._dragging_split = False
            return
        if self._panning:
            self._panning = False
            return
        if not self._stroke_active or self._last_result is None:
            return
        self._stroke_active = False
        self.preview_canvas.delete("rubberband")

        if self._active_tool in ("line", "rect") and self._stroke_start_px is not None:
            end_pt = self._canvas_to_native_pixel(event.x, event.y) or self._stroke_last_px or self._stroke_start_px
            x0, y0 = self._stroke_start_px
            x1, y1 = end_pt
            self._push_undo_snapshot()
            if self._active_tool == "line":
                pts = bresenham_line(x0, y0, x1, y1)
            else:
                lx0, lx1 = min(x0, x1), max(x0, x1)
                ly0, ly1 = min(y0, y1), max(y0, y1)
                pts = []
                for x in range(lx0, lx1 + 1):
                    pts.append((x, ly0))
                    pts.append((x, ly1))
                for y in range(ly0 + 1, ly1):
                    pts.append((lx0, y))
                    pts.append((lx1, y))
            self._apply_stroke_points(pts, self._active_color)

        self._stroke_start_px = None
        self._stroke_last_px = None

    def _draw_shape_rubberband(self, p0: Tuple[int, int], p1: Tuple[int, int]) -> None:
        res = self._last_result
        if res is None:
            return
        self.preview_canvas.delete("rubberband")
        xm = 2.0 if res.mode == "koala" else 1.0
        cx0, cy0 = self._logical_to_canvas((p0[0] + 0.5) * xm, p0[1] + 0.5)
        cx1, cy1 = self._logical_to_canvas((p1[0] + 0.5) * xm, p1[1] + 0.5)
        col = C64_PALETTE_HEX[self._active_color]
        if self._active_tool == "line":
            self.preview_canvas.create_line(cx0, cy0, cx1, cy1, fill=col, width=2, dash=(4, 2), tags="rubberband")
        else:
            self.preview_canvas.create_rectangle(cx0, cy0, cx1, cy1, outline=col, width=2, dash=(4, 2), tags="rubberband")

    def _on_canvas_right_click(self, event: tk.Event) -> None:
        pt = self._canvas_to_native_pixel(event.x, event.y)
        res = self._last_result
        if pt is not None and res is not None:
            self.set_active_color(res.pixel_indices[pt[1]][pt[0]])

    def _on_canvas_mid_press(self, event: tk.Event) -> None:
        self._panning = True
        self._pan_start_canvas = (event.x, event.y)
        self._pan_start_offset = (self._pan_x, self._pan_y)
        self.preview_canvas.configure(cursor="fleur")

    def _on_canvas_mid_drag(self, event: tk.Event) -> None:
        if not self._panning:
            return
        vx0, vy0, vx1, vy1 = self._view_crop
        dx = (event.x - self._pan_start_canvas[0]) / max(1, self._canvas_w) * (vx1 - vx0)
        dy = (event.y - self._pan_start_canvas[1]) / max(1, self._canvas_h) * (vy1 - vy0)
        self._pan_x = self._pan_start_offset[0] - dx
        self._pan_y = self._pan_start_offset[1] - dy
        self._clamp_pan()
        self.redraw_preview()

    def _on_canvas_mid_release(self, _event: tk.Event) -> None:
        self._panning = False
        self._sync_canvas_cursor()

    def _on_canvas_wheel(self, event: tk.Event) -> None:
        delta = getattr(event, "delta", 0)
        if delta > 0:
            self.zoom_in(anchor=(event.x, event.y))
        elif delta < 0:
            self.zoom_out(anchor=(event.x, event.y))

    def _on_canvas_hover(self, event: tk.Event) -> None:
        if self._near_split_handle(event.x):
            self.preview_canvas.configure(cursor="sb_h_double_arrow")
            self.preview_canvas.delete("pixel_hover")
            return
        self._sync_canvas_cursor()

        pt = self._canvas_to_native_pixel(event.x, event.y)
        res = self._last_result
        if pt is None or res is None:
            self._hover_pixel = None
            self.preview_canvas.delete("pixel_hover")
            return
        px, py = pt
        cell_w = 4 if res.mode == "koala" else 8
        cell_x, cell_y = px // cell_w, py // 8
        c_idx = res.pixel_indices[py][px]
        self.var_cursor_info.set(
            f"Active: {self._active_color} {C64_COLOR_NAMES[self._active_color]}  |  "
            f"Px ({px}, {py})  Cell ({cell_x}, {cell_y}) = {c_idx} {C64_COLOR_NAMES[c_idx]}"
        )
        if self._hover_pixel != (px, py):
            self._hover_pixel = (px, py)
            self._draw_pixel_hover_cursor(px, py)

    def _on_canvas_leave(self, _event: tk.Event) -> None:
        self._hover_pixel = None
        if hasattr(self, "preview_canvas"):
            self.preview_canvas.delete("pixel_hover")

    # -------------------------------------------------------------------------
    # Config, Recompute & Pixel-Aligned Viewport Rendering
    # -------------------------------------------------------------------------

    def _parse_color_choice(self, raw: str, *, allow_auto: bool = False) -> Optional[int]:
        s = (raw or "").strip()
        if allow_auto and (not s or s.lower() == "auto"):
            return None
        try:
            return int(s.split(":", 1)[0].strip()) & 0x0F
        except ValueError:
            return None if allow_auto else 0

    def _show_clash_help(self) -> None:
        messagebox.showinfo(
            "What Are C64 Color Clashes?",
            "The Commodore 64 VIC-II divides the screen into 40x25 character cells (8x8 pixels each):\n\n"
            "• Koala Multicolor (160x200): Each 4x8 cell can hold 1 global Background color + at most 3 local colors.\n"
            "• Hi-Res Bitmap (320x200): Each 8x8 cell can hold at most 2 colors (Ink + Paper).\n"
            "• Mixed Raster Split: Uses a real VIC-II $D016 raster IRQ so top/bottom title, logo & text run in crisp "
            "320x200 Hi-Res while the middle artwork runs in full-color 160x200 Koala!\n\n"
            "A 'color clash' happens when the source image tries to put more colors into one 8x8 cell than the VIC-II allows.\n\n"
            "When 'Auto-Cleanup Clashes' is ON, C64U Studio:\n"
            "1. Cleans anti-aliased edge fringes before quantization.\n"
            "2. Solves the mathematically optimal CIELAB color subset per cell.\n"
            "3. Constrains dithering strictly inside each cell's legal palette.\n"
            "4. Removes isolated clash speckles and stamps pixel-exact, cell-aligned title, logo & subtitle overlays.",
            parent=self.win,
        )

    def current_config(self) -> LoadScreenConfig:
        return LoadScreenConfig(
            mode=self.var_mode.get() or "koala",
            dither=self.var_dither.get() or "bayer",
            dither_strength=float(self.var_dither_str.get()),
            auto_cleanup_clashes=bool(self.var_auto_clean.get()),
            bg_color=self._parse_color_choice(self.var_bg.get(), allow_auto=True),
            border_color=self._parse_color_choice(self.var_border.get(), allow_auto=False) or 0,
            contrast=float(self.var_contrast.get()),
            saturation=float(self.var_saturation.get()),
            title_text=self.var_title.get(),
            credit_text=self.var_credit.get(),
            subtitle_text=self.var_subtitle.get(),
            chrome_style=self.var_chrome.get(),
            title_position=self.var_title_pos.get(),
            commodore_logo="Off",
            commodore_label="",
            arcade_frame=bool(self.var_frame.get()),
            show_made_on_badge=bool(self.var_made_on.get()),
            show_header_c64_logo=bool(self.var_header_c64_logo.get()),
            show_made_for_u_badge=bool(self.var_made_for_u.get()),
            show_bottom_prompt=bool(self.var_bottom_prompt.get()),
            title_shadow=bool(self.var_title_shadow.get()),
            title_3d=bool(self.var_title_3d.get()),
        )

    def _schedule_recompute(self, delay_ms: int = 80) -> None:
        if self.win is None or not self.win.winfo_exists():
            return
        if self._recompute_after_id is not None:
            try:
                self.win.after_cancel(self._recompute_after_id)
            except tk.TclError:
                pass
        self._recompute_after_id = self.win.after(delay_ms, self.recompute_now)

    def _update_metrics_label(self) -> None:
        res = self._last_result
        if res is None:
            return
        mode_lbl = (
            "Mixed Split (320px+Koala)"
            if res.mode == "mixed"
            else ("Koala 160x200" if res.mode == "koala" else "Hi-Res 320x200")
        )
        bg_name = C64_COLOR_NAMES[res.bg_color]
        clash_txt = (
            f"Clashes: {len(res.clash_cells)}/1000 ({res.cleaned_clash_count} cleaned)"
            if res.cleaned_clash_count > 0
            else f"Clashes: {len(res.clash_cells)}/1000"
        )
        edit_tag = " [EDITED]" if self._has_pixel_edits else ""
        txt = f"{mode_lbl}{edit_tag}  |  BG: {res.bg_color} ({bg_name})  |  {clash_txt}  |  {len(res.binary_data):,} B"
        self.var_metrics.set(txt)
        if self._metrics_badge is not None and self._metrics_badge.winfo_exists():
            self._metrics_badge.set_text(txt, bootstyle="warning-subtle" if self._has_pixel_edits else "success-subtle")

    def recompute_now(self) -> Optional[LoadScreenResult]:
        self._recompute_after_id = None
        if self.win is None or not self.win.winfo_exists():
            return None
        cfg = self.current_config()
        res = convert_to_c64_load_screen(self._source_image, cfg)
        self._last_result = res
        self._has_pixel_edits = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_metrics_label()
        self.redraw_preview()
        return res

    def redraw_preview(self) -> None:
        """Render the viewport using exact integer crop alignment so pixels, grid, and hover cursor match 1:1."""
        if self.win is None or not self.win.winfo_exists() or self._last_result is None:
            return
        res = self._last_result
        self._clamp_pan()
        # Snap to exact integer logical crop box used identically by image, grid, and cursor!
        crop_box = self._compute_view_crop()
        self._view_crop = crop_box
        vx0, vy0, vx1, vy1 = crop_box

        cw, ch = self._canvas_w, self._canvas_h
        view = self.var_view.get()
        c64_img = res.preview_image or Image.new("RGB", (320, 200), (0, 0, 0))
        if view == "clash":
            base_320 = render_clash_heatmap(res)
            disp = base_320.crop(crop_box).resize((cw, ch), Image.Resampling.NEAREST)
        elif view == "split" and res.composited_image is not None:
            left_full = res.composited_image.crop(crop_box).resize((cw, ch), Image.Resampling.NEAREST)
            right_full = c64_img.crop(crop_box).resize((cw, ch), Image.Resampling.NEAREST)
            split_x = max(2, min(cw - 2, int(round(self._split_ratio * cw))))
            disp = Image.new("RGB", (cw, ch))
            disp.paste(left_full.crop((0, 0, split_x, ch)), (0, 0))
            disp.paste(right_full.crop((split_x, 0, cw, ch)), (split_x, 0))
        else:
            disp = c64_img.crop(crop_box).resize((cw, ch), Image.Resampling.NEAREST)

        if self.var_scanlines.get() and self._zoom <= 2.0:
            disp = apply_crt_scanlines(disp)

        self._preview_photo = ImageTk.PhotoImage(disp, master=self.win)
        self.preview_canvas.delete("all")
        self.preview_canvas.create_image(0, 0, image=self._preview_photo, anchor="nw")

        # Pixel-Exact Grid Overlay (drawn directly from the exact same `vx0..vx1, vy0..vy1` bounds!)
        show_cells = bool(self.var_cell_grid.get())
        px_per_logical = cw / max(1, vx1 - vx0)
        show_pixels = self._zoom >= 4.0 or (self._zoom >= 2.0 and px_per_logical >= 7.0)
        if show_cells or show_pixels:
            if show_pixels:
                px_step_x = 2 if res.mode == "koala" else 1
                start_x = (vx0 // px_step_x) * px_step_x
                for lx in range(start_x, vx1 + 1, px_step_x):
                    if show_cells and lx % 8 == 0:
                        continue
                    cx, _ = self._logical_to_canvas(lx, vy0)
                    self.preview_canvas.create_line(cx, 0, cx, ch, fill="#334155", width=1)
                for ly in range(vy0, vy1 + 1):
                    if show_cells and ly % 8 == 0:
                        continue
                    _, cy = self._logical_to_canvas(vx0, ly)
                    self.preview_canvas.create_line(0, cy, cw, cy, fill="#334155", width=1)

            if show_cells or show_pixels:
                x_cell0 = vx0 // 8
                x_cell1 = (vx1 + 7) // 8
                y_cell0 = vy0 // 8
                y_cell1 = (vy1 + 7) // 8
                for gx in range(x_cell0, x_cell1 + 1):
                    cx, _ = self._logical_to_canvas(gx * 8, vy0)
                    self.preview_canvas.create_line(cx, 0, cx, ch, fill="#38BDF8", width=1)
                for gy in range(y_cell0, y_cell1 + 1):
                    _, cy = self._logical_to_canvas(vx0, gy * 8)
                    self.preview_canvas.create_line(0, cy, cw, cy, fill="#38BDF8", width=1)

        # Re-draw exact individual pixel hover target on top of grid
        if self._hover_pixel is not None:
            self._draw_pixel_hover_cursor(self._hover_pixel[0], self._hover_pixel[1])

        # Draggable Side-by-Side Split Line & Handle
        if view == "split":
            sx = max(2, min(cw - 2, int(round(self._split_ratio * cw))))
            self.preview_canvas.create_line(sx, 0, sx, ch, fill="#FFFFFF", width=2)
            mid_y = ch // 2
            self.preview_canvas.create_rectangle(
                sx - 12, mid_y - 16, sx + 12, mid_y + 16, fill="#0F172A", outline="#FFFFFF", width=2
            )
            self.preview_canvas.create_text(sx, mid_y, text="◀▶", fill="#FFFFFF", font=("Segoe UI", 8, "bold"))
            if sx > 64:
                self.preview_canvas.create_rectangle(sx - 62, 6, sx - 6, 22, fill="#0F172A", outline="#64748B")
                self.preview_canvas.create_text(sx - 34, 14, text="SOURCE", fill="#E2E8F0", font=("Segoe UI", 7, "bold"))
            if sx < cw - 50:
                self.preview_canvas.create_rectangle(sx + 6, 6, sx + 48, 22, fill="#0F172A", outline="#38BDF8")
                self.preview_canvas.create_text(sx + 27, 14, text="C64", fill="#38BDF8", font=("Segoe UI", 7, "bold"))

    # -------------------------------------------------------------------------
    # Artwork Sources: AGY Illustrator, Import Game Koala, Image, Paste, Backdrop
    # -------------------------------------------------------------------------

    def load_imported_c64_screen(self, path: Path) -> LoadScreenResult:
        """Load an existing `.kla`/`.koa`/`.art`/`.py`/`.asm` C64 game screen directly for lossless editing."""
        res = import_c64_load_screen(path)
        self._imported_screen_path = Path(path)
        self._last_result = res
        self._has_pixel_edits = False
        self._undo_stack.clear()
        self._redo_stack.clear()
        if res.preview_image is not None:
            self._source_image = res.preview_image.copy()
        self._suppress_recompute = True
        try:
            self.var_mode.set(res.mode)
            self.var_bg.set(f"{res.bg_color}: {C64_COLOR_NAMES[res.bg_color]}")
            self.var_border.set(f"{res.border_color}: {C64_COLOR_NAMES[res.border_color]}")
        finally:
            self._suppress_recompute = False
        self.zoom_reset()
        self._update_metrics_label()
        self.redraw_preview()
        self.var_status.set(
            f"✓ Imported C64 game screen: {Path(path).name} ({res.mode.upper()} {res.width}x{res.height}) — Zoom & edit pixels directly!"
        )
        return res

    def action_detect_game_koala(self, *, auto: bool = False) -> Optional[Path]:
        """Auto-detect and load the currently open game's Koala / Hi-Res load screen."""
        loaded = getattr(self.parent, "loaded_file", None)
        found = discover_game_load_screens(loaded_file=loaded)
        if not found:
            if not auto:
                self.var_status.set(
                    "No Koala (.kla/.koa/.art) load screen detected in the currently loaded game."
                )
            return None
        target = found[0]
        try:
            self.load_imported_c64_screen(target)
            if auto:
                self.var_status.set(
                    f"✓ Auto-detected & loaded game Koala screen: {target.name} — Zoom & edit pixels directly!"
                )
            return target
        except Exception as exc:
            if not auto:
                self.var_status.set(f"✗ Could not load detected Koala screen {target.name}: {exc}")
            return None

    def action_import_c64_screen(self) -> None:
        loaded = getattr(self.parent, "loaded_file", None)
        init_dir = str(loaded.parent) if (loaded is not None and loaded.parent.is_dir()) else None
        chosen = filedialog.askopenfilename(
            parent=self.win,
            title="Import Previously Written C64 Koala / Hi-Res Game Screen",
            initialdir=init_dir,
            filetypes=[
                ("C64 Load Screens (*.kla *.koa *.art *.py *.asm)", "*.kla *.koa *.koala *.art *.hires *.py *.asm"),
                ("Koala Painter (*.kla *.koa)", "*.kla *.koa *.koala"),
                ("Hi-Res Art Studio (*.art)", "*.art *.hires"),
                ("Koala Scene / Viewer (*.py *.asm)", "*.py *.asm"),
                ("All Files", "*.*"),
            ],
        )
        if not chosen:
            return
        try:
            self.load_imported_c64_screen(Path(chosen))
        except Exception as exc:
            self.var_status.set(f"✗ Could not import C64 screen: {exc}")

    def action_generate_ai_artwork(self) -> None:
        if self._ai_busy or self.win is None:
            return
        brief = self.txt_prompt.get("1.0", "end-1c").strip()
        if not brief:
            self.var_status.set("Please describe the loading screen artwork in the prompt box first.")
            return
        agy = getattr(self.parent, "agy", None)
        if agy is None:
            self.var_status.set("AGY CLI connector is not initialized.")
            return

        self._ai_busy = True
        self.btn_generate_ai.configure(state=tk.DISABLED, text="Retro Arcade Illustrator Painting...")
        self.var_status.set("Invoking AGY Retro Arcade Illustrator (image-generator / Nano Banana)...")
        self._set_busy_progress(True, bootstyle="primary")

        style_name = self.var_style.get()
        leave_room = bool(self.var_title.get().strip() and self.var_chrome.get() != "Off")
        title_pos = self.var_title_pos.get()
        model_id = self.parent.agy_model_var.get().strip() if hasattr(self.parent, "agy_model_var") else ""
        effort = self.parent.agy_effort_var.get().strip() if hasattr(self.parent, "agy_effort_var") else "medium"
        loaded = getattr(self.parent, "loaded_file", None)
        out_dir = (loaded.parent / "loading") if (loaded is not None and loaded.parent.is_dir()) else None

        def _on_status(msg: str) -> None:
            if self.win is not None and self.win.winfo_exists():
                self.win.after(0, lambda m=msg: self.var_status.set(f"Retro Arcade Illustrator: {m}"))

        def _worker() -> None:
            img, saved_path, msg = generate_ai_load_screen_artwork(
                agy,
                brief,
                style_name=style_name,
                output_dir=out_dir,
                leave_title_room=leave_room,
                title_position=title_pos,
                model=model_id,
                effort=effort,
                on_status=_on_status,
            )

            def _finish() -> None:
                self._ai_busy = False
                if self.win is None or not self.win.winfo_exists():
                    return
                self._set_busy_progress(False)
                self.btn_generate_ai.configure(state=tk.NORMAL, text="Generate with AGY Illustrator")
                if img is not None:
                    self._source_image = img
                    self._source_path = saved_path
                    self._imported_screen_path = None
                    self.recompute_now()
                    self.var_status.set(f"✓ {msg}")
                    if hasattr(self.parent, "show_completion_popup"):
                        self.parent.show_completion_popup(
                            "Load Screen Artwork Ready",
                            "Retro Arcade Illustrator finished painting and composited your C64 loading screen.",
                            detail=str(saved_path or ""),
                        )
                else:
                    self.var_status.set(f"✗ {msg}")

            if self.win is not None and self.win.winfo_exists():
                self.win.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    def action_create_new_screen(self) -> Optional[LoadScreenResult]:
        """Reset Load Screen Studio to a 100% blank C64 canvas ready for pixel drawing or fresh overlays."""
        self._source_image = Image.new("RGB", (640, 400), (0, 0, 0))
        self._source_path = None
        self._imported_screen_path = None
        self._suppress_recompute = True
        try:
            self.var_title.set("")
            self.var_credit.set("")
            self.var_made_on.set(False)
            self.var_header_c64_logo.set(False)
            self.var_made_for_u.set(False)
            self.var_bottom_prompt.set(False)
            self.var_frame.set(False)
            self.var_bg.set("0: Black")
            self.var_border.set("0: Black")
        finally:
            self._suppress_recompute = False
        self.zoom_reset()
        self.set_tool("pen")
        res = self.recompute_now()
        self.var_status.set(
            "✓ Created a new blank C64 screen — paint pixel-by-pixel or toggle header badges, title & prompt checkboxes!"
        )
        return res

    def action_import_image(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self.win,
            title="Import Load Screen Artwork",
            filetypes=[("Image Files", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("All Files", "*.*")],
        )
        if not chosen:
            return
        try:
            with Image.open(chosen) as im:
                self._source_image = im.convert("RGB").copy()
            self._source_path = Path(chosen)
            self._imported_screen_path = None
            self.recompute_now()
            self.var_status.set(f"✓ Imported artwork: {Path(chosen).name}")
        except Exception as exc:
            self.var_status.set(f"✗ Could not open image: {exc}")

    def _paste_clipboard_image(self) -> None:
        try:
            clip = ImageGrab.grabclipboard()
        except Exception as exc:
            self.var_status.set(f"Clipboard image paste unavailable ({exc}). Use Image button instead.")
            return
        if isinstance(clip, Image.Image):
            self._source_image = clip.convert("RGB").copy()
            self._source_path = None
            self._imported_screen_path = None
            self.recompute_now()
            self.var_status.set("✓ Pasted artwork from clipboard!")
        elif isinstance(clip, list) and clip and Path(clip[0]).is_file():
            try:
                with Image.open(clip[0]) as im:
                    self._source_image = im.convert("RGB").copy()
                self._source_path = Path(clip[0])
                self._imported_screen_path = None
                self.recompute_now()
                self.var_status.set(f"✓ Pasted image file: {Path(clip[0]).name}")
            except Exception as exc:
                self.var_status.set(f"✗ Could not read pasted image file: {exc}")
        else:
            self.var_status.set("No image found on clipboard — copy an image or use Import Image.")

    def action_cycle_backdrop(self) -> None:
        presets = ("Synthwave Horizon", "Deep Space Starfield")
        self._backdrop_cycle = (self._backdrop_cycle + 1) % len(presets)
        name = presets[self._backdrop_cycle]
        self._source_image = generate_procedural_retro_backdrop(name)
        self._source_path = None
        self._imported_screen_path = None
        self.recompute_now()
        self.var_status.set(f"✓ Generated built-in retro backdrop: {name}")

    # -------------------------------------------------------------------------
    # Exports & Direct C64U Hardware Execution
    # -------------------------------------------------------------------------

    def action_export_binary(self) -> None:
        res = self._last_result or self.recompute_now()
        if res is None:
            return
        ext = res.file_extension
        label = "Koala Painter Multicolor" if ext == ".kla" else "C64 Hi-Res Art Studio"
        default_name = re.sub(r"[^a-zA-Z0-9_]+", "_", self.var_title.get().strip().lower()).strip("_") or "loading_screen"
        chosen = filedialog.asksaveasfilename(
            parent=self.win,
            title=f"Export {label} ({ext})",
            initialfile=f"{default_name}{ext}",
            defaultextension=ext,
            filetypes=[(f"{label} (*{ext})", f"*{ext}"), ("All Files", "*.*")],
        )
        if not chosen:
            return
        out = Path(chosen)
        out.write_bytes(res.binary_data)
        self.var_status.set(f"✓ Exported {out.name} ({len(res.binary_data):,} bytes)")
        if hasattr(self.parent, "show_completion_popup"):
            self.parent.show_completion_popup(
                "Load Screen Exported",
                f"Saved {out.name} ({len(res.binary_data):,} bytes) successfully.",
                detail=str(out),
            )

    def action_export_to_project(self) -> None:
        res = self._last_result or self.recompute_now()
        if res is None:
            return
        loaded = getattr(self.parent, "loaded_file", None)
        manifest = find_manifest(loaded) if loaded is not None else None
        if manifest is not None:
            target_dir = manifest.parent / "loading"
        elif loaded is not None and loaded.parent.is_dir():
            target_dir = loaded.parent / "loading"
        else:
            chosen_dir = filedialog.askdirectory(parent=self.win, title="Select Folder for Loading Screen Assets")
            if not chosen_dir:
                return
            target_dir = Path(chosen_dir)

        scene_path, bin_path, art_path = export_koala_scene_project(
            res,
            target_dir,
            stem="loading_scene",
            source_image=self._source_image,
            config=self.current_config(),
        )
        registered_msg = ""
        if manifest is not None and res.mode == "koala":
            try:
                if add_step(manifest, "koala", scene_path):
                    registered_msg = f" & registered in {manifest.name}"
            except Exception:
                pass
        self.var_status.set(f"✓ Exported {scene_path.name}, {bin_path.name}, {art_path.name}{registered_msg}")
        if hasattr(self.parent, "show_completion_popup"):
            self.parent.show_completion_popup(
                "Load Screen Added to Project",
                f"Exported {scene_path.name} and {bin_path.name}{registered_msg}.",
                detail=str(target_dir),
            )

    def action_send_asm_to_editor(self) -> None:
        res = self._last_result or self.recompute_now()
        if res is None:
            return
        title = self.var_title.get().strip() or "C64U Load Screen"
        asm_code = generate_load_screen_asm(res, title=title)
        slug = re.sub(r"[^a-zA-Z0-9_]+", "_", title.lower()).strip("_") or "load_screen"
        if hasattr(self.parent, "_open_or_reuse_untitled_tab"):
            self.parent._open_or_reuse_untitled_tab(f"{slug}_loader.asm")
            self.parent.file_mode = "asm"
            self.parent.file_kind = "code"
            self.parent.asm_focus_mode = True
            self.parent._set_asm_text(asm_code)
            self.parent.last_asm = asm_code
            self.parent._sync_active_tab_from_widgets()
            self.parent.switch_tab("tab-asm")
            self.parent._update_mode_badge()
            self.parent.notify(f"LOAD SCREEN ASM LOADED ({len(asm_code.splitlines())} LINES)")
            self.var_status.set(f"✓ Sent KickAssembler viewer ({slug}_loader.asm) to Studio Editor.")
            if hasattr(self.parent, "show_completion_popup"):
                self.parent.show_completion_popup(
                    "Load Screen ASM Ready",
                    f"Loaded standalone KickAssembler viewer ({slug}_loader.asm) into the Studio Editor.",
                )

    def action_save_preview_png(self) -> None:
        res = self._last_result or self.recompute_now()
        if res is None or res.preview_image is None:
            return
        chosen = filedialog.asksaveasfilename(
            parent=self.win,
            title="Save C64 Load Screen Preview PNG",
            initialfile="load_screen_preview.png",
            defaultextension=".png",
            filetypes=[("PNG Image", "*.png")],
        )
        if not chosen:
            return
        out = Path(chosen)
        scaled = res.preview_image.resize((640, 400), Image.Resampling.NEAREST)
        if self.var_scanlines.get():
            scaled = apply_crt_scanlines(scaled)
        scaled.save(out)
        self.var_status.set(f"✓ Saved preview PNG: {out.name}")
        if hasattr(self.parent, "show_completion_popup"):
            self.parent.show_completion_popup("Preview Saved", f"Saved {out.name} (640x400).", detail=str(out))

    def _set_busy_progress(self, active: bool, *, bootstyle: str = "primary") -> None:
        bar = getattr(self, "_progress_bar", None)
        if bar is None or not bar.winfo_exists():
            return
        if active:
            bar.configure(bootstyle=bootstyle)
            if not bar.winfo_ismapped():
                bar.pack(side="right", padx=(10, 0))
            bar.start(24)
        else:
            bar.stop()
            if bar.winfo_ismapped():
                bar.pack_forget()

    def action_run_on_c64u(self) -> None:
        res = self._last_result or self.recompute_now()
        if res is None:
            return
        client = getattr(self.parent, "client", None)
        if client is None:
            self.var_status.set("✗ C64U hardware client is not configured.")
            return
        compiler = getattr(self.parent, "compiler", None) or CrossCompiler()
        asm_code = generate_load_screen_asm(res, title=self.var_title.get().strip() or "C64U Load Screen")
        self.var_status.set("Compiling KickAssembler viewer & DMA-pushing to C64U...")
        self.btn_run_c64u.configure(state=tk.DISABLED)
        self._set_busy_progress(True, bootstyle="success")

        def _worker() -> None:
            ok = False
            msg = ""
            try:
                with tempfile.TemporaryDirectory(prefix="c64u_ls_dma_") as td:
                    asm_p = Path(td) / "load_screen.asm"
                    prg_p = Path(td) / "load_screen.prg"
                    asm_p.write_text(asm_code, encoding="utf-8")
                    comp = compiler.compile(asm_p, output_prg=prg_p, assembler="kickass")
                    if not comp.success or not prg_p.is_file():
                        raise RuntimeError(comp.error_message or comp.stderr or "KickAssembler compile failed.")
                    dma_res = client.run_prg(prg_p)
                    ok = True
                    msg = f"Load screen running on C64U ({prg_p.stat().st_size:,} bytes) — {dma_res}"
            except Exception as exc:
                msg = str(exc)

            def _finish() -> None:
                if self.win is None or not self.win.winfo_exists():
                    return
                self._set_busy_progress(False)
                self.btn_run_c64u.configure(state=tk.NORMAL)
                self.var_status.set(f"✓ {msg}" if ok else f"✗ DMA Run Failed: {msg}")
                if ok and hasattr(self.parent, "show_completion_popup"):
                    self.parent.show_completion_popup("Load Screen Running on C64U", msg)

            if self.win is not None and self.win.winfo_exists():
                self.win.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()
