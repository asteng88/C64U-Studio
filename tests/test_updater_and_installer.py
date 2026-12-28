"""Tests for single-source VERSION, cross-platform GitHub Releases auto-updater, UpdateDialog, and standalone installer."""
from __future__ import annotations

import hashlib
import io
import json
import tarfile
import threading
import tkinter as tk
import zipfile
from pathlib import Path
from unittest import mock

import pytest

import c64u_studio
import install_c64u_studio as installer
from c64u_studio.c64_studio import C64StudioApp
from c64u_studio.modern_ui import UI_MODE_MODERN
from c64u_studio.update_dialog import UpdateDialog
from c64u_studio.updater import (
    GITHUB_REPO,
    CheckStatus,
    ReleaseInfo,
    check_for_updates,
    cleanup_old_executable,
    download_update_asset,
    find_asset_sha256,
    find_platform_asset,
    is_allowed_download_url,
    is_newer_version,
    old_backup_path,
    parse_github_release,
    parse_version,
    replace_executable_in_place,
)
from c64u_studio.version import APP_VERSION, read_version, version_file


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


@pytest.fixture
def isolated_settings(tmp_path: Path, monkeypatch):
    cfg = tmp_path / "studio_settings.json"
    monkeypatch.setenv("C64U_STUDIO_SETTINGS", str(cfg))
    return cfg


def test_version_file_is_single_source_of_truth(tmp_path: Path) -> None:
    vf = version_file()
    assert vf.is_file()
    expected = vf.read_text(encoding="utf-8").strip()
    assert expected == APP_VERSION
    assert c64u_studio.__version__ == APP_VERSION

    custom = tmp_path / "VERSION"
    custom.write_text("1.4.2\n", encoding="utf-8")
    assert read_version(custom) == "1.4.2"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.2.3", (0, 2, 3)),
        ("v0.2.3", (0, 2, 3)),
        ("V1.10.2", (1, 10, 2)),
        ("v2.0.0-beta.1", (2, 0, 0, 1)),
        ("", (0,)),
    ],
)
def test_parse_version(raw: str, expected: tuple[int, ...]) -> None:
    assert parse_version(raw) == expected


@pytest.mark.parametrize(
    ("current", "candidate", "expected"),
    [
        ("0.2.3", "0.2.4", True),
        ("0.2.3", "v0.3.0", True),
        ("0.2.3", "1.0.0", True),
        ("0.2.3", "0.2.3", False),
        ("0.2.3", "v0.2.3", False),
        ("0.2.3", "0.2.2", False),
    ],
)
def test_is_newer_version(current: str, candidate: str, expected: bool) -> None:
    assert is_newer_version(current, candidate) is expected


def test_https_download_url_policy() -> None:
    assert is_allowed_download_url("https://github.com/asteng88/c64u-studio/releases/download/v0.3.0/C64U-Studio-linux.tar.gz")
    assert not is_allowed_download_url("http://github.com/asteng88/c64u-studio/releases/download/v0.3.0/C64U-Studio.exe")
    assert not is_allowed_download_url("https://")
    assert not is_allowed_download_url("https://bad host/file.zip")


def test_parse_github_release_picks_platform_assets_and_sha256() -> None:
    sha_win = "a" * 64
    sha_lin = "b" * 64
    sha_mac = "c" * 64
    payload = {
        "tag_name": "v0.3.0",
        "name": "C64U Studio v0.3.0",
        "body": "## Highlights\n- Cross-platform auto-updater",
        "html_url": f"https://github.com/{GITHUB_REPO}/releases/tag/v0.3.0",
        "assets": [
            {
                "name": "C64U-Studio-Installer-windows-x64.exe",
                "browser_download_url": "https://github.com/x/y/releases/download/v0.3.0/C64U-Studio-Installer-windows-x64.exe",
                "size": 10_000_000,
            },
            {
                "name": "C64U-Studio-v0.3.0-windows-x64.zip",
                "browser_download_url": "https://github.com/x/y/releases/download/v0.3.0/C64U-Studio-v0.3.0-windows-x64.zip",
                "size": 25_000_000,
                "digest": f"sha256:{sha_win}",
            },
            {
                "name": "C64U-Studio-v0.3.0-linux-x64.tar.gz",
                "browser_download_url": "https://github.com/x/y/releases/download/v0.3.0/C64U-Studio-v0.3.0-linux-x64.tar.gz",
                "size": 22_000_000,
                "digest": f"sha256:{sha_lin}",
            },
            {
                "name": "C64U-Studio-v0.3.0-macos-arm64.zip",
                "browser_download_url": "https://github.com/x/y/releases/download/v0.3.0/C64U-Studio-v0.3.0-macos-arm64.zip",
                "size": 24_000_000,
                "digest": f"sha256:{sha_mac}",
            },
        ],
    }
    raw = json.dumps(payload)

    win_info = parse_github_release(raw, current_version="0.2.3", platform_name="win32")
    assert win_info is not None and win_info.is_newer is True
    assert win_info.asset_name == "C64U-Studio-v0.3.0-windows-x64.zip"
    assert win_info.asset_sha256 == sha_win

    lin_info = parse_github_release(raw, current_version="0.2.3", platform_name="linux")
    assert lin_info is not None and lin_info.asset_name == "C64U-Studio-v0.3.0-linux-x64.tar.gz"
    assert lin_info.asset_sha256 == sha_lin

    mac_info = parse_github_release(raw, current_version="0.2.3", platform_name="darwin")
    assert mac_info is not None and mac_info.asset_name == "C64U-Studio-v0.3.0-macos-arm64.zip"
    assert mac_info.asset_sha256 == sha_mac

    assert find_platform_asset(payload["assets"], platform_name="linux")[0] == "C64U-Studio-v0.3.0-linux-x64.tar.gz"
    assert find_asset_sha256(payload["assets"], "C64U-Studio-v0.3.0-linux-x64.tar.gz") == sha_lin


class _FakeHTTPResponse(io.BytesIO):
    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        super().__init__(data)
        self.headers = headers or {"Content-Length": str(len(data))}

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def test_check_for_updates_and_verified_download(tmp_path: Path) -> None:
    newer_json = json.dumps({"tag_name": "v0.3.0", "name": "v0.3.0", "body": "New", "assets": []}).encode("utf-8")
    same_json = json.dumps({"tag_name": "v0.2.3", "name": "v0.2.3", "body": "Same", "assets": []}).encode("utf-8")

    with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(newer_json)):
        res = check_for_updates(current_version="0.2.3")
        assert res.status == CheckStatus.UPDATE_AVAILABLE
        assert res.latest_version == "0.3.0"

    with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(same_json)):
        res = check_for_updates(current_version="0.2.3")
        assert res.status == CheckStatus.UP_TO_DATE

    blob = b"ELF" + (b"C64UStudioPayload" * 512)
    good_sha = hashlib.sha256(blob).hexdigest()
    dest = tmp_path / "C64U-Studio"
    url = "https://github.com/asteng88/c64u-studio/releases/download/v0.3.0/C64U-Studio"

    progress: list[tuple[int, int]] = []
    with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(blob)):
        out = download_update_asset(
            url,
            dest,
            expected_size=len(blob),
            expected_sha256=good_sha,
            on_progress=lambda d, t: progress.append((d, t)),
        )
    assert out == dest and dest.read_bytes() == blob
    assert progress and progress[-1] == (len(blob), len(blob))

    # Reject bad SHA-256
    with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(blob)):
        with pytest.raises(RuntimeError, match="SHA-256"):
            download_update_asset(url, tmp_path / "bad_bin", expected_size=len(blob), expected_sha256="0" * 64)
    assert not (tmp_path / "bad_bin").exists()

    # Cancellation
    ev = threading.Event()
    ev.set()
    with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(blob)):
        with pytest.raises(RuntimeError, match="cancelled"):
            download_update_asset(url, tmp_path / "cancel_bin", cancel_event=ev)


