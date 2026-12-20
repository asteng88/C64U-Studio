"""
Tests for the Modern-only ModernTtk UI, Settings modal, theme switching,
and popup styling in C64U Studio.
"""

from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path

import pytest

from c64u_studio.c64_studio import C64StudioApp
from c64u_studio.modern_ui import (
    HAS_MODERNTTK,
    StudioBadge,
    StudioButton,
    StudioCheckbox,
    StudioCombobox,
    StudioEntry,
    StudioMenuButton,
    StudioScrollbar,
    StudioSearchBar,
    StudioSegmentedButton,
    StudioSettingsModal,
    StudioSwitch,
    UI_MODE_MODERN,
    mtk,
    normalize_ui_mode,
)


@pytest.fixture(scope="module")
def modern_root():
    existing = getattr(tk, "_default_root", None)
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.withdraw()
                return existing
        except tk.TclError:
            pass
    r = tk.Tk()
    r.withdraw()
    return r


@pytest.fixture
def isolated_settings(tmp_path, monkeypatch):
    cfg = tmp_path / "studio_settings.json"
    monkeypatch.setenv("C64U_STUDIO_SETTINGS", str(cfg))
    return cfg


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_modern_mode_is_default_and_uses_modernttk_components(modern_root, isolated_settings):
    root = modern_root
    app = C64StudioApp(root=root, skip_boot=True, start_maximized=False)
    root.update_idletasks()

    # Modern-only UI (no Retro border_canvas / set_ui_mode)
    assert app.ui_mode == UI_MODE_MODERN
    assert app.is_modern_ui() is True
    assert normalize_ui_mode("retro") == UI_MODE_MODERN
    assert not hasattr(app, "border_canvas")
    assert not hasattr(app, "set_ui_mode")

    # Modern Floating Menu Bar (File, Build, C64U, Games, Help) + Command Palette + Collapsible Sidebar
    assert set(app._modern_menus.keys()) == {"file", "build", "device", "gamedev", "help"}
    for hdr_id, expected_label in (
        ("menu-btn-file", "File"),
        ("menu-btn-build", "Build"),
        ("menu-btn-device", "C64U"),
        ("menu-btn-gamedev", "Games"),
        ("menu-btn-help", "Help"),
    ):
        assert isinstance(app.col_headers[hdr_id], StudioMenuButton)
        assert app.col_headers[hdr_id].cget("text") == expected_label
        assert isinstance(app.col_headers[hdr_id].cget("menu"), mtk.Menu)

    assert isinstance(app._modern_sidebar, mtk.Sidebar)
    assert app._modern_sidebar.get() == "tab-asm"
    app._modern_sidebar.select("tab-hw", notify=True)
    assert app._active_tab == "tab-hw"
    app.switch_tab("tab-asm")
    assert app._modern_sidebar.get() == "tab-asm"

    assert isinstance(app._modern_command_palette, mtk.CommandPalette)
    assert len(app._modern_command_palette._commands) >= 40
    assert isinstance(app._modern_editor_menu, mtk.Menu)

    # Notebook content stack (top pill tab bar hidden in Modern Mode; sidebar handles workspace nav)
    assert isinstance(app._modern_notebook, mtk.Notebook)
    assert app._modern_notebook._tab_bar.winfo_manager() == ""
    assert len(app.tab_buttons) == 6

    # Compact 5-Language Dropdown (saves toolbar horizontal space) + AI Execution Mode Segmented Pill
    assert isinstance(app._modern_lang_combo, StudioCombobox)
    assert len(app._lang_label_to_code) == 5
    assert app._modern_lang_seg is None
    app._modern_lang_combo.set("ASM (6502)", notify=True)
    assert app.file_mode == "asm"
    app._modern_lang_combo.set("BASIC V2", notify=True)
    assert app.file_mode == "basic"
    app._modern_lang_combo.set("Python", notify=True)
    assert app.file_mode == "py"
    assert isinstance(app._modern_agy_mode_seg, StudioSegmentedButton)
    assert app._modern_agy_mode_seg.get() == "auto"
    assert app.agy_mode_var.get() == "auto"

    # Redundant ASM toolbar switch removed; remaining Switches & Checkboxes present
    assert app._modern_asm_switch is None
    assert isinstance(app._modern_labels_switch, StudioSwitch)
    assert isinstance(app.agy_chk_watch, StudioSwitch)
    assert isinstance(app.agy_chk_ctx, StudioCheckbox)
    assert isinstance(app.agy_chk_cont, StudioCheckbox)
    assert isinstance(app.agy_chk_apply, StudioCheckbox)

    # Modern Comboboxes, SearchBars, Entries, Pill Buttons, Cards, Badges, Scrollbars, StatusBar
    assert isinstance(app.agy_provider_menu, StudioCombobox)
    assert isinstance(app.agy_model_menu, StudioCombobox)
    assert isinstance(app.agy_effort_menu, StudioCombobox)
    assert isinstance(app.py_find_entry, StudioSearchBar)
    assert isinstance(app.find_entry, StudioSearchBar)
    assert isinstance(app.sym_filter_entry, StudioSearchBar)
    assert isinstance(app.agy_prompt_entry, StudioEntry)
    assert isinstance(app.inp_addr_entry, StudioEntry)
    assert isinstance(app.btn_quick_run, StudioButton)
    assert isinstance(app.btn_build_format, StudioButton)
    assert isinstance(app.btn_settings, StudioButton)
    assert isinstance(app.hw_card_actions, mtk.Card)
    assert isinstance(app.agy_top_bar, mtk.Card)
    assert isinstance(app.mode_badge_lbl, StudioBadge)
    assert isinstance(app.py_scroll, StudioScrollbar)
    assert isinstance(app._modern_status_bar, mtk.StatusBar)


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_settings_modal_switches_modern_themes_preserving_buffers(modern_root, isolated_settings, tmp_path):
    root = modern_root
    app = C64StudioApp(root=root, skip_boot=True, start_maximized=False)
    root.update_idletasks()

    # Load a file, edit unsaved text, and write a log entry before switching themes
    sample_asm = tmp_path / "demo.asm"
    sample_asm.write_text("start:\n  lda #$01\n  sta $d020\n  rts\n", encoding="utf-8")
    app.load_project_file(sample_asm)
    app.asm_text.insert(tk.END, "// unsaved modern edit\n")
    app._on_asm_changed()
    app._write_log("KEEP THIS LOG LINE")
    app.switch_tab("tab-asm")

    # Open Settings modal — Modern-only (no Retro mode switcher)
    app.action_open_settings()
    root.update_idletasks()
    modal = app._last_settings_modal
    assert isinstance(modal, StudioSettingsModal)
    assert modal.dlg is not None and modal.dlg.winfo_exists()
    assert not hasattr(modal, "mode_switcher")
    assert isinstance(modal.dark_light_switch, StudioSwitch)
    assert isinstance(modal.chk_auto_apply, StudioCheckbox)

    modal.theme_combo.set("dracula", notify=True)
    modal.apply_btn.invoke()
    root.update_idletasks()

    assert app.ui_mode == UI_MODE_MODERN
    assert app.is_modern_ui() is True
    assert app.modern_theme == "dracula"
    assert "// unsaved modern edit" in app.asm_text.get("1.0", "end-1c")
    assert "KEEP THIS LOG LINE" in app.log_text.get("1.0", "end-1c")

    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert saved["modern_theme"] == "dracula"

    # Switching to light theme updates editor background cleanly
    app.set_modern_theme("fluent_light", persist=False)
    assert app._modern_palette is not None
    assert app._modern_palette["is_dark"] is False


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_ai_streaming_causes_zero_layout_width_jitter_or_tab_flicker(modern_root, isolated_settings, tmp_path):
    """Ensure rapid AI code streaming never jitters badge/button widths, recreates file tabs, or jumps labels."""
    from c64u_studio.agy_cli import ExtractedCodeBlock

    root = modern_root
    app = C64StudioApp(root=root, skip_boot=True, start_maximized=False)
    root.update_idletasks()

    sample = tmp_path / "dodgeball.asm"
    base_lines = [f"lbl_{i}:\n  lda #$0{i % 10}\n  sta $d020" for i in range(60)]
    base_code = "\n".join(base_lines) + "\n"
    sample.write_text(base_code, encoding="utf-8")
    app.load_project_file(sample)
    app.switch_tab("tab-asm")
    root.update_idletasks()

    # Record initial widget widths & file-tab button identity
    init_cursor_w = int(app.asm_cursor_lbl["width"])
    init_busy_w = int(app._modern_busy_badge["width"])
    init_live_w = int(app.agy_live_lbl["width"])
    init_send_w = int(app.btn_agy_send["width"])
    tab_id = app.active_file_tab_id
    assert tab_id is not None

    # Simulate streaming chunks + timer ticks (174s -> 181s)
    streamed = base_code
    app._preview_streaming_code_block(ExtractedCodeBlock(language_tag="asm", studio_mode="asm", code=streamed), tab_id)
    tab_btn_obj = app.file_tab_buttons[tab_id]

    for sec in range(174, 182):
        streamed += f"lbl_stream_{sec}:\n  inx\n  bne lbl_stream_{sec}\n"
        app._preview_streaming_code_block(ExtractedCodeBlock(language_tag="asm", studio_mode="asm", code=streamed), tab_id)
        app._busy_phase = f"AGY STREAMING CODE... [{sec}S]"
        app._draw_bottom_deck()
        app.btn_agy_send.configure(text=f"... STREAMING ({sec}s)")
        app._set_agy_live_banner(True, f"▶ AGY STREAMING CODE... [{sec}s] — Live-editing ASM editor")
        root.update_idletasks()

        assert int(app.asm_cursor_lbl["width"]) == init_cursor_w
        assert int(app._modern_busy_badge["width"]) == init_busy_w
        assert int(app.agy_live_lbl["width"]) == init_live_w
        assert int(app.btn_agy_send["width"]) == init_send_w
        # Same file tab button instance reused — never destroyed/recreated on every chunk
        assert app.file_tab_buttons[tab_id] is tab_btn_obj

    # All streamed labels were appended cleanly into the 6502 label sidebar
    assert app.label_listbox.size() == 60 + 8


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_ai_effort_strictly_matches_model_effort_tier(modern_root, isolated_settings):
    """Cannot have High in Model and Medium in Effort; effort auto-syncs and switches sibling variants."""
    from c64u_studio.agy_cli import infer_effort_from_model

    assert infer_effort_from_model("gemini-4-neon-high") == "high"
    assert infer_effort_from_model("gemini-4-neon-medium") == "medium"
    assert infer_effort_from_model("", "Default CLI Model") is None
    assert infer_effort_from_model("sonnet", "Claude Sonnet (Latest)") is None

    # Pre-seed a mismatched studio_settings.json (High model + Medium effort) -> startup auto-corrects!
    isolated_settings.write_text(
        json.dumps({"agy_model": "gemini-4-neon-high", "agy_effort": "medium"}),
        encoding="utf-8",
    )
    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()
    assert app.agy_model_var.get() == "gemini-4-neon-high"
    assert app.agy_effort_var.get() == "high"

    # Changing effort to 'medium' switches sibling model from gemini-4-neon-high -> gemini-4-neon-medium!
    app.agy_effort_var.set("medium")
    modern_root.update_idletasks()
    assert app.agy_model_var.get() == "gemini-4-neon-medium"
    assert app.agy_effort_var.get() == "medium"

    # Picking a High-only model locks effort to 'high' (rejects 'medium')
    app.agy_model_var.set("claude-opus-5-5-high")
    modern_root.update_idletasks()
    assert app.agy_effort_var.get() == "high"
    assert app.agy_effort_menu.cget("state") == "disabled"
    app.agy_effort_var.set("low")
    modern_root.update_idletasks()
    assert app.agy_effort_var.get() == "high"

    # Picking Default CLI Model unlocks all effort levels
    app.agy_model_var.set("")
    modern_root.update_idletasks()
    assert app.agy_effort_menu.cget("state") == "readonly"
    app.agy_effort_var.set("xhigh")
    modern_root.update_idletasks()
    assert app.agy_effort_var.get() == "xhigh"


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_all_popups_use_modern_style_and_icon_splash(modern_root, isolated_settings, tmp_path):
    """All popup modals use ModernTtk styling and startup shows the 8x icon splash animation."""
    from c64u_studio.agy_cli import AgyStatus
    from c64u_studio.c64_studio import (
        AgySetupModal,
        BuildOutputModal,
        CompileErrorFixModal,
        CopyrightCautionModal,
        EditorTabState,
        GameAssetGenModal,
        NewFileModal,
        OpenFileModal,
        UnsavedChangesModal,
    )
    from c64u_studio.modern_ui import PromptInputModal, StudioRadioButton, mtk

    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()

    # --- 1. Splash screen displays the 8x high-res app icon (2s hold) and shrinks into top-left ---
    assert app.is_modern_ui()
    app._show_splash_screen()
    modern_root.update_idletasks()
    assert app._splash_win is not None and app._splash_win.winfo_exists()
    assert app._splash_icon_lbl is not None and app._splash_icon_lbl.winfo_exists()
    assert app._splash_start_size == app._app_icon_normal_size * 8
    assert app._splash_hold_ms == 2000
    app._close_splash_screen()
    assert str(app.c64_logo_lbl.cget("image")) == str(app._app_icon_badge_img)

    expected_bg = mtk.ThemeManager.instance().palette.bg.lower()
    expected_border = 0
    btn_cls = StudioButton

    # CopyrightCautionModal
    m_copy = CopyrightCautionModal("DEMO.D64")
    d = m_copy.show_tk(app, lambda _ok: None)
    assert int(d.cget("highlightthickness")) == expected_border
    assert d.cget("bg").lower() == expected_bg
    assert isinstance(m_copy.proceed_btn, btn_cls)
    d.destroy()

    # NewFileModal
    m_new = NewFileModal()
    d = m_new.show_tk(app, lambda _choice: None)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_new.btn_asm, btn_cls)
    d.destroy()

    # CompileErrorFixModal
    m_err = CompileErrorFixModal("6502 ASM COMPILE", "Error at line 1", "asm")
    d = m_err.show_tk(app)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_err.autofix_btn, btn_cls)
    d.destroy()

    # GameAssetGenModal
    m_gen = GameAssetGenModal()
    d = m_gen.show_tk(app)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_gen.generate_btn, btn_cls)
    d.destroy()

    # BuildOutputModal
    m_bld = BuildOutputModal("prg")
    d = m_bld.show_tk(app)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_bld.build_now_btn, btn_cls)
    d.destroy()

    # UnsavedChangesModal
    dirty = [EditorTabState(tab_id="t1", title_hint="hero.asm", needs_disk_save=True)]
    m_uns = UnsavedChangesModal(dirty, mode="compile")
    d = m_uns.show_tk(app, lambda _c: None)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_uns.save_btn, btn_cls)
    d.destroy()

    # OpenFileModal
    m_open = OpenFileModal(initial_path=tmp_path)
    d = m_open.show_tk(app, lambda _p: None)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_open.load_btn, btn_cls)
    d.destroy()

    # AgySetupModal
    st = AgyStatus(installed=True, version="1.6.0", provider="agy", status_message="OK")
    m_agy = AgySetupModal(app.agy, status=st, provider="agy", all_statuses={"agy": st})
    d = m_agy.show_tk(app)
    assert int(d.cget("highlightthickness")) == expected_border
    assert isinstance(m_agy.install_btn, btn_cls)
    assert isinstance(m_agy.provider_buttons["agy"], StudioRadioButton)
    d.destroy()

    # StudioSettingsModal
    app.action_open_settings()
    m_set = app._last_settings_modal
    assert m_set is not None and m_set.dlg is not None
    assert int(m_set.dlg.cget("highlightthickness")) == expected_border
    assert isinstance(m_set.apply_btn, btn_cls)
    m_set.dlg.update_idletasks()
    assert 340 <= m_set.dlg.winfo_reqheight() <= 600
    pref_w, pref_h = getattr(m_set.dlg, "_preferred_size", (0, 0))
    assert 600 <= pref_w <= 960
    assert 380 <= pref_h <= 620
    m_set.dlg.destroy()

    # PromptInputModal (New Game Project)
    app.action_new_game()
    m_prm = app._last_prompt_modal
    assert isinstance(m_prm, PromptInputModal) and m_prm.dlg is not None
    assert int(m_prm.dlg.cget("highlightthickness")) == expected_border
    assert isinstance(m_prm.ok_btn, btn_cls)
    m_prm.dlg.destroy()

    # Presets & Help inline modals
    app.action_open_presets()
    assert int(app._last_presets_dlg.cget("highlightthickness")) == expected_border
    app._last_presets_dlg.destroy()

    app.action_show_help()
    assert int(app._last_help_dlg.cget("highlightthickness")) == expected_border
    app._last_help_dlg.destroy()

    # UserManualWindow (Help -> User Manual)
    assert "btn-user-manual" in app.menu_columns["help"]
    d_man = app.action_show_user_manual()
    man_win = app._user_manual_win
    assert man_win is not None and d_man is not None
    assert int(d_man.cget("highlightthickness")) == expected_border
    assert isinstance(man_win.close_btn, btn_cls)
    assert man_win.toc_list is not None and man_win.toc_list.size() >= 14
    assert man_win.loaded_image_count >= 12
    d_man.destroy()


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_settings_modal_c64u_ip_port_password_and_persistence(modern_root, isolated_settings, monkeypatch):
    """Settings modal configures C64U IP, port, and password (Modern & Retro), tests live, and persists."""
    from unittest.mock import patch
    from c64u_studio.client import C64UClient, FirmwareStatus

    monkeypatch.delenv("C64U_HOST", raising=False)
    monkeypatch.delenv("C64U_PORT", raising=False)
    monkeypatch.delenv("C64U_PASSWORD", raising=False)

    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()

    # 1. Open Settings in Modern Mode and set IP, port, and password
    app.action_open_settings()
    modal = app._last_settings_modal
    assert modal is not None and modal.dlg is not None
    assert modal.c64u_host_var is not None
    assert modal.c64u_port_var is not None
    assert modal.c64u_password_var is not None

    modal.c64u_host_var.set("http://192.168.1.64/")
    modal.c64u_port_var.set("8080")
    modal.c64u_password_var.set("c64secret")
    modern_root.update_idletasks()

    # Test Connection probes the newly entered host/port/password before Apply
    captured_probe = {}

    def _fake_get_info(self_client):
        captured_probe["host"] = self_client.host
        captured_probe["port"] = self_client.port
        captured_probe["password"] = self_client.password
        return {"product": "Ultimate-64", "firmware_version": "1.2.1"}

    with patch.object(C64UClient, "get_info", _fake_get_info):
        modal.c64u_test_btn.invoke()
        modern_root.update_idletasks()

    assert captured_probe == {"host": "192.168.1.64", "port": 8080, "password": "c64secret"}
    assert "Ultimate-64" in modal.c64u_test_status_lbl.cget("text")
    assert "1.2.1" in modal.c64u_test_status_lbl.cget("text")

    # Apply & Save updates live client, headers, bridge status check (even when _in_mainloop=True), and studio_settings.json
    app._in_mainloop = True
    try:
        with patch.object(app, "check_bridge_status") as mock_check_bridge:
            modal.apply_btn.invoke()
            modern_root.update_idletasks()
            mock_check_bridge.assert_called_once_with(notify_user=True)
    finally:
        app._in_mainloop = False

    assert app.client.host == "192.168.1.64"
    assert app.client.port == 8080
    assert app.client.password == "c64secret"
    assert app.client.base_url == "http://192.168.1.64:8080/v1"
    assert app.client._headers() == {"X-Password": "c64secret"}

    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert saved["c64u_host"] == "192.168.1.64"
    assert saved["c64u_port"] == 8080
    assert saved["c64u_password"] == "c64secret"

    # 2. Fresh Studio instance restores saved C64U IP, port, and password automatically
    monkeypatch.delenv("C64U_HOST", raising=False)
    monkeypatch.delenv("C64U_PORT", raising=False)
    monkeypatch.delenv("C64U_PASSWORD", raising=False)

    app2 = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()
    assert app2.client.host == "192.168.1.64"
    assert app2.client.port == 8080
    assert app2.client.password == "c64secret"

    # 3. Reopen Settings, change IP & clear password
    app2.action_open_settings()
    modal2 = app2._last_settings_modal
    assert modal2 is not None and modal2.dlg is not None
    assert modal2.c64u_host_var.get() == "192.168.1.64"
    assert modal2.c64u_password_var.get() == "c64secret"

    modal2.c64u_host_var.set("10.0.0.64")
    modal2.c64u_port_var.set("80")
    modal2.c64u_password_var.set("")
    modal2.apply_btn.invoke()
    modern_root.update_idletasks()

    assert app2.client.host == "10.0.0.64"
    assert app2.client.port == 80
    assert app2.client.password is None
    assert app2.client._headers() == {}


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_target_hardware_c64u_default_and_stock_c64_switching(modern_root, isolated_settings, monkeypatch):
    """Target Hardware defaults to C64 Ultimate, switches cleanly via Settings & header pill, persists, and guides AI."""
    from c64u_studio.agy_cli import (
        HARDWARE_TARGET_C64U,
        HARDWARE_TARGET_STOCK,
        build_c64_prompt,
    )

    monkeypatch.delenv("C64U_TARGET_HARDWARE", raising=False)
    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()

    # Default is C64 Ultimate
    assert app.hardware_target == HARDWARE_TARGET_C64U
    assert app.btn_hw_target.cget("text") == "TARGET: C64U"

    # Prompt includes C64 Ultimate guidance by default
    p_u64 = build_c64_prompt("Write a starfield", language_mode="asm", hardware_target=app.hardware_target)
    assert "COMMODORE 64 ULTIMATE" in p_u64
    assert "REU DMA" in p_u64

    # Switch to Stock C64 via Settings modal and verify persistence
    app.action_open_settings()
    modal = app._last_settings_modal
    assert modal is not None and modal.hw_target_switcher is not None
    assert modal.hw_target_switcher.get() == "C64 Ultimate"
    modal.hw_target_switcher.set("Stock C64", notify=True)
    modal.apply_btn.invoke()
    modern_root.update_idletasks()

    assert app.hardware_target == HARDWARE_TARGET_STOCK
    assert app.btn_hw_target.cget("text") == "TARGET: STOCK C64"
    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert saved["hardware_target"] == HARDWARE_TARGET_STOCK

    # Stock C64 AI prompt enforces strict 64 KB / 1 MHz / no REU rules
    p_stock = build_c64_prompt("Write a starfield", language_mode="asm", hardware_target=app.hardware_target)
    assert "STRICT STOCK COMMODORE 64" in p_stock
    assert "Do NOT rely on REU" in p_stock

    # Header pill click toggles back to C64 Ultimate
    app.btn_hw_target.invoke()
    modern_root.update_idletasks()
    assert app.hardware_target == HARDWARE_TARGET_C64U
    assert app.btn_hw_target.cget("text") == "TARGET: C64U"

    # Fresh Studio instance restores saved Stock C64 target
    app.set_hardware_target(HARDWARE_TARGET_STOCK, persist=True)
    monkeypatch.delenv("C64U_TARGET_HARDWARE", raising=False)
    app2 = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()
    assert app2.hardware_target == HARDWARE_TARGET_STOCK
    assert app2.btn_hw_target.cget("text") == "TARGET: STOCK C64"


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_global_progress_bar_lifecycle_for_long_tasks(modern_root, isolated_settings):
    """Verify the ModernTtk progress bar appears during builds/long tasks, updates %, handles overlap, and hides cleanly."""
    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()

    # Hidden when idle
    assert app._progress_bar_frame is not None
    assert app._progress_widget is not None
    assert not app._progress_bar_frame.winfo_ismapped()

    # Start an indeterminate build task
    tok1 = app.start_progress("Building DODGEBALL 88...", mode="indeterminate")
    modern_root.update_idletasks()
    assert tok1 in app._progress_tasks
    assert app._progress_bar_frame.winfo_manager() == "pack"
    assert app._progress_widget.cget("mode") == "indeterminate"
    assert "Building DODGEBALL 88" in app._progress_label.cget("text")

    # Advance into determinate percentage progress
    app.update_progress(tok1, message="Game check: 300 frames...", value=80)
    modern_root.update_idletasks()
    assert app._progress_widget.cget("mode") == "determinate"
    assert float(app._progress_widget.cget("value")) == 80.0
    assert "Game check: 300 frames" in app._progress_label.cget("text")
    assert "80%" in app._progress_detail_lbl.cget("text")

    # Start an overlapping second task; finishing tok2 keeps tok1 visible
    tok2 = app.start_progress("Uploading via DMA...", mode="determinate", value=25, bootstyle="success")
    modern_root.update_idletasks()
    assert "Uploading via DMA" in app._progress_label.cget("text")

    app.finish_progress(tok2, success=True)
    modern_root.update_idletasks()
    assert tok1 in app._progress_tasks
    assert app._progress_bar_frame.winfo_manager() == "pack"
    assert "Game check: 300 frames" in app._progress_label.cget("text")

    # Finish final task -> bar stops and hides cleanly
    app.finish_progress(tok1, success=True)
    modern_root.update_idletasks()
    assert not app._progress_tasks
    assert app._progress_bar_frame.winfo_manager() == ""
    assert app._progress_widget.cget("mode") == "determinate"


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_editor_typing_fast_path_and_viewport_highlighting(modern_root, isolated_settings, tmp_path):
    """Ensure typing in large ASM files stays fast (local line highlight + incremental gutter + debounced sync)."""
    import time
    from types import SimpleNamespace

    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()

    # Load a large 2,500-line ASM buffer (> _LARGE_FILE_LINE_THRESHOLD)
    big_asm = tmp_path / "big_game.asm"
    lines = [f"lbl_{i:04d}:\n    lda #${i & 0xFF:02X}\n    sta $d020 ; row {i}" for i in range(850)]
    big_asm.write_text("\n".join(lines) + "\n", encoding="utf-8")
    app.load_project_file(big_asm)
    app.switch_tab("tab-asm")
    modern_root.update_idletasks()

    # Simulate live mainloop so typing uses the fast local-line + debounced path
    app._in_mainloop = True
    try:
        # 1. Navigation key (Down/Left/Shift) must be an instant no-op for highlighter/gutter
        app.asm_text.mark_set(tk.INSERT, "10.0")
        t0 = time.perf_counter()
        app._on_asm_changed(SimpleNamespace(keysym="Down"))
        nav_ms = (time.perf_counter() - t0) * 1000.0
        assert nav_ms < 25.0
        assert app._asm_highlight_after_id is None

        # 2. Editing keystroke highlights the current line immediately and schedules deferred refresh
        app.asm_text.insert("10.0", "    ldx #$42 ; fast\n")
        app.asm_text.mark_set(tk.INSERT, "10.12")
        t1 = time.perf_counter()
        app._on_asm_changed(SimpleNamespace(keysym="t"))
        type_ms = (time.perf_counter() - t1) * 1000.0
        assert type_ms < 50.0, f"Typing fast-path took {type_ms:.1f}ms (expected < 50ms)"
        assert app._asm_highlight_after_id is not None

        # Line 10 already received opcode/comment syntax tags immediately (no flash of unstyled text)
        assert "opcode" in app.asm_text.tag_names("10.4")
        assert "comment" in app.asm_text.tag_names("10.14")

        # 3. Gutter line count updated incrementally to match the new line count
        asm_total = int(app.asm_text.index("end-1c").split(".")[0])
        gutter_total = int(app.asm_gutter.index("end-1c").split(".")[0])
        assert gutter_total == asm_total

        # 4. Modified handler marks tab dirty immediately on the first edit, then debounces subsequent keystrokes
        tab = app._get_active_file_tab()
        assert tab is not None
        app.asm_text.edit_modified(True)
        app._on_asm_modified_event()
        assert tab.is_dirty is True
        assert app._modified_sync_after_id is None

        # Second keystroke while already dirty schedules debounced full-buffer sync instead of copying 300KB inline
        app.asm_text.insert("12.0", "    inx\n")
        app.asm_text.edit_modified(True)
        app._on_asm_modified_event()
        assert app._modified_sync_after_id is not None
        app._run_deferred_modified_sync()
        assert app._modified_sync_after_id is None
        assert "    inx" in tab.asm_content
    finally:
        app._in_mainloop = False
        for attr in ("_asm_highlight_after_id", "_py_highlight_after_id", "_modified_sync_after_id", "_asm_scroll_after_id"):
            aid = getattr(app, attr, None)
            if aid:
                try:
                    modern_root.after_cancel(aid)
                except Exception:
                    pass
                setattr(app, attr, None)


