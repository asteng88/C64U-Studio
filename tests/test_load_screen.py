"""Unit tests for C64U Load Screen Studio, compositor, CIELAB Koala/Hi-Res quantizer, koala_tool upgrade & GUI."""
from __future__ import annotations

import importlib.util
import sys
import tkinter as tk
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from c64u_studio.agy_cli import AgyCliConnector, AgyPromptResult
from c64u_studio.c64_studio import C64StudioApp
from c64u_studio.load_screen import (
    LoadScreenConfig,
    apply_crt_scanlines,
    bresenham_line,
    build_retro_illustrator_prompt,
    composite_load_screen,
    convert_to_c64_load_screen,
    decode_hires_bytes,
    decode_koala_bytes,
    discover_game_load_screens,
    export_koala_scene_project,
    flood_fill_indices,
    generate_ai_load_screen_artwork,
    generate_load_screen_asm,
    generate_procedural_retro_backdrop,
    import_c64_load_screen,
    render_clash_heatmap,
    render_commodore_logo_rgba,
    repack_load_screen_result,
)
from c64u_studio.load_screen_window import LoadScreenStudioWindow


@pytest.fixture(scope="module")
def tk_root():
    existing = getattr(tk, "_default_root", None)
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.withdraw()
                return existing
        except tk.TclError:
            pass
    root = tk.Tk()
    root.withdraw()
    return root


def test_commodore_logo_and_chrome_title_compositor() -> None:
    logo = render_commodore_logo_rgba(diameter=64, label="COMMODORE 64")
    assert logo.mode == "RGBA"
    assert logo.width > 64 and logo.height > 64
    px = list(logo.getdata())
    # Must contain both Commodore blue ring pixels and red lower-pennant pixels
    assert any(r < 100 and b > 150 and a > 200 for r, g, b, a in px)
    assert any(r > 170 and b < 90 and a > 200 for r, g, b, a in px)

    backdrop = generate_procedural_retro_backdrop("Synthwave Horizon", width=640, height=400)
    cfg = LoadScreenConfig(
        title_text="DODGEBALL '88",
        subtitle_text="PRESS FIRE TO PLAY",
        chrome_style="Classic 80s Chrome",
        commodore_logo="Top-Right",
        arcade_frame=True,
    )
    comp = composite_load_screen(backdrop, cfg)
    assert comp.size == (320, 200)
    assert comp.mode == "RGB"
    # Verify compositing actually drew distinct high-contrast title/logo pixels over raw backdrop
    raw_320 = backdrop.resize((320, 200))
    assert list(comp.getdata()) != list(raw_320.getdata())


@pytest.mark.parametrize("dither", ["bayer", "floyd", "atkinson", "none"])
def test_koala_and_hires_conversion_and_asm_generation(dither: str) -> None:
    src = generate_procedural_retro_backdrop("Deep Space Starfield", width=640, height=400)

    # 1. Koala Painter Multicolor (160x200 -> 10,003 bytes with $6000 header)
    koala_res = convert_to_c64_load_screen(
        src,
        LoadScreenConfig(mode="koala", dither=dither, title_text="STAR FIGHTER", commodore_logo="Top-Left"),
    )
    assert koala_res.mode == "koala"
    assert koala_res.width == 160 and koala_res.height == 200
    assert len(koala_res.bitmap) == 8000
    assert len(koala_res.screen_ram) == 1000
    assert len(koala_res.color_ram) == 1000
    assert len(koala_res.binary_data) == 10003
    assert koala_res.binary_data[:2] == b"\x00\x60"
    assert koala_res.preview_image is not None and koala_res.preview_image.size == (320, 200)

    asm_koala = generate_load_screen_asm(koala_res, title="STAR FIGHTER")
    assert "BasicUpstart2(start)" in asm_koala
    assert "lda #$18" in asm_koala
    assert "color_data:" in asm_koala

    # Clash heatmap & CRT scanlines helpers
    heat = render_clash_heatmap(koala_res)
    assert heat.size == (320, 200)
    crt = apply_crt_scanlines(koala_res.preview_image.resize((640, 400)))
    assert crt.size == (640, 400)

    # 2. Hi-Res Standard Bitmap (320x200 -> 9,002 bytes with $2000 header)
    if dither == "bayer":
        hires_res = convert_to_c64_load_screen(src, LoadScreenConfig(mode="hires", dither="bayer", title_text="HI-RES"))
        assert hires_res.mode == "hires"
        assert hires_res.width == 320 and hires_res.height == 200
        assert len(hires_res.bitmap) == 8000
        assert len(hires_res.screen_ram) == 1000
        assert len(hires_res.binary_data) == 9002
        assert hires_res.binary_data[:2] == b"\x00\x20"
        asm_hires = generate_load_screen_asm(hires_res, title="HI-RES")
        assert "lda #$08" in asm_hires
        assert "color_data:" not in asm_hires