def test_replace_executable_single_file_and_tar_bundle(tmp_path: Path) -> None:
    # 1. Single-file replacement + cleanup
    app_dir = tmp_path / "single"
    dl_dir = tmp_path / "dl"
    app_dir.mkdir()
    dl_dir.mkdir()
    cur_bin = app_dir / "C64U-Studio"
    new_bin = dl_dir / "C64U-Studio"
    cur_bin.write_bytes(b"OLD_0.2.3")
    new_bin.write_bytes(b"NEW_0.3.0")

    replaced = replace_executable_in_place(new_bin, current_exe=cur_bin, schedule_cleanup=False)
    assert replaced == cur_bin.resolve()
    assert cur_bin.read_bytes() == b"NEW_0.3.0"
    assert old_backup_path(cur_bin).read_bytes() == b"OLD_0.2.3"
    cleanup_old_executable(cur_bin)
    assert not old_backup_path(cur_bin).exists()

    # 2. Archive (.tar.gz) onedir bundle replacement
    bundle_dir = tmp_path / "bundle" / "C64U-Studio"
    bundle_dir.mkdir(parents=True)
    bundle_bin = bundle_dir / "C64U-Studio"
    bundle_bin.write_bytes(b"OLD_BUNDLE")
    (bundle_dir / "VERSION").write_text("0.2.3\n", encoding="utf-8")

    tar_path = dl_dir / "C64U-Studio-v0.3.0-linux-x64.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        for name, data in (("C64U-Studio/C64U-Studio", b"NEW_BUNDLE"), ("C64U-Studio/VERSION", b"0.3.0\n")):
            ti = tarfile.TarInfo(name=name)
            ti.size = len(data)
            ti.mode = 0o755
            tf.addfile(ti, io.BytesIO(data))

    replaced2 = replace_executable_in_place(tar_path, current_exe=bundle_bin, schedule_cleanup=False)
    assert replaced2 == bundle_bin.resolve()
    assert bundle_bin.read_bytes() == b"NEW_BUNDLE"
    assert (bundle_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.3.0"
    cleanup_old_executable(bundle_dir)
    assert not old_backup_path(bundle_dir).exists()


def test_update_dialog_and_help_menu_integration(tk_root, isolated_settings) -> None:
    app = C64StudioApp(root=tk_root, skip_boot=True, start_maximized=False)
    tk_root.update_idletasks()
    assert "btn-check-updates" in app.menu_columns["help"]

    rel_json = json.dumps({
        "tag_name": "v0.9.0",
        "name": "C64U Studio v0.9.0",
        "body": "## What's New\n- Direct GitHub auto-updater",
        "html_url": f"https://github.com/{GITHUB_REPO}/releases/tag/v0.9.0",
        "assets": [],
    }).encode("utf-8")

    # Modern Mode
    with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(rel_json)):
        app.action_check_for_updates(user_initiated=True)
    upd = getattr(app, "_last_update_dialog", None)
    assert isinstance(upd, UpdateDialog) and upd.dlg is not None
    assert "0.9.0" in upd.dlg.title()
    upd._skip_version()
    assert app.skipped_update_version == "0.9.0"
    saved = json.loads(isolated_settings.read_text(encoding="utf-8"))
    assert saved["skipped_update_version"] == "0.9.0"

    # Explicit UpdateDialog instantiation check
    rel = ReleaseInfo(
        tag_name="v0.9.1",
        version="0.9.1",
        name="C64U Studio v0.9.1",
        body="Modern update dialog test",
        html_url=f"https://github.com/{GITHUB_REPO}/releases/tag/v0.9.1",
        asset_name=None,
        asset_url=None,
        asset_size=0,
        asset_sha256=None,
        is_newer=True,
    )
    upd2 = UpdateDialog(app, rel)
    d = upd2.show_tk()
    assert int(d.cget("highlightthickness")) == 0
    d.destroy()
    tk_root.update_idletasks()


def test_standalone_installer_platform_planning_and_dry_run(tmp_path: Path) -> None:
    fedora = installer.PlatformInfo(os_name="linux", arch="x64", distro_id="fedora", pkg_manager="dnf")
    fed_cmds = installer.prerequisite_commands(fedora)
    assert fed_cmds and "python3-tkinter" in fed_cmds[0] and "wl-clipboard" in fed_cmds[0]

    ubuntu = installer.PlatformInfo(os_name="linux", arch="x64", distro_id="ubuntu", pkg_manager="apt")
    ub_cmds = installer.prerequisite_commands(ubuntu)
    assert any("python3-tk" in c for c in ub_cmds)

    macos = installer.PlatformInfo(os_name="macos", arch="arm64", distro_id="macos", pkg_manager="brew")
    mac_cmds = installer.prerequisite_commands(macos)
    assert mac_cmds and "brew" in mac_cmds[0] and "openjdk" in mac_cmds[0]

    # Dry-run CLI exits cleanly with zero side effects
    rc = installer.main(["--dry-run", "--yes", "--install-dir", str(tmp_path / "inst")])
    assert rc == 0
    assert not (tmp_path / "inst").exists()

    # Archive extraction flattening test
    zpath = tmp_path / "release.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("C64U-Studio/VERSION", "0.3.0\n")
        zf.writestr("C64U-Studio/C64U-Studio", "BIN")
    out_dir = tmp_path / "extracted"
    installer.extract_archive_flattened(zpath, out_dir)
    assert (out_dir / "VERSION").read_text(encoding="utf-8").strip() == "0.3.0"
    assert (out_dir / "C64U-Studio").read_text(encoding="utf-8") == "BIN"