@pytest.mark.skipif(not HAS_MODERNTTK, reason="ModernTtk must be installed")
def test_editor_select_all_delete_and_language_switch_sample_clear(modern_root, isolated_settings):
    """Verify Select All + BackSpace/Delete and Clear Editor cleanly remove sample code after language switches."""
    app = C64StudioApp(root=modern_root, skip_boot=True, start_maximized=False)
    modern_root.update_idletasks()

    # Switch to BASIC V2 -> sample template populates py_text
    app._modern_lang_combo.set("BASIC V2", notify=True)
    modern_root.update_idletasks()
    assert app.file_mode == "basic"
    assert app.py_text.get("1.0", "end-1c").strip()

    # Select All + BackSpace handler removes all sample code cleanly
    assert app._on_editor_select_all(app.py_text) == "break"
    sel = app.py_text.tag_ranges("sel")
    assert sel and str(sel[0]) == "1.0"
    assert app._on_editor_delete_key(app.py_text, is_asm=False) == "break"
    modern_root.update_idletasks()
    assert app.py_text.get("1.0", "end-1c") == ""

    # Switch to ASM (6502) -> sample template populates asm_text, Clear Editor wipes it cleanly
    app._modern_lang_combo.set("ASM (6502)", notify=True)
    modern_root.update_idletasks()
    assert app.file_mode == "asm"
    assert app.asm_text.get("1.0", "end-1c").strip()
    app.action_clear_active_editor()
    modern_root.update_idletasks()
    assert app.asm_text.get("1.0", "end-1c") == ""