def test_export_koala_scene_and_upgraded_koala_tool_render(tmp_path: Path) -> None:
    src = generate_procedural_retro_backdrop("Synthwave Horizon")
    cfg = LoadScreenConfig(mode="koala", dither="bayer", title_text="DODGEBALL '88", bg_color=0)
    res = convert_to_c64_load_screen(src, cfg)

    scene_py, bin_kla, art_png = export_koala_scene_project(
        res,
        tmp_path / "loading",
        stem="dodgeball_loading",
        source_image=src,
        config=cfg,
    )
    assert scene_py.is_file()
    assert bin_kla.is_file() and bin_kla.stat().st_size == 10003
    assert art_png.is_file()

    # Load tools/bitmap/koala_tool.py and re-render the exported scene via blit_image()
    koala_tool_path = Path(__file__).resolve().parent.parent / "tools" / "bitmap" / "koala_tool.py"
    spec = importlib.util.spec_from_file_location("koala_tool", koala_tool_path)
    assert spec and spec.loader
    kt = importlib.util.module_from_spec(spec)
    sys.modules["koala_tool"] = kt
    spec.loader.exec_module(kt)

    bin_kla.unlink()
    preview_out = tmp_path / "koala_preview.png"
    kt.render(scene_py, png=preview_out)
    assert bin_kla.is_file() and bin_kla.stat().st_size == 10003
    assert preview_out.is_file()


def test_agy_retro_arcade_illustrator_prompt_and_discovery(tmp_path: Path) -> None:
    out_png = tmp_path / "retro_arcade_artwork.png"
    prompt = build_retro_illustrator_prompt(
        "High-drama dodgeball near-miss action",
        style_name="1980s Arcade Box Art",
        output_png=out_png,
        leave_title_room=True,
        title_position="Top",
    )
    assert "image-generator" in prompt
    assert "Retro Arcade Illustrator" in prompt
    assert str(out_png) in prompt

    agy = AgyCliConnector(workspace_dir=tmp_path)

    def _fake_run_prompt(*_a, **_kw) -> AgyPromptResult:
        # Simulate image-generator writing a high-res artwork PNG
        Image.new("RGB", (512, 320), (40, 20, 120)).save(out_png)
        return AgyPromptResult(
            success=True,
            response_text=f"SAVED_IMAGE: {out_png}",
            stderr="",
            return_code=0,
            command=["agy"],
            touched_files=[out_png],
        )

    with mock.patch.object(agy, "run_prompt", side_effect=_fake_run_prompt):
        img, saved, msg = generate_ai_load_screen_artwork(
            agy,
            "High-drama dodgeball near-miss action",
            output_dir=tmp_path,
        )
    assert img is not None and img.size == (512, 320)
    assert saved == out_png
    assert "Retro Arcade Illustrator" in msg