def test_vendored_modernttk_is_bundled_and_importable(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    import build_exe
    from c64u_studio import modern_ui
    from c64u_studio._vendor import modernttk as vendored_mtk

    assert getattr(vendored_mtk, "__version__", "")
    assert len(vendored_mtk.AVAILABLE_ICONS) >= 700
    assert build_exe.VENDOR_MODERNTTK_ATLAS.is_file()

    # Frozen builds must resolve directly to the bundled vendored copy
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    loaded = modern_ui._import_modernttk()
    assert loaded is vendored_mtk

    # PyInstaller config must include Pillow's Tk bridge hidden imports + vendored ModernTtk
    assert "PIL._tkinter_finder" in build_exe.HIDDEN_IMPORTS
    assert "PIL._imagingtk" in build_exe.HIDDEN_IMPORTS
    assert "c64u_studio._vendor.modernttk" in build_exe.HIDDEN_IMPORTS

    # pyproject.toml must not require an unpublished PyPI modernttk package
    pyproject = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert '"modernttk' not in pyproject
    assert "_vendor/modernttk/_icon_atlas.bin" in pyproject


def test_installer_uses_bundled_modernttk_or_github_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plat = installer.PlatformInfo(os_name="linux", arch="x64", distro_id="fedora", pkg_manager="dnf")

    def _run_case(include_vendor: bool) -> list[list[str]]:
        dest = tmp_path / ("with_vendor" if include_vendor else "legacy_no_vendor")
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("c64u-studio-main/pyproject.toml", "[project]\nname='c64u-studio'\nversion='0.2.3'\n")
            zf.writestr("c64u-studio-main/src/c64u_studio/__init__.py", "__version__ = '0.2.3'\n")
            if include_vendor:
                zf.writestr(
                    "c64u-studio-main/src/c64u_studio/_vendor/modernttk/__init__.py",
                    "__version__ = '0.2.0'\n",
                )
        zip_bytes = zip_buf.getvalue()

        def _fake_download(url: str, target: Path, **_kw):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zip_bytes)
            return target

        ran_cmds: list[list[str]] = []

        def _fake_run(cmd, **_kw):
            ran_cmds.append([str(c) for c in cmd])
            return mock.Mock(returncode=0)

        monkeypatch.setattr(installer, "fetch_latest_release", lambda: None)
        monkeypatch.setattr(installer, "download_verified", _fake_download)
        monkeypatch.setattr(installer.subprocess, "run", _fake_run)

        installer.install_c64u_studio(dest, plat, from_source=True)
        return ran_cmds

    cmds_bundled = _run_case(include_vendor=True)
    assert not any("modernttk" in " ".join(c).lower() for c in cmds_bundled)

    cmds_legacy = _run_case(include_vendor=False)
    assert any(installer.MODERNTTK_GITHUB_ZIP_URL in c for c in cmds_legacy)
    assert not any("modernttk>=0.2.0" in " ".join(c) for c in cmds_legacy)


def test_installer_existing_directory_and_overwrite_prompts(tmp_path: Path) -> None:
    target = tmp_path / "existing_app"
    target.mkdir()
    (target / "keep_or_replace.txt").write_text("OLD", encoding="utf-8")
    (target / "sub").mkdir()
    (target / "sub" / "nested.txt").write_text("OLD_NESTED", encoding="utf-8")

    # Build zip with overlapping + new files
    zpath = tmp_path / "pkg.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("C64U-Studio/keep_or_replace.txt", "NEW")
        zf.writestr("C64U-Studio/sub/nested.txt", "NEW_NESTED")
        zf.writestr("C64U-Studio/brand_new.txt", "ADDED")

    # 1. Ask per file: skip first, overwrite second
    asked: list[str] = []
    answers = iter(["skip", "overwrite"])
    ctx1 = installer.InstallContext(
        overwrite_mode="ask",
        ask_overwrite_file=lambda p, _is_dir, _r: (asked.append(p.name) or next(answers)),
    )
    installer.extract_archive_flattened(zpath, target, ctx=ctx1)
    assert asked == ["keep_or_replace.txt", "nested.txt"]
    assert (target / "keep_or_replace.txt").read_text(encoding="utf-8") == "OLD"
    assert (target / "sub" / "nested.txt").read_text(encoding="utf-8") == "NEW_NESTED"
    assert (target / "brand_new.txt").read_text(encoding="utf-8") == "ADDED"

    # 2. prepare_install_directory asks upfront on non-empty dir; "overwrite_all" overwrites without re-asking
    dir_asked: list[Path] = []
    file_asked: list[Path] = []
    ctx2 = installer.InstallContext(
        overwrite_mode="ask",
        ask_existing_dir=lambda d: (dir_asked.append(d) or "overwrite_all"),
        ask_overwrite_file=lambda p, _d, _r: (file_asked.append(p) or "overwrite"),
    )
    installer.prepare_install_directory(target, ctx2)
    installer.extract_archive_flattened(zpath, target, ctx=ctx2)
    assert dir_asked == [target]
    assert file_asked == []
    assert (target / "keep_or_replace.txt").read_text(encoding="utf-8") == "NEW"

    # 3. Cancel raises InstallCancelled cleanly
    ctx_cancel = installer.InstallContext(
        overwrite_mode="ask",
        ask_existing_dir=lambda _d: "cancel",
    )
    with pytest.raises(installer.InstallCancelled):
        installer.prepare_install_directory(target, ctx_cancel)

    # 4. File vs directory collisions handled without FileExistsError / IsADirectoryError
    coll = tmp_path / "collisions"
    coll.mkdir()
    (coll / "dir_was_file").write_text("BLOCKER", encoding="utf-8")
    (coll / "file_was_dir").mkdir()
    (coll / "file_was_dir" / "inner.txt").write_text("X", encoding="utf-8")
    ctx_coll = installer.InstallContext(overwrite_mode="overwrite_all")
    assert installer.ensure_directory(coll / "dir_was_file" / "child", ctx_coll) is True
    assert (coll / "dir_was_file" / "child").is_dir()
    assert installer.safe_write_bytes(coll / "file_was_dir", b"NOW_A_FILE", ctx=ctx_coll) is True
    assert (coll / "file_was_dir").read_bytes() == b"NOW_A_FILE"

    # 5. Tarball whose top-level directory entry has no trailing slash and matches executable name
    tpath = tmp_path / "linux_bundle.tar.gz"
    with tarfile.open(tpath, "w:gz") as tf:
        top_dir_info = tarfile.TarInfo(name="C64U-Studio")
        top_dir_info.type = tarfile.DIRTYPE
        tf.addfile(top_dir_info)
        exe_data = b"ELF_BINARY"
        exe_info = tarfile.TarInfo(name="C64U-Studio/C64U-Studio")
        exe_info.size = len(exe_data)
        exe_info.mode = 0o755
        tf.addfile(exe_info, io.BytesIO(exe_data))
    tar_out = tmp_path / "tar_flat"
    tar_asked: list[Path] = []
    ctx_tar = installer.InstallContext(
        overwrite_mode="ask",
        ask_overwrite_file=lambda p, _d, _r: (tar_asked.append(p) or "cancel"),
    )
    installer.extract_archive_flattened(tpath, tar_out, ctx=ctx_tar)
    assert tar_asked == []
    assert (tar_out / "C64U-Studio").is_file()
    assert (tar_out / "C64U-Studio").read_bytes() == b"ELF_BINARY"


def test_installer_gui_initializes_and_warns_on_existing_dir(tmp_path: Path) -> None:
    if not installer.can_launch_gui():
        pytest.skip("GUI display unavailable")

    plat = installer.PlatformInfo(os_name="linux", arch="x64", distro_id="fedora", pkg_manager="dnf")
    new_dir = tmp_path / "fresh_install"
    gui = installer.InstallerGUI(plat, new_dir)
    try:
        gui.root.update()
        # Verify Install & Close buttons are actually visible inside the window bounds (never pushed off-screen!)
        root_h = gui.root.winfo_height()
        root_y = gui.root.winfo_rooty()
        for btn in (gui.btn_install, gui.btn_close):
            assert btn.winfo_height() >= 20
            btn_bottom = (btn.winfo_rooty() - root_y) + btn.winfo_height()
            assert 0 < btn_bottom <= root_h, f"{btn.cget('text')} clipped: bottom={btn_bottom}, root_h={root_h}"

        assert "new folder" in gui.var_dir_hint.get().lower()

        existing = tmp_path / "already_here"
        existing.mkdir()
        (existing / "VERSION").write_text("0.2.3\n", encoding="utf-8")
        gui.var_dir.set(str(existing))
        gui.root.update_idletasks()
        hint = gui.var_dir_hint.get().lower()
        assert "already exists" in hint and "asked" in hint
        assert gui._header_icon_photo is not None
        assert gui.var_desktop_shortcut.get() is True
    finally:
        gui.root.destroy()


def test_installer_desktop_shortcut_respects_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inst_dir = tmp_path / "app"
    inst_dir.mkdir()
    (inst_dir / "C64U-Studio").write_bytes(b"ELF")
    desk_dir = tmp_path / "Desktop"
    plat = installer.PlatformInfo(os_name="linux", arch="x64", distro_id="fedora", pkg_manager="dnf")
    monkeypatch.setattr(installer, "_user_desktop_dir", lambda _p: desk_dir)
    monkeypatch.setattr(installer.shutil, "which", lambda _cmd: None)

    ctx = installer.InstallContext(overwrite_mode="overwrite_all")
    installer.create_os_shortcuts(inst_dir, plat, create_menu=False, create_desktop=True, ctx=ctx)
    desk_file = desk_dir / "C64U-Studio.desktop"
    assert desk_file.is_file()
    assert "Name=C64U Studio" in desk_file.read_text(encoding="utf-8")

    desk_file.unlink()
    installer.create_os_shortcuts(inst_dir, plat, create_menu=False, create_desktop=False, ctx=ctx)
    assert not desk_file.exists()


def test_high_res_icons_and_bounded_linux_make_jobs() -> None:
    import build_exe
    import setup_studio

    assert build_exe.STUDIO_ICO.is_file() and build_exe.STUDIO_ICO.name == "C64U Studio.ico"
    assert build_exe.SETUP_ICO.is_file() and build_exe.SETUP_ICO.name == "C64U_Studio_Setup.ico"
    assert build_exe.STUDIO_ICNS.is_file() and build_exe.STUDIO_ICNS.name == "C64U Studio.icns"
    assert build_exe.SETUP_ICNS.is_file() and build_exe.SETUP_ICNS.name == "C64U_Studio_Setup.icns"
    assert (build_exe.ASSETS_DIR / "setup_icon.png").is_file()
    assert (build_exe.ASSETS_DIR / "setup_icon_48.png").is_file()
    assert (build_exe.ASSETS_DIR / "app_icon_master.png").is_file()

    assert 1 <= installer._safe_make_jobs() <= 4
    assert 1 <= setup_studio._safe_make_jobs() <= 4


def test_installer_registration_detection_and_full_uninstall_linux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    desk_dir = fake_home / "Desktop"
    monkeypatch.setattr(installer.Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake_home / ".config"))
    monkeypatch.setattr(installer, "_user_desktop_dir", lambda _p: desk_dir)
    monkeypatch.setattr(installer.shutil, "which", lambda _cmd: None)

    plat = installer.PlatformInfo(os_name="linux", arch="x64", distro_id="fedora", pkg_manager="dnf")
    inst_dir = tmp_path / "custom_c64u"
    inst_dir.mkdir()
    (inst_dir / "C64U-Studio").write_bytes(b"ELF_STUDIO")
    (inst_dir / "VERSION").write_text("0.3.1\n", encoding="utf-8")

    font_dir = fake_home / ".local" / "share" / "fonts" / "c64u-studio"
    font_dir.mkdir(parents=True)
    (font_dir / "PetMe64.ttf").write_bytes(b"TTF")
    settings_path = fake_home / ".config" / "c64u-studio" / "studio_settings.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text('{"c64u_host": "172.16.2.64"}\n', encoding="utf-8")

    ctx = installer.InstallContext(overwrite_mode="overwrite_all", assume_yes=True)
    uninst_path = installer.install_uninstaller_copy(inst_dir, plat, ctx=ctx)
    assert uninst_path is not None and uninst_path.is_file()

    shortcuts = installer.create_os_shortcuts(
        inst_dir,
        plat,
        create_menu=True,
        create_desktop=True,
        uninstaller_path=uninst_path,
        ctx=ctx,
    )
    assert any(p.name == "c64u-studio.desktop" for p in shortcuts)
    assert any(p.name == "c64u-studio-uninstall.desktop" for p in shortcuts)
    assert any(p.name == "C64U-Studio.desktop" for p in shortcuts)
    assert "Actions=Uninstall;" in (fake_home / ".local" / "share" / "applications" / "c64u-studio.desktop").read_text(
        encoding="utf-8"
    )

    mf = installer.register_installation(inst_dir, plat, uninstaller_path=uninst_path, shortcuts=shortcuts, ctx=ctx)
    assert mf is not None and mf.is_file()
    assert (inst_dir / installer.INSTALL_MANIFEST_FILENAME).is_file()

    detected = installer.detect_existing_installation(plat)
    assert detected is not None
    assert detected.install_dir.resolve() == inst_dir.resolve()
    assert detected.version == "0.3.1"
    assert detected.source == "manifest"

    assert not installer._is_safe_uninstall_dir(fake_home)
    with pytest.raises(RuntimeError, match="Refusing to delete protected"):
        installer.uninstall_c64u_studio(fake_home, plat, ctx=ctx)

    assert installer.uninstall_c64u_studio(inst_dir, plat, info=detected, purge_settings=False, ctx=ctx) is True
    assert not inst_dir.exists()
    assert not mf.exists()
    assert not font_dir.exists()
    assert not (fake_home / ".local" / "share" / "applications" / "c64u-studio.desktop").exists()
    assert not (fake_home / ".local" / "share" / "applications" / "c64u-studio-uninstall.desktop").exists()
    assert not (desk_dir / "C64U-Studio.desktop").exists()
    assert settings_path.is_file()
    assert installer.detect_existing_installation(plat) is None