def test_load_screen_studio_window_and_ide_integration(tk_root, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("C64U_STUDIO_SETTINGS", str(tmp_path / "settings.json"))
    app = C64StudioApp(root=tk_root, skip_boot=True, start_maximized=False)
    tk_root.update_idletasks()

    assert "btn-load-screen-studio" in app.menu_columns["gamedev"]
    app.action_open_load_screen_studio()
    ls_win = getattr(app, "_load_screen_studio_window", None)
    assert isinstance(ls_win, LoadScreenStudioWindow)
    assert ls_win.win is not None and ls_win.win.winfo_exists()
    assert ls_win._last_result is not None
    assert len(ls_win._last_result.binary_data) == 10003
    # Verify showcase header badges, prompt, shadow & 3D checkboxes are wired and active by default
    assert not hasattr(ls_win, "var_logo")
    assert ls_win.var_made_on.get() is True
    assert ls_win.var_header_c64_logo.get() is True
    assert ls_win.var_made_for_u.get() is True
    assert ls_win.var_bottom_prompt.get() is True
    assert ls_win.var_title_shadow.get() is True
    assert ls_win.var_title_3d.get() is True
    assert ls_win.var_subtitle.get() == "PRESS ANY KEY OR FIRE TO START"
    cfg_ui = ls_win.current_config()
    assert cfg_ui.commodore_logo == "Off"
    assert cfg_ui.show_made_on_badge is True
    assert cfg_ui.show_header_c64_logo is True
    assert cfg_ui.show_made_for_u_badge is True
    assert cfg_ui.show_bottom_prompt is True
    assert cfg_ui.title_shadow is True
    assert cfg_ui.title_3d is True
    assert cfg_ui.subtitle_text == "PRESS ANY KEY OR FIRE TO START"

    # Switch to Mixed Split mode (320px Hi-Res Header + Title + Prompt + Koala Art) and recompute
    ls_win.var_mode.set("mixed")
    res_mx = ls_win.recompute_now()
    assert res_mx is not None and res_mx.mode == "mixed"
    assert len(res_mx.binary_data) == 10003
    assert len(res_mx.hires_rows) >= 11  # Header rows 0..3 + Top title rows 4..8 + bottom prompt rows 23..24
    assert 0 in res_mx.hires_rows and 4 in res_mx.hires_rows and 23 in res_mx.hires_rows and 24 in res_mx.hires_rows
    assert "Mixed Split" in ls_win.var_metrics.get()

    # Switch to Hi-Res mode and recompute
    ls_win.var_mode.set("hires")
    res_hr = ls_win.recompute_now()
    assert res_hr is not None and len(res_hr.binary_data) == 9002

    # Create a New Screen -> starts from a 100% blank C64 canvas (0 clashes, all black pixels, pen tool active)
    assert hasattr(ls_win, "btn_new_screen")
    ls_win.var_mode.set("koala")
    res_blank = ls_win.action_create_new_screen()
    assert res_blank is not None
    assert res_blank.bg_color == 0
    assert len(res_blank.clash_cells) == 0
    assert all(px == 0 for row in res_blank.pixel_indices for px in row)
    assert ls_win._imported_screen_path is None
    assert ls_win._active_tool == "pen"

    # Send generated viewer ASM directly to the C64U Studio Editor
    ls_win.action_send_asm_to_editor()
    asm_txt = app.asm_text.get("1.0", "end-1c")
    assert "BasicUpstart2(start)" in asm_txt
    assert "bitmap_data:" in asm_txt

    ls_win.win.destroy()


def test_auto_cleanup_clashes_and_mixed_split_kickassembler_compile(tmp_path: Path) -> None:
    """Verify Auto-Cleanup Clashes cuts clash cells, text rows are clash-free, and Mixed Split ASM compiles."""
    import shutil
    import subprocess

    src = generate_procedural_retro_backdrop("Synthwave Horizon", width=640, height=400)
    base_kw = dict(
        mode="koala",
        dither="bayer",
        dither_strength=0.55,
        title_text="DODGEBALL 88",
        subtitle_text="PRESS FIRE TO PLAY",
        chrome_style="Classic 80s Chrome",
        commodore_logo="Top-Right",
    )
    res_raw = convert_to_c64_load_screen(src, LoadScreenConfig(auto_cleanup_clashes=False, **base_kw))
    res_clean = convert_to_c64_load_screen(src, LoadScreenConfig(auto_cleanup_clashes=True, **base_kw))

    assert len(res_clean.clash_cells) < len(res_raw.clash_cells)
    assert res_clean.cleaned_clash_count > 0
    # Bottom subtitle rows (23..24 -> cell indices 920..999) must have zero clashes
    assert not any(ci >= 920 for ci in res_clean.clash_cells)

    # Mixed Raster Split mode
    res_mixed = convert_to_c64_load_screen(
        src,
        LoadScreenConfig(
            mode="mixed",
            auto_cleanup_clashes=True,
            title_text="DODGEBALL 88",
            subtitle_text="PRESS FIRE TO PLAY",
            commodore_logo="Top-Right",
        ),
    )
    assert res_mixed.mode == "mixed"
    assert res_mixed.width == 320 and res_mixed.height == 200
    assert 0 in res_mixed.hires_rows and 23 in res_mixed.hires_rows and 24 in res_mixed.hires_rows
    assert len(res_mixed.clash_cells) == 0

    asm_mixed = generate_load_screen_asm(res_mixed, title="DODGEBALL 88")
    assert "raster_irq:" in asm_mixed
    assert "split_lines:" in asm_mixed
    assert "split_d016:" in asm_mixed

    # Actually assemble the generated Mixed Split viewer with KickAssembler if available!
    jar = Path(__file__).resolve().parent.parent / "tools" / "kickassembler" / "KickAss.jar"
    if shutil.which("java") and jar.is_file():
        asm_file = tmp_path / "mixed_load_screen.asm"
        asm_file.write_text(asm_mixed, encoding="utf-8")
        proc = subprocess.run(
            ["java", "-jar", str(jar), str(asm_file)],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert (tmp_path / "mixed_load_screen.prg").is_file()


def test_import_existing_koala_hires_scene_and_asm(tmp_path: Path) -> None:
    """Verify lossless import of previously written .kla, .art, .py scene, and .asm load screens."""
    src = generate_procedural_retro_backdrop("Synthwave Horizon", width=640, height=400)
    koala = convert_to_c64_load_screen(src, LoadScreenConfig(mode="koala", title_text="IMPORT TEST"))
    kla_path = tmp_path / "existing.kla"
    kla_path.write_bytes(koala.binary_data)

    imp_kla = import_c64_load_screen(kla_path)
    assert imp_kla.mode == "koala"
    assert imp_kla.binary_data == koala.binary_data
    assert imp_kla.pixel_indices == koala.pixel_indices

    # Hi-Res .art round-trip
    hires = convert_to_c64_load_screen(src, LoadScreenConfig(mode="hires", title_text="HIRES"))
    art_path = tmp_path / "existing.art"
    art_path.write_bytes(hires.binary_data)
    imp_art = import_c64_load_screen(art_path)
    assert imp_art.mode == "hires"
    assert imp_art.binary_data == hires.binary_data
    assert imp_art.pixel_indices == hires.pixel_indices

    # KickAssembler .asm viewer round-trip
    asm_path = tmp_path / "viewer.asm"
    asm_path.write_text(generate_load_screen_asm(koala, title="IMPORT TEST"), encoding="utf-8")
    imp_asm = import_c64_load_screen(asm_path)
    assert imp_asm.mode == "koala"
    assert imp_asm.bg_color == koala.bg_color
    assert imp_asm.bitmap == koala.bitmap
    assert imp_asm.screen_ram == koala.screen_ram
    assert imp_asm.color_ram == koala.color_ram

    # loading_scene.py round-trip
    scene_py, _, _ = export_koala_scene_project(koala, tmp_path / "game_loading", stem="title_scene")
    imp_py = import_c64_load_screen(scene_py)
    assert imp_py.mode == "koala"
    assert len(imp_py.binary_data) == 10003


def test_load_screen_studio_split_slider_zoom_pan_and_pixel_editor(
    tk_root, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify draggable Side-by-Side split slider, Koala import into UI, Zoom/Pan, Pen/Erase/Line/Fill & Undo/Redo."""
    monkeypatch.setenv("C64U_STUDIO_SETTINGS", str(tmp_path / "settings.json"))
    app = C64StudioApp(root=tk_root, skip_boot=True, start_maximized=False)
    tk_root.update_idletasks()

    app.action_open_load_screen_studio()
    ls_win = getattr(app, "_load_screen_studio_window", None)
    assert isinstance(ls_win, LoadScreenStudioWindow)
    assert ls_win.win is not None

    # 1. Draggable Side-by-Side Split Slider
    ls_win.var_view.set("split")
    ls_win.set_split_ratio(0.25)
    assert abs(ls_win._split_ratio - 0.25) < 1e-4
    ls_win.set_split_ratio(0.78)
    assert abs(ls_win._split_ratio - 0.78) < 1e-4

    # 2. Import an existing Koala screen directly into the window
    src = generate_procedural_retro_backdrop("Deep Space Starfield", width=640, height=400)
    koala = convert_to_c64_load_screen(src, LoadScreenConfig(mode="koala", bg_color=0))
    kla_path = tmp_path / "game_title.kla"
    kla_path.write_bytes(koala.binary_data)
    ls_win.load_imported_c64_screen(kla_path)
    assert ls_win._last_result is not None
    assert ls_win._last_result.binary_data == koala.binary_data

    # 3. Dynamic Monitor Scaling + Zoom & Pan — verify exact 16:10 scaling & 0.0px pixel-grid alignment!
    from c64u_studio.modern_ui import StudioButton, StudioSegmentedButton, StudioSwitch

    assert isinstance(ls_win.btn_run_c64u, StudioButton)
    assert isinstance(ls_win._mode_seg, StudioSegmentedButton)
    assert isinstance(ls_win._view_seg, StudioSegmentedButton)
    assert isinstance(ls_win.chk_auto_clean, StudioSwitch)

    # Real live Tk layout must expand canvas_host (never collapse to 1px inside a Card!)
    ls_win.win.update()
    ls_win._finish_resize_redraw()
    assert ls_win.canvas_host.winfo_height() >= 300
    assert ls_win._canvas_w >= 480 and ls_win._canvas_h >= 300
    assert ls_win._canvas_w * 10 == ls_win._canvas_h * 16

    # Large ultrawide/4K host area dynamically scales canvas well beyond 640x400 while preserving exact 16:10 ratio
    big_w, big_h = ls_win._compute_dynamic_canvas_size(1980, 900)
    assert big_w > 1200 and big_h > 750
    assert big_w * 10 == big_h * 16

    class _FakeEvt:
        width = 1980
        height = 900

    ls_win._on_canvas_host_resize(_FakeEvt())  # type: ignore[arg-type]
    ls_win._finish_resize_redraw()
    assert ls_win._canvas_w == big_w and ls_win._canvas_h == big_h
    assert ls_win._canvas_to_native_pixel(big_w // 2, big_h // 2) == (80, 100)

    ls_win.zoom_in()
    assert ls_win._zoom == 2.0
    ls_win.set_zoom(8.0, anchor=(213, 137))
    vx0, vy0, vx1, vy1 = ls_win._view_crop
    # In Koala mode, crop X must snap to even logical pixels so every fat pixel aligns 1:1 with the grid
    assert vx0 % 2 == 0 and vx1 % 2 == 0
    # Hover box for a single 1px brush pixel at (vx0 // 2 + 3, vy0 + 2) must be exact 2x1 logical (NOT 8x8 cell!)
    px_t, py_t = vx0 // 2 + 3, vy0 + 2
    lx0, ly0, lx1, ly1 = ls_win._pixel_footprint_logical_box(px_t, py_t)
    assert (lx1 - lx0) == 2.0 and (ly1 - ly0) == 1.0
    ls_win._draw_pixel_hover_cursor(px_t, py_t)
    assert len(ls_win.preview_canvas.find_withtag("pixel_hover")) >= 1

    ls_win.zoom_reset()
    assert ls_win._zoom == 1.0 and ls_win._pan_x == 0.0 and ls_win._pan_y == 0.0

    # 4. Pixel Editing (Pen, Line, Erase, Fill) + Undo / Redo + hardware-legal repack
    ls_win.var_view.set("c64")
    orig_px = ls_win._last_result.pixel_indices[10][10]
    draw_col = 7 if orig_px != 7 else 1
    ls_win.set_active_color(draw_col)
    ls_win.set_tool("pen")
    ls_win._push_undo_snapshot()
    ls_win._apply_stroke_points(bresenham_line(10, 10, 14, 10), draw_col)
    assert ls_win._has_pixel_edits is True
    assert ls_win._last_result.pixel_indices[10][10] == draw_col
    assert ls_win._last_result.pixel_indices[10][14] == draw_col
    assert len(ls_win._last_result.binary_data) == 10003
    assert "[EDITED]" in ls_win.var_metrics.get()

    # Undo restores original pixel; Redo re-applies edited pixel!
    ls_win.action_undo()
    assert ls_win._last_result.pixel_indices[10][10] == orig_px
    ls_win.action_redo()
    assert ls_win._last_result.pixel_indices[10][10] == draw_col

    # Erase tool paints back to BG color
    ls_win.set_tool("erase")
    ls_win._push_undo_snapshot()
    ls_win._apply_stroke_points([(10, 10)], ls_win._last_result.bg_color)
    assert ls_win._last_result.pixel_indices[10][10] == ls_win._last_result.bg_color

    ls_win.win.destroy()


def test_discover_game_load_screens_and_studio_auto_load(
    tk_root, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Koala auto-detection for a loaded game and 1-click loading into Sprite Studio & Load Screen Studio."""
    monkeypatch.setenv("C64U_STUDIO_SETTINGS", str(tmp_path / "settings.json"))

    # Create a realistic game project with build.py, main.asm, and loading/loading.kla + loading_scene.py
    game_dir = tmp_path / "star_blaster"
    loading_dir = game_dir / "loading"
    loading_dir.mkdir(parents=True)

    main_asm = game_dir / "star_blaster.asm"
    main_asm.write_text('BasicUpstart2(start)\n* = $0810\nstart: rts\n', encoding="utf-8")
    (game_dir / "build.py").write_text(
        'TITLE = "STAR BLASTER"\n'
        'STEPS = [\n'
        '    ("koala", "loading/loading_scene.py"),\n'
        '    ("asm", "star_blaster.asm"),\n'
        ']\n',
        encoding="utf-8",
    )

    src = generate_procedural_retro_backdrop("Synthwave Horizon", width=640, height=400)
    koala = convert_to_c64_load_screen(src, LoadScreenConfig(mode="koala", title_text="STAR BLASTER"))
    kla_path = loading_dir / "loading.kla"
    kla_path.write_bytes(koala.binary_data)
    (loading_dir / "loading_scene.py").write_text(
        'OUTPUT = "loading"\nBACKGROUND = 0\n',
        encoding="utf-8",
    )

    # 1. Pure discovery from any file inside the game project (compiled .kla prioritized first!)
    found = discover_game_load_screens(loaded_file=main_asm)
    assert len(found) >= 1
    assert found[0].resolve() == kla_path.resolve()

    # Also verify real repo game (ironfront) if present
    ironfront_build = Path(__file__).resolve().parent.parent / "game_dev" / "ironfront" / "build.py"
    if ironfront_build.is_file():
        iron_found = discover_game_load_screens(loaded_file=ironfront_build)
        assert iron_found and iron_found[0].name == "loading.kla"

    # 2. Sprite Studio auto-detects & loads the loaded game's Koala screen directly into Sprite Studio!
    app = C64StudioApp(root=tk_root, skip_boot=True, start_maximized=False)
    app.loaded_file = main_asm
    tk_root.update_idletasks()

    app.action_open_sprite_studio(initial_tab="game")
    spr_win = getattr(app, "_sprite_studio_window", None)
    assert spr_win is not None and spr_win.win is not None
    assert spr_win.detected_koala_paths
    assert spr_win.detected_koala_paths[0].resolve() == kla_path.resolve()
    assert "loading.kla" in (spr_win.game_koala_lbl.cget("text") if spr_win.game_koala_lbl else "")

    loaded_ok = spr_win.action_load_game_koala()
    assert loaded_ok is True
    assert spr_win._loaded_koala_path is not None
    assert spr_win._loaded_koala_path.resolve() == kla_path.resolve()
    assert spr_win.active_right_tab == "import"
    assert spr_win._loaded_source_image_bytes is not None and len(spr_win._loaded_source_image_bytes) > 100
    assert len(spr_win.project.frames) >= 1

    # 3. 1-click handoff from Sprite Studio -> Load Screen Studio full-screen editor
    opened_fs = spr_win.action_open_koala_in_load_screen_studio()
    assert opened_fs is True
    ls_win = getattr(app, "_load_screen_studio_window", None)
    assert isinstance(ls_win, LoadScreenStudioWindow)
    assert ls_win._imported_screen_path is not None
    assert ls_win._imported_screen_path.resolve() == kla_path.resolve()
    assert ls_win._last_result is not None
    assert ls_win._last_result.binary_data == koala.binary_data

    # 4. Opening Load Screen Studio fresh with a game loaded also auto-detects & loads the game's Koala screen!
    ls_win.win.destroy()
    app._load_screen_studio_window = None
    app.action_open_load_screen_studio()
    ls_win2 = getattr(app, "_load_screen_studio_window", None)
    assert isinstance(ls_win2, LoadScreenStudioWindow)
    assert ls_win2._imported_screen_path is not None
    assert ls_win2._imported_screen_path.resolve() == kla_path.resolve()

    ls_win2.win.destroy()
    spr_win.close()


@pytest.mark.parametrize("mode", ["koala", "mixed", "hires"])
def test_showcase_header_badges_footer_3d_and_shadow_options(mode: str) -> None:
    """Verify all 6 requested showcase checkboxes render pixel-exact, clash-free overlays and toggle cleanly."""
    src = generate_procedural_retro_backdrop("Synthwave Horizon", width=640, height=400)
    full_cfg = LoadScreenConfig(
        mode=mode,
        title_text="DODGEBALL '88",
        subtitle_text="PRESS ANY KEY OR FIRE TO START",
        show_made_on_badge=True,
        show_header_c64_logo=True,
        show_made_for_u_badge=True,
        show_bottom_prompt=True,
        title_shadow=True,
        title_3d=True,
    )
    res_full = convert_to_c64_load_screen(src, full_cfg)
    # Zero clashes on header (0..159), title band (160..359), and bottom prompt bar (920..999) in ALL modes!
    assert not any(ci < 360 or ci >= 920 for ci in res_full.clash_cells)
    if mode in ("koala", "mixed"):
        assert len(res_full.clash_cells) == 0
    cell_w = 4 if mode == "koala" else 8
    rows = res_full.pixel_indices

    # 1. Top-left MADE ON / C64U STUDIO badge (cyan top rule, white MADE ON, cyan C64U STUDIO, lt-blue bottom rule)
    assert rows[2][2 * cell_w] == 3
    assert rows[28][2 * cell_w] == 14
    left_row1 = {rows[y][x] for y in range(8, 16) for x in range(cell_w, 16 * cell_w)}
    left_row2 = {rows[y][x] for y in range(16, 24) for x in range(cell_w, 16 * cell_w)}
    assert 1 in left_row1  # White MADE ON
    assert 3 in left_row2  # Cyan C64U STUDIO

    # 2. Top-center Commodore C= logo (Light Blue C-ring + Red top pennant + Light Blue bottom pennant)
    logo_top_pennant = {rows[y][x] for y in range(9, 15) for x in range(20 * cell_w, 23 * cell_w)}
    logo_bot_pennant = {rows[y][x] for y in range(17, 23) for x in range(20 * cell_w, 23 * cell_w)}
    logo_c_ring = {rows[y][x] for y in range(4, 28) for x in range(17 * cell_w, 20 * cell_w)}
    assert 2 in logo_top_pennant
    assert 14 in logo_bot_pennant
    assert 14 in logo_c_ring

    # 3. Top-right MADE FOR U + 5-color C64 rainbow bar (Red 2, Orange 8, Yellow 7, Green 5, Cyan 3)
    right_row1 = {rows[y][x] for y in range(8, 16) for x in range(24 * cell_w, 39 * cell_w)}
    assert 7 in right_row1  # Yellow MADE FOR U
    for idx, expected_col in enumerate((2, 8, 7, 5, 3)):
        sx = (26 + idx * 2) * cell_w + 1
        assert rows[19][sx] == expected_col

    # 4. Bottom prompt bar (multi-color divider at y=187 + crisp white text on rows 24)
    assert rows[187][2 * cell_w] == 14
    assert rows[187][11 * cell_w] == 3
    assert rows[187][20 * cell_w] == 1
    footer_row24 = {rows[y][x] for y in range(192, 200) for x in range(res_full.width)}
    assert 1 in footer_row24

    # Turning off show_bottom_prompt removes the bottom prompt bar cleanly
    no_prompt_res = convert_to_c64_load_screen(
        src,
        LoadScreenConfig(
            mode=mode,
            title_text="DODGEBALL '88",
            subtitle_text="PRESS ANY KEY OR FIRE TO START",
            show_made_on_badge=True,
            show_header_c64_logo=True,
            show_made_for_u_badge=True,
            show_bottom_prompt=False,
        ),
    )
    assert no_prompt_res.pixel_indices[187:200] != res_full.pixel_indices[187:200]

    # 5 & 6. Main title 3D extrusion & drop shadow toggles each produce visibly distinct pixel outputs
    res_flat = convert_to_c64_load_screen(
        src,
        LoadScreenConfig(
            mode=mode,
            title_text="DODGEBALL '88",
            subtitle_text="PRESS ANY KEY OR FIRE TO START",
            show_made_on_badge=True,
            show_header_c64_logo=True,
            show_made_for_u_badge=True,
            show_bottom_prompt=True,
            title_shadow=False,
            title_3d=False,
        ),
    )
    res_shd = convert_to_c64_load_screen(
        src,
        LoadScreenConfig(
            mode=mode,
            title_text="DODGEBALL '88",
            subtitle_text="PRESS ANY KEY OR FIRE TO START",
            show_made_on_badge=True,
            show_header_c64_logo=True,
            show_made_for_u_badge=True,
            show_bottom_prompt=True,
            title_shadow=True,
            title_3d=False,
        ),
    )
    res_3d = convert_to_c64_load_screen(
        src,
        LoadScreenConfig(
            mode=mode,
            title_text="DODGEBALL '88",
            subtitle_text="PRESS ANY KEY OR FIRE TO START",
            show_made_on_badge=True,
            show_header_c64_logo=True,
            show_made_for_u_badge=True,
            show_bottom_prompt=True,
            title_shadow=False,
            title_3d=True,
        ),
    )
    title_band_flat = res_flat.pixel_indices[32:68]
    title_band_shd = res_shd.pixel_indices[32:68]
    title_band_3d = res_3d.pixel_indices[32:68]
    title_band_both = res_full.pixel_indices[32:68]
    assert title_band_shd != title_band_flat
    assert title_band_3d != title_band_flat
    assert title_band_3d != title_band_shd
    assert title_band_both != title_band_flat
    for variant in (res_flat, res_shd, res_3d):
        assert not any(ci < 360 or ci >= 920 for ci in variant.clash_cells)
        if mode in ("koala", "mixed"):
            assert len(variant.clash_cells) == 0