def test_installer_windows_registry_detection_and_gui_update_vs_uninstall(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not installer.can_launch_gui():
        pytest.skip("GUI display unavailable")

    plat_win = installer.PlatformInfo(os_name="windows", arch="x64", distro_id="windows", pkg_manager="winget")
    inst_dir = tmp_path / "C64U-Studio"
    inst_dir.mkdir()
    (inst_dir / "C64U-Studio.exe").write_bytes(b"MZ")
    (inst_dir / "VERSION").write_text("0.3.0\n", encoding="utf-8")

    monkeypatch.setattr(
        installer,
        "_read_windows_uninstall_registry",
        lambda: {"DisplayName": "C64U Studio", "DisplayVersion": "0.3.0", "InstallLocation": str(inst_dir)},
    )
    monkeypatch.setattr(installer, "user_install_manifest_path", lambda _p: tmp_path / "manifest.json")

    detected = installer.detect_existing_installation(plat_win)
    assert detected is not None
    assert detected.source == "registry"
    assert detected.version == "0.3.0"
    assert detected.install_dir.resolve() == inst_dir.resolve()

    gui = installer.InstallerGUI(plat_win, inst_dir, existing_install=detected)
    try:
        gui.root.update()
        assert gui.var_action.get() == "update"
        assert "update" in gui.btn_install.cget("text").lower()
        assert str(gui.btn_uninstall.cget("state")) == "normal"
        assert gui.existing_card.winfo_ismapped()

        gui.var_action.set("uninstall")
        gui._sync_action_ui()
        gui.root.update()
        assert "uninstall" in gui.btn_install.cget("text").lower()
        assert gui.cb_purge_settings.winfo_ismapped()

        root_h = gui.root.winfo_height()
        root_y = gui.root.winfo_rooty()
        for btn in (gui.btn_install, gui.btn_uninstall, gui.btn_close):
            btn_bottom = (btn.winfo_rooty() - root_y) + btn.winfo_height()
            assert 0 < btn_bottom <= root_h
    finally:
        gui.root.destroy()


def test_studio_completion_popup_on_save_build_and_ai_finish(
    tk_root, isolated_settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from c64u_studio.agy_cli import AgyPromptResult, AgyStatus

    app = C64StudioApp(root=tk_root, skip_boot=True, start_maximized=False)
    tk_root.update_idletasks()

    dlg = app.show_completion_popup("Build Complete", "demo.prg built (128 bytes).", detail="demo.prg", force_show=True)
    assert dlg is not None and dlg.winfo_exists()
    ok_btn = getattr(dlg, "_ok_button", None)
    assert ok_btn is not None and ok_btn.cget("text") == "OK"
    ok_btn.invoke()
    tk_root.update_idletasks()
    assert not dlg.winfo_exists()

    bas_file = tmp_path / "hello.bas"
    bas_file.write_text('10 PRINT "HI"\n', encoding="utf-8")
    app.load_project_file(bas_file)
    app.py_text.insert("end", '20 GOTO 10\n')
    app._last_completion_popup = None
    assert app.action_save_file() is True
    assert app._last_completion_popup is not None
    assert app._last_completion_popup[0] == "Save Complete"
    assert "hello.bas" in app._last_completion_popup[1]

    app._last_completion_popup = None
    app.action_build(_skip_save_prompt=True)
    assert app._last_completion_popup is not None
    assert app._last_completion_popup[0] == "Build Complete"
    assert "hello.prg" in app._last_completion_popup[1]

    monkeypatch.setattr(
        app.agy,
        "detect_cli",
        lambda *_a, **_kw: AgyStatus(installed=True, binary_path=Path("agy"), version="1.0.0", provider="agy"),
    )
    monkeypatch.setattr(
        app.agy,
        "run_prompt",
        lambda *_a, **_kw: AgyPromptResult(
            success=True,
            response_text="All done!",
            stderr="",
            return_code=0,
            command=["agy"],
            code_blocks=[],
            touched_files=[],
        ),
    )
    app._last_completion_popup = None
    app.action_send_agy_prompt(prompt_override="Explain line 10")
    assert app._last_completion_popup is not None
    assert app._last_completion_popup[0] == "AI Finished"


def test_macos_app_bundle_env_installer_and_ci_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify macOS .app bundle root resolution, non-flattening .app zip extraction, asset selection, and 3-OS CI workflow."""
    import sys as _sys
    import zipfile as _zf
    from c64u_studio import env as c64_env

    # 1. Frozen macOS .app bundle resolves Contents/Resources for tools & KickAss.jar
    app_bundle = tmp_path / "C64U-Studio.app"
    exe_path = app_bundle / "Contents" / "MacOS" / "C64U-Studio"
    res_tools = app_bundle / "Contents" / "Resources" / "tools" / "kickassembler"
    exe_path.parent.mkdir(parents=True)
    res_tools.mkdir(parents=True)
    exe_path.write_bytes(b"MACHO")
    jar_path = res_tools / "KickAss.jar"
    jar_path.write_bytes(b"PK\x03\x04")

    monkeypatch.setattr(_sys, "frozen", True, raising=False)
    monkeypatch.setattr(_sys, "platform", "darwin")
    monkeypatch.setattr(_sys, "executable", str(exe_path))
    monkeypatch.delenv("KICKASS_JAR", raising=False)

    assert c64_env.get_app_root().resolve() == (app_bundle / "Contents" / "Resources").resolve()
    assert c64_env.find_default_kickass_jar() == jar_path.resolve()

    # 2. select_release_asset prefers arch-matched macOS .zip over .dmg
    mac_arm = installer.PlatformInfo(os_name="macos", arch="arm64", distro_id="macos", pkg_manager="brew")
    assets = [
        {"name": "C64U-Studio-v0.3.4-macos-arm64.dmg", "browser_download_url": "https://example.com/a.dmg", "size": 100},
        {"name": "C64U-Studio-v0.3.4-macos-x64.zip", "browser_download_url": "https://example.com/x64.zip", "size": 100},
        {"name": "C64U-Studio-v0.3.4-macos-arm64.zip", "browser_download_url": "https://example.com/arm64.zip", "size": 100},
        {"name": "C64U-Studio-Installer-v0.3.4-macos-arm64.zip", "browser_download_url": "https://example.com/inst.zip", "size": 50},
    ]
    picked_name, picked_url, _, _ = installer.select_release_asset(assets, mac_arm)
    assert picked_name == "C64U-Studio-v0.3.4-macos-arm64.zip"
    assert picked_url == "https://example.com/arm64.zip"

    # 3. extract_archive_flattened preserves `C64U-Studio.app/` instead of stripping the `.app` root!
    mac_zip = tmp_path / "C64U-Studio-v0.3.4-macos-arm64.zip"
    with _zf.ZipFile(mac_zip, "w") as zf:
        zf.writestr("C64U-Studio.app/Contents/Info.plist", "<plist/>")
        zf.writestr("C64U-Studio.app/Contents/MacOS/C64U-Studio", b"BIN")
    out_dir = tmp_path / "mac_install"
    installer.extract_archive_flattened(mac_zip, out_dir, ctx=installer.InstallContext(overwrite_mode="overwrite_all"))
    assert (out_dir / "C64U-Studio.app" / "Contents" / "Info.plist").is_file()
    assert not (out_dir / "Contents").exists()

    # 4. Verify 3-OS GitHub Actions workflow exists and covers Windows, Linux, and macOS
    wf_path = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml"
    assert wf_path.is_file()
    wf_txt = wf_path.read_text(encoding="utf-8")
    for required in ("windows-latest", "ubuntu-latest", "macos-latest", "build_exe.py", "--package-release", "SHA256SUMS.txt", "--with certifi"):
        assert required in wf_txt


def test_ssl_context_discovery_for_frozen_macos_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify installer & updater build verified TLS contexts from bundled cacert.pem, SSL_CERT_FILE, or macOS Keychain."""
    import ssl as _ssl
    import sys as _sys

    import build_exe
    from c64u_studio import updater as upd_mod

    # Locate a real PEM bundle on disk (certifi if installed, else create a fake context check)
    cert_bundle = build_exe._find_certifi_ca_bundle()

    # 1. Explicit SSL_CERT_FILE override is honored by both installer and updater
    monkeypatch.setattr(installer, "_SSL_CONTEXT_CACHE", None)
    monkeypatch.setattr(upd_mod, "_SSL_CTX_CACHE", None)
    seen_cafile: list[str] = []
    real_create = _ssl.create_default_context

    def _spy_create(*args, **kwargs):
        if kwargs.get("cafile"):
            seen_cafile.append(str(kwargs["cafile"]))
            return real_create()
        return real_create(*args, **kwargs)

    fake_pem = tmp_path / "custom_ca.pem"
    fake_pem.write_text("-----BEGIN CERTIFICATE-----\n" + ("A" * 1200) + "\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setenv("SSL_CERT_FILE", str(fake_pem))
    monkeypatch.setattr(_ssl, "create_default_context", _spy_create)

    ctx_inst = installer.build_ssl_context()
    ctx_upd = upd_mod._build_ssl_context()
    assert isinstance(ctx_inst, _ssl.SSLContext) and ctx_inst.verify_mode == _ssl.CERT_REQUIRED
    assert isinstance(ctx_upd, _ssl.SSLContext) and ctx_upd.verify_mode == _ssl.CERT_REQUIRED
    assert seen_cafile == [str(fake_pem), str(fake_pem)]

    # 2. Frozen PyInstaller _MEIPASS/assets/cacert.pem is preferred when SSL_CERT_FILE is unset
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.setattr(installer, "_SSL_CONTEXT_CACHE", None)
    monkeypatch.setattr(upd_mod, "_SSL_CTX_CACHE", None)
    seen_cafile.clear()
    meipass_dir = tmp_path / "meipass"
    bundled_ca = meipass_dir / "assets" / "cacert.pem"
    bundled_ca.parent.mkdir(parents=True)
    if cert_bundle is not None:
        bundled_ca.write_bytes(cert_bundle.read_bytes())
    else:
        bundled_ca.write_text("-----BEGIN CERTIFICATE-----\n" + ("B" * 1500) + "\n-----END CERTIFICATE-----\n", encoding="utf-8")
    monkeypatch.setattr(_sys, "_MEIPASS", str(meipass_dir), raising=False)

    ctx_inst2 = installer.build_ssl_context()
    ctx_upd2 = upd_mod._build_ssl_context()
    assert ctx_inst2.verify_mode == _ssl.CERT_REQUIRED
    assert ctx_upd2.verify_mode == _ssl.CERT_REQUIRED
    assert seen_cafile == [str(bundled_ca), str(bundled_ca)]

    # 3. macOS SystemRootCertificates.keychain fallback loads certificates via `security find-certificate`
    monkeypatch.setattr(installer, "_SSL_CONTEXT_CACHE", None)
    monkeypatch.setattr(upd_mod, "_SSL_CTX_CACHE", None)
    monkeypatch.setattr(_sys, "_MEIPASS", str(tmp_path / "empty_meipass"), raising=False)
    monkeypatch.setattr(_sys, "platform", "darwin")
    monkeypatch.setattr(installer.shutil, "which", lambda cmd: "/usr/bin/security" if cmd == "security" else None)
    monkeypatch.setattr(upd_mod.shutil, "which", lambda cmd: "/usr/bin/security" if cmd == "security" else None)

    loaded_cadata: list[str] = []

    class _DummyCtx:
        verify_mode = _ssl.CERT_REQUIRED

        def load_verify_locations(self, *, cafile=None, capath=None, cadata=None):
            if cadata:
                loaded_cadata.append(str(cadata))

    monkeypatch.setattr(_ssl, "create_default_context", lambda *a, **kw: _DummyCtx())
    fake_proc = mock.Mock(returncode=0, stdout="-----BEGIN CERTIFICATE-----\nKEYCHAIN\n-----END CERTIFICATE-----\n")
    monkeypatch.setattr(installer.subprocess, "run", lambda *a, **kw: fake_proc)
    monkeypatch.setattr(upd_mod.subprocess, "run", lambda *a, **kw: fake_proc)

    # Hide local certifi & unix system paths so the macOS Keychain fallback is exercised deterministically
    orig_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: False if "cert" in str(self).lower() or "ca-" in str(self).lower() else orig_is_file(self))

    ctx_mac_inst = installer.build_ssl_context()
    ctx_mac_upd = upd_mod._build_ssl_context()
    assert ctx_mac_inst.verify_mode == _ssl.CERT_REQUIRED
    assert ctx_mac_upd.verify_mode == _ssl.CERT_REQUIRED
    assert len(loaded_cadata) == 2 and all("KEYCHAIN" in pem for pem in loaded_cadata)

    # Restore clean cache
    monkeypatch.setattr(installer, "_SSL_CONTEXT_CACHE", None)
    monkeypatch.setattr(upd_mod, "_SSL_CTX_CACHE", None)


def test_installer_buttons_use_cross_platform_high_contrast_labels(tmp_path: Path) -> None:
    """Verify installer buttons avoid macOS Aqua tk.Button white-on-white bug and maintain strong contrast."""

    def _rel_luminance(hex_color: str) -> float:
        h = hex_color.lstrip("#")
        vals = []
        for i in (0, 2, 4):
            c = int(h[i : i + 2], 16) / 255.0
            vals.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]

    def _contrast(fg_hex: str, bg_hex: str) -> float:
        l1, l2 = _rel_luminance(fg_hex), _rel_luminance(bg_hex)
        hi, lo = max(l1, l2), min(l1, l2)
        return (hi + 0.05) / (lo + 0.05)

    plat = installer.PlatformInfo(os_name="macos", arch="arm64", distro_id="macos", pkg_manager="brew")
    gui = installer.InstallerGUI(plat, tmp_path / "inst")
    try:
        gui.root.withdraw()
        gui.root.update_idletasks()
        for btn in (gui.btn_browse, gui.btn_install, gui.btn_uninstall, gui.btn_launch, gui.btn_close):
            # Must be Label-backed (never tk.Button, which ignores bg on macOS Aqua Dark Mode)
            assert isinstance(btn, tk.Label)
            assert not isinstance(btn, tk.Button)
            bg = str(btn.cget("bg"))
            fg = str(btn.cget("fg"))
            ratio = _contrast(fg, bg)
            if btn.cget("state") == "normal":
                assert ratio >= 4.5, f"Button {btn.cget('text')!r} contrast {ratio:.2f} too low ({fg} on {bg})"
            else:
                assert ratio >= 3.0, f"Disabled button {btn.cget('text')!r} contrast {ratio:.2f} too low ({fg} on {bg})"

        # Dynamic state & invoke behavior
        clicked: list[str] = []
        test_btn = gui._make_button(gui.root, text="Test", command=lambda: clicked.append("ok"), bg=gui.ACCENT, fg="#FFFFFF")
        test_btn.invoke()
        assert clicked == ["ok"]
        test_btn.configure(state="disabled")
        assert test_btn.cget("state") == "disabled"
        test_btn.invoke()
        assert clicked == ["ok"]  # disabled button ignores invoke
        test_btn.configure(state="normal", bg=gui.DANGER)
        assert test_btn.cget("bg").upper() == gui.DANGER.upper()
        test_btn.invoke()
        assert clicked == ["ok", "ok"]
    finally:
        try:
            gui.root.destroy()
        except Exception:
            pass


def test_macos_agy_auto_install_env_sanitization_and_terminal_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify macOS .app agy auto-install fallback, clean env, and .command Terminal auth launcher."""
    from c64u_studio import agy_cli
    from c64u_studio.agy_cli import AgyCliConnector, AgyStatus

    fake_home = tmp_path / "Users" / "c64dev"
    fake_home.mkdir(parents=True)
    ws_with_spaces = tmp_path / "My C64 Projects" / "dodgeball 88"
    ws_with_spaces.mkdir(parents=True)
    fake_agy = fake_home / ".local" / "bin" / "agy"
    fake_agy.parent.mkdir(parents=True)
    fake_agy.write_text("#!/bin/sh\necho 'agy 1.7.0'\n", encoding="utf-8")

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(agy_cli.platform, "system", lambda: "Darwin")

    # 1. _clean_subprocess_env strips PyInstaller DYLD/PYTHON overrides and enriches Finder PATH
    monkeypatch.setenv("DYLD_LIBRARY_PATH", "/Applications/C64U-Studio.app/Contents/Frameworks")
    monkeypatch.setenv("PYTHONHOME", "/Applications/C64U-Studio.app/Contents/Resources")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    clean = AgyCliConnector._clean_subprocess_env()
    assert "DYLD_LIBRARY_PATH" not in clean
    assert "PYTHONHOME" not in clean
    assert str(fake_home / ".local" / "bin") in clean["PATH"]
    assert "/opt/homebrew/bin" in clean["PATH"]
    assert "/usr/local/bin" in clean["PATH"]

    conn = AgyCliConnector(agy_bin=str(fake_agy), workspace_dir=ws_with_spaces)

    # 2. macOS launch_interactive_terminal(auth_mode=True) writes .command script and runs `open -a Terminal`
    run_calls: list[list[str]] = []

    def _fake_open_ok(cmd, **_kw):
        run_calls.append([str(c) for c in cmd])
        return mock.Mock(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(agy_cli.subprocess, "run", _fake_open_ok)
    ok, msg = conn.launch_interactive_terminal(provider="agy", auth_mode=True)
    assert ok is True
    assert "sign-in" in msg.lower()
    open_cmds = [c for c in run_calls if c and Path(c[0]).name == "open"]
    assert len(open_cmds) == 1
    assert open_cmds[0][1:3] == ["-a", "Terminal"]
    script_path = Path(open_cmds[0][3])
    assert script_path.is_file() and script_path.suffix == ".command"
    script_txt = script_path.read_text(encoding="utf-8")
    assert "\r\n" not in script_txt
    assert "login" in script_txt
    assert "My C64 Projects" in script_txt
    assert "/opt/homebrew/bin" in script_txt

    # 3. If `open -a Terminal` fails, properly-escaped osascript fallback runs and checks returncode
    run_calls.clear()

    def _fake_open_fail_osa_ok(cmd, **_kw):
        c_list = [str(c) for c in cmd]
        run_calls.append(c_list)
        if Path(c_list[0]).name == "open":
            return mock.Mock(returncode=1, stdout="", stderr="open blocked")
        return mock.Mock(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(agy_cli.subprocess, "run", _fake_open_fail_osa_ok)
    ok2, _msg2 = conn.launch_interactive_terminal(provider="agy", auth_mode=True)
    assert ok2 is True
    osa_cmds = [c for c in run_calls if c and Path(c[0]).name == "osascript"]
    assert len(osa_cmds) == 1
    assert 'tell application "Terminal" to activate' in osa_cmds[0]
    do_script_arg = osa_cmds[0][-1]
    assert 'tell application "Terminal" to do script "' in do_script_arg
    assert "login" in do_script_arg
    # Must NOT have unescaped inner quotes breaking AppleScript!
    inner = do_script_arg.split('do script "', 1)[1][:-1]
    assert '"' not in inner.replace('\\"', "")

    # 4. install_cli() on macOS uses cwd=HOME, clean env, and retries via verified-TLS download if curl fails
    popen_calls: list[tuple[list[str], Path, dict]] = []

    class _FakeProc:
        def __init__(self, rc: int, lines: list[str]) -> None:
            self._rc = rc
            self.stdout = io.StringIO("\n".join(lines) + "\n")

        def wait(self, timeout=None):
            return self._rc

    def _fake_popen(cmd, **kw):
        popen_calls.append(([str(c) for c in cmd], Path(kw["cwd"]), dict(kw["env"])))
        if len(popen_calls) == 1:
            return _FakeProc(22, ["curl: (60) SSL certificate problem"])
        return _FakeProc(0, ["✓ Platform detected: darwin_arm64", "✓ Download complete and checksum verified."])

    monkeypatch.setattr(agy_cli.subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(agy_cli.subprocess, "run", lambda *a, **kw: mock.Mock(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(
        AgyCliConnector,
        "_download_install_script_verified",
        staticmethod(lambda _url, dest: (dest.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8") or True)),
    )
    monkeypatch.setattr(
        conn,
        "detect_cli",
        lambda **_kw: AgyStatus(installed=True, binary_path=fake_agy, version="1.7.0", provider="agy"),
    )

    progress_msgs: list[str] = []
    ok_inst, inst_msg = conn.install_cli(progress_callback=progress_msgs.append, provider="agy")
    assert ok_inst is True
    assert "1.7.0" in inst_msg
    assert len(popen_calls) == 2
    assert popen_calls[0][1] == fake_home
    assert "DYLD_LIBRARY_PATH" not in popen_calls[0][2]
    assert "set -o pipefail" in popen_calls[0][0][-1]
    assert any("verified TLS" in m for m in progress_msgs)


def test_macos_basic_readonly_build_and_java_cc65_toolchain_bundling(
    tk_root, isolated_settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify BASIC builds never hang at 80% on read-only '/' CWD, and Java/Oscar64/cc65 discovery & CI bundling."""
    import os

    from c64u_studio import compiler as comp_mod
    from c64u_studio import env as env_mod

    # 1. BASIC build from an unsaved buffer when CWD is read-only (simulating macOS Finder cwd='/')
    fake_home = tmp_path / "mac_home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    app = C64StudioApp(root=tk_root, skip_boot=True, start_maximized=False)
    tk_root.update_idletasks()
    app.action_select_language("basic")
    app.py_text.delete("1.0", tk.END)
    app.py_text.insert("1.0", '10 PRINT "HELLO MAC"\n20 END\n')
    app.loaded_file = None

    # Force _is_writable_dir to reject CWD (like macOS read-only '/')
    orig_writable = C64StudioApp._is_writable_dir
    cwd_res = Path.cwd().resolve()
    monkeypatch.setattr(
        C64StudioApp,
        "_is_writable_dir",
        staticmethod(lambda d: False if d == cwd_res else orig_writable(d)),
    )

    app.action_build(_skip_save_prompt=True)
    tk_root.update_idletasks()
    assert not app._progress_tasks, "Progress bar must finish cleanly and never stall at 80%!"
    assert app.last_prg_path is not None and app.last_prg_path.is_file()
    assert str(fake_home) in str(app.last_prg_path)
    log_txt = app.log_text.get("1.0", "end-1c")
    assert "Compiling BASIC V2 / pBASIC" in log_txt
    assert "output.prg" in log_txt

    # Even if write_bytes raises OSError, progress bar MUST finish cleanly and write error to Build Log
    def _boom_write(self, _data):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(Path, "write_bytes", _boom_write)
    app.action_build(_skip_save_prompt=True)
    tk_root.update_idletasks()
    assert not app._progress_tasks
    assert "Read-only file system" in app.log_text.get("1.0", "end-1c")
    monkeypatch.undo()

    # 2. Bundled tools/java, tools/oscar64, and tools/cc65 discovery in env.py
    bundle_root = tmp_path / "C64U-Studio.app" / "Contents" / "Resources"
    java_exe = bundle_root / "tools" / "java" / "bin" / ("java.exe" if os.name == "nt" else "java")
    osc_exe = bundle_root / "tools" / "oscar64" / "bin" / ("oscar64.exe" if os.name == "nt" else "oscar64")
    cc_exe = bundle_root / "tools" / "cc65" / "bin" / ("cl65.exe" if os.name == "nt" else "cl65")
    for p in (java_exe, osc_exe, cc_exe):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"BIN")

    monkeypatch.delenv("JAVA_BIN", raising=False)
    monkeypatch.delenv("OSCAR64_BIN", raising=False)
    monkeypatch.delenv("CC65_BIN", raising=False)
    monkeypatch.setattr(env_mod, "_toolchain_search_roots", lambda: [bundle_root])
    assert env_mod.find_default_java_bin() == str(java_exe.resolve())
    assert env_mod.find_default_oscar64_bin() == str(osc_exe.resolve())
    assert env_mod.find_default_cc65_bin() == str(cc_exe.resolve())

    # 3. Missing cl65 returns actionable guidance instead of raw Errno 2
    monkeypatch.setattr(comp_mod, "find_default_cc65_bin", lambda: None)
    cc = comp_mod.CrossCompiler(cc65_bin="nonexistent_cl65_xyz", oscar64_bin="nonexistent_osc_xyz", log_errors=False)
    src_c = tmp_path / "hello.c"
    src_c.write_text("#include <cbm.h>\nint main(void){return 0;}\n", encoding="utf-8")
    res_c = cc.compile(src_c, assembler="cc65")
    assert res_c.success is False
    assert res_c.error_message and "brew install cc65" in res_c.error_message

    # 4. Installer macOS prerequisites include both openjdk and cc65; CI workflow bundles jlink JRE + KickAss + Oscar64
    mac = installer.PlatformInfo(os_name="macos", arch="arm64", distro_id="macos", pkg_manager="brew")
    mac_cmds = installer.prerequisite_commands(mac)
    assert mac_cmds and "openjdk" in mac_cmds[0] and "cc65" in mac_cmds[0]

    wf_txt = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for tok in ("actions/setup-java@", "jlink", "KickAss.jar", "oscar64", "tools/java/bin/java"):
        assert tok in wf_txt


def test_windows_deferred_onedir_update_handles_winerror_32(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Windows WinError 32 on locked onedir folder uses a hidden PowerShell .NET swapper (no cmd/find popup loop)."""
    import os
    import subprocess as _sp
    import sys as _sys
    import tempfile as _tf
    from c64u_studio import updater as upd_mod

    app_dir = tmp_path / "C64U-Studio"
    app_dir.mkdir()
    cur_exe = app_dir / "C64U-Studio.exe"
    cur_exe.write_bytes(b"OLD_EXE")

    dl_zip = tmp_path / "C64U-Studio-v0.3.10-windows-x64.zip"
    with zipfile.ZipFile(dl_zip, "w") as zf:
        zf.writestr("C64U-Studio/C64U-Studio.exe", b"NEW_EXE_0310")
        zf.writestr("C64U-Studio/VERSION", "0.3.10\n")

    orig_replace = os.replace

    def _locked_replace(src, dst):
        if Path(src).resolve() == app_dir.resolve() and str(dst).endswith(".old"):
            err = PermissionError(13, "The process cannot access the file because it is being used by another process")
            err.winerror = 32  # type: ignore[attr-defined]
            raise err
        return orig_replace(src, dst)

    launched: list[tuple[list[str], dict]] = []

    def _fake_popen(cmd, **kw):
        launched.append(([str(c) for c in cmd], kw))
        return mock.Mock()

    monkeypatch.setattr(_sys, "platform", "win32")
    monkeypatch.setattr(upd_mod.os, "replace", _locked_replace)
    monkeypatch.setattr(upd_mod.subprocess, "Popen", _fake_popen)

    result_exe = replace_executable_in_place(dl_zip, current_exe=cur_exe, schedule_cleanup=True)
    assert result_exe == cur_exe.resolve()
    assert upd_mod.last_update_deferred_relaunch() is True

    staged_new = app_dir.with_name("C64U-Studio.new")
    assert staged_new.is_dir()
    assert (staged_new / "C64U-Studio.exe").read_bytes() == b"NEW_EXE_0310"
    assert len(launched) == 1
    cmd, kw = launched[0]
    assert "powershell" in Path(cmd[0]).name.lower()
    assert "-File" in cmd
    # Never combine DETACHED_PROCESS with CREATE_NO_WINDOW (triggers Windows 11 Terminal popups)
    detached_flag = getattr(_sp, "DETACHED_PROCESS", 0x00000008)
    no_window_flag = getattr(_sp, "CREATE_NO_WINDOW", 0x08000000)
    assert (kw["creationflags"] & no_window_flag) != 0
    assert (kw["creationflags"] & detached_flag) == 0
    assert Path(kw["cwd"]).resolve() == Path(_tf.gettempdir()).resolve()

    swap_script = Path(cmd[cmd.index("-File") + 1])
    assert swap_script.is_file() and swap_script.suffix == ".ps1"
    script_txt = swap_script.read_text(encoding="utf-8")
    # Pure .NET wait + directory swap — never spawns cmd.exe/tasklist/find/ping console loops
    assert "[System.Diagnostics.Process]::GetProcessById" in script_txt
    assert "[System.IO.Directory]::Move" in script_txt
    assert "C64U-Studio.exe" in script_txt
    assert "tasklist" not in script_txt.lower()
    assert 'find "' not in script_txt.lower()
    swap_script.unlink(missing_ok=True)


def test_find_platform_asset_prefers_full_windows_zip_over_portable() -> None:
    assets = [
        {
            "name": "C64U-Studio-0.3.9-windows-x64-portable.zip",
            "browser_download_url": "https://github.com/x/y/releases/download/v0.3.9/C64U-Studio-0.3.9-windows-x64-portable.zip",
            "size": 41_000_000,
        },
        {
            "name": "C64U-Studio-0.3.9-windows-x64-setup.exe",
            "browser_download_url": "https://github.com/x/y/releases/download/v0.3.9/C64U-Studio-0.3.9-windows-x64-setup.exe",
            "size": 31_000_000,
        },
        {
            "name": "C64U-Studio-v0.3.9-windows-x64.zip",
            "browser_download_url": "https://github.com/x/y/releases/download/v0.3.9/C64U-Studio-v0.3.9-windows-x64.zip",
            "size": 82_000_000,
        },
    ]
    name, _url, size = find_platform_asset(assets, platform_name="win32")
    assert name == "C64U-Studio-v0.3.9-windows-x64.zip"
    assert size == 82_000_000






