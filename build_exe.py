#!/usr/bin/env python3
"""
Build standalone native executables for C64U Studio across Windows, Linux, and macOS:
  - Windows: dist/C64U-Studio/C64U-Studio.exe       (+ C64U-Studio-Setup.exe)
  - Linux:   dist/linux/C64U-Studio/C64U-Studio     (+ C64U-Studio-Setup & .desktop)
  - macOS:   dist/macos/C64U-Studio.app             (+ C64U-Studio-Setup)

Bundles ModernTtk, bundled PetMe64.ttf & icons, USER_MANUAL.md + screenshots/manual/,
tools/, and examples/ so the built app runs standalone on the target OS.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
ASSETS_DIR = REPO_ROOT / "src" / "c64u_studio" / "assets"
ICONS_DIR = REPO_ROOT / "icons"
SCREENSHOTS_MANUAL_DIR = REPO_ROOT / "screenshots" / "manual"
USER_MANUAL_FILE = REPO_ROOT / "USER_MANUAL.md"
VERSION_FILE = REPO_ROOT / "VERSION"
VENDOR_MODERNTTK_DIR = REPO_ROOT / "src" / "c64u_studio" / "_vendor" / "modernttk"
VENDOR_MODERNTTK_ATLAS = VENDOR_MODERNTTK_DIR / "_icon_atlas.bin"
VENDOR_MODERNTTK_LICENSE = VENDOR_MODERNTTK_DIR / "LICENSE"
SIBLING_MODERNTTK = REPO_ROOT.parent / "ModernTtk"

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

PLATFORM_TAG = "windows" if IS_WIN else ("macos" if IS_MAC else "linux")
DEFAULT_DIST_ROOT = REPO_ROOT / "dist" if IS_WIN else REPO_ROOT / "dist" / PLATFORM_TAG
WORK_ROOT = REPO_ROOT / "build" / f"pyinstaller_{PLATFORM_TAG}"

STUDIO_ICO = (
    ICONS_DIR / "C64U Studio.ico"
    if (ICONS_DIR / "C64U Studio.ico").is_file()
    else (ICONS_DIR / "c64_studio.ico" if (ICONS_DIR / "c64_studio.ico").is_file() else ASSETS_DIR / "app_icon.ico")
)
SETUP_ICO = (
    ICONS_DIR / "C64U_Studio_Setup.ico"
    if (ICONS_DIR / "C64U_Studio_Setup.ico").is_file()
    else (
        ICONS_DIR / "c64_studio_setup.ico"
        if (ICONS_DIR / "c64_studio_setup.ico").is_file()
        else (ASSETS_DIR / "setup_icon.ico" if (ASSETS_DIR / "setup_icon.ico").is_file() else STUDIO_ICO)
    )
)
STUDIO_ICNS = (
    ICONS_DIR / "C64U Studio.icns"
    if (ICONS_DIR / "C64U Studio.icns").is_file()
    else ICONS_DIR / "c64u_studio.icns"
)
SETUP_ICNS = (
    ICONS_DIR / "C64U_Studio_Setup.icns"
    if (ICONS_DIR / "C64U_Studio_Setup.icns").is_file()
    else STUDIO_ICNS
)

HIDDEN_IMPORTS = [
    "PIL.Image",
    "PIL.ImageTk",
    "PIL._tkinter_finder",
    "PIL._imagingtk",
    "PIL.ImageDraw",
    "PIL.ImageEnhance",
    "PIL.ImageFont",
    "PIL.ImageFilter",
    "PIL.ImageGrab",
    "PIL.ImageOps",
    "PIL.ImageChops",
    "httpx",
    "pydantic",
    "c64u_studio._vendor.modernttk",
    "runpy",
    "http.server",
    "socketserver",
    "webbrowser",
    "wave",
    "xml.etree.ElementTree",
    "urllib.request",
    "urllib.error",
    "zipfile",
    "tarfile",
    "ftplib",
]


def _copy_tree_filtered(src: Path, dst: Path, extra_ignore: tuple[str, ...] = ()) -> None:
    if not src.is_dir():
        return
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        symlinks=(os.name != "nt"),
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", *extra_ignore),
    )


def _run(cmd: list[str]) -> None:
    print(f"> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=REPO_ROOT, check=True)


def _find_certifi_ca_bundle() -> Path | None:
    """Locate certifi's cacert.pem so frozen macOS/Linux/Windows binaries always ship valid TLS root CAs."""
    try:
        import certifi  # type: ignore

        p = Path(certifi.where())
        if p.is_file():
            return p
    except Exception:
        pass
    return None


def build_studio(py_exe: str, dist_root: Path) -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    dist_root.mkdir(parents=True, exist_ok=True)
    entry = WORK_ROOT / "c64_studio_entry.py"
    entry.write_text(
        "import sys\n"
        "# Intercept Python 3.14+/3.15 multiprocessing helper subprocesses (e.g. '-B -S -I -c ...')\n"
        "# BEFORE importing c64u_studio/Tk to prevent recursive fork-bomb / OOM on Linux.\n"
        "if '-c' in sys.argv[1:]:\n"
        "    _ci = sys.argv.index('-c', 1)\n"
        "    if _ci + 1 < len(sys.argv):\n"
        "        _cmd = sys.argv[_ci + 1]\n"
        "        if _cmd.startswith((\n"
        "            'from multiprocessing.resource_tracker import main',\n"
        "            'from multiprocessing.forkserver import main',\n"
        "            'import sys; from multiprocessing.forkserver import main',\n"
        "        )):\n"
        "            exec(_cmd)\n"
        "            raise SystemExit(0)\n"
        "import multiprocessing\n"
        "multiprocessing.freeze_support()\n"
        "from c64u_studio.c64_studio import main\n"
        "if __name__ == '__main__':\n"
        "    main()\n",
        encoding="utf-8",
    )

    sep = ";" if os.name == "nt" else ":"
    cmd = [
        py_exe,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "C64U-Studio",
        "--contents-directory",
        "_internal",
        "--distpath",
        str(dist_root),
        "--workpath",
        str(WORK_ROOT / "studio_work"),
        "--specpath",
        str(WORK_ROOT),
        "--paths",
        str(REPO_ROOT / "src"),
        "--collect-submodules",
        "c64u_studio",
        "--collect-submodules",
        "c64u_studio._vendor.modernttk",
        "--collect-submodules",
        "pyftpdlib",
        "--collect-data",
        "certifi",
        "--add-data",
        f"{ASSETS_DIR}{sep}c64u_studio/assets",
    ]
    ca_bundle = _find_certifi_ca_bundle()
    if ca_bundle is not None:
        cmd.extend(["--add-data", f"{ca_bundle}{sep}assets"])
    if VENDOR_MODERNTTK_ATLAS.is_file():
        cmd.extend(["--add-data", f"{VENDOR_MODERNTTK_ATLAS}{sep}c64u_studio/_vendor/modernttk"])
    if VENDOR_MODERNTTK_LICENSE.is_file():
        cmd.extend(["--add-data", f"{VENDOR_MODERNTTK_LICENSE}{sep}c64u_studio/_vendor/modernttk"])
    if SIBLING_MODERNTTK.is_dir():
        cmd.extend(["--paths", str(SIBLING_MODERNTTK), "--collect-all", "modernttk"])
    if USER_MANUAL_FILE.is_file():
        cmd.extend(["--add-data", f"{USER_MANUAL_FILE}{sep}."])
    if VERSION_FILE.is_file():
        cmd.extend(["--add-data", f"{VERSION_FILE}{sep}."])
    if SCREENSHOTS_MANUAL_DIR.is_dir():
        cmd.extend(["--add-data", f"{SCREENSHOTS_MANUAL_DIR}{sep}screenshots/manual"])

    if IS_WIN and STUDIO_ICO.is_file():
        cmd.extend(["--icon", str(STUDIO_ICO)])
    elif IS_MAC and STUDIO_ICNS.is_file():
        cmd.extend(["--icon", str(STUDIO_ICNS)])

    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    cmd.append(str(entry))

    _run(cmd)

    # Sanity-verify that the vendored ModernTtk icon atlas was bundled into the output
    if IS_MAC:
        app_root = dist_root / "C64U-Studio.app" / "Contents"
        atlas_candidates = (
            app_root / "Frameworks" / "c64u_studio" / "_vendor" / "modernttk" / "_icon_atlas.bin",
            app_root / "Resources" / "c64u_studio" / "_vendor" / "modernttk" / "_icon_atlas.bin",
            app_root / "MacOS" / "_internal" / "c64u_studio" / "_vendor" / "modernttk" / "_icon_atlas.bin",
        )
        if not any(p.is_file() for p in atlas_candidates):
            raise RuntimeError(
                f"Post-build check failed: bundled ModernTtk icon atlas missing in {app_root}"
            )
    else:
        atlas_out = dist_root / "C64U-Studio" / "_internal" / "c64u_studio" / "_vendor" / "modernttk" / "_icon_atlas.bin"
        if not atlas_out.is_file():
            raise RuntimeError(f"Post-build check failed: bundled ModernTtk icon atlas missing at {atlas_out}")


def build_setup(py_exe: str, app_dist_dir: Path) -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    app_dist_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        py_exe,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        "C64U-Studio-Setup",
        "--distpath",
        str(app_dist_dir),
        "--workpath",
        str(WORK_ROOT / "setup_work"),
        "--specpath",
        str(WORK_ROOT),
    ]
    if IS_WIN and SETUP_ICO.is_file():
        cmd.extend(["--icon", str(SETUP_ICO)])
    elif IS_MAC and SETUP_ICNS.is_file():
        cmd.extend(["--icon", str(SETUP_ICNS)])
    cmd.append(str(REPO_ROOT / "setup_studio.py"))

    _run(cmd)


def build_installer(py_exe: str, dist_root: Path) -> None:
    """Compile the zero-dependency standalone C64U-Studio-Installer single-file GUI+CLI binary."""
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    dist_root.mkdir(parents=True, exist_ok=True)
    sep = ";" if os.name == "nt" else ":"
    cmd = [
        py_exe,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "C64U-Studio-Installer",
        "--distpath",
        str(dist_root),
        "--workpath",
        str(WORK_ROOT / "installer_work"),
        "--specpath",
        str(WORK_ROOT),
        "--hidden-import",
        "tkinter",
        "--hidden-import",
        "tkinter.ttk",
        "--hidden-import",
        "tkinter.filedialog",
        "--hidden-import",
        "tkinter.messagebox",
    ]
    for icon_asset in ("setup_icon.ico", "setup_icon.png", "setup_icon_48.png", "app_icon_master.png"):
        p = ASSETS_DIR / icon_asset
        if p.is_file():
            cmd.extend(["--add-data", f"{p}{sep}assets"])
    ca_bundle = _find_certifi_ca_bundle()
    if ca_bundle is not None:
        cmd.extend(["--add-data", f"{ca_bundle}{sep}assets"])
    if IS_WIN and SETUP_ICO.is_file():
        cmd.extend(["--icon", str(SETUP_ICO)])
    elif IS_MAC and SETUP_ICNS.is_file():
        cmd.extend(["--icon", str(SETUP_ICNS)])
    cmd.append(str(REPO_ROOT / "install_c64u_studio.py"))

    _run(cmd)


def _write_linux_desktop_entry(app_dist_dir: Path) -> None:
    desktop_file = app_dist_dir / "C64U-Studio.desktop"
    desktop_text = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=C64U Studio\n"
        "Comment=Commodore 64 Ultimate Multi-Language IDE, Sprite Studio & AI Bridge\n"
        f"Exec={app_dist_dir / 'C64U-Studio'}\n"
        f"Icon={app_dist_dir / 'icons' / 'app_icon_master.png'}\n"
        "Terminal=false\n"
        "Categories=Development;IDE;\n"
        "StartupWMClass=C64U-Studio\n"
    )
    desktop_file.write_text(desktop_text, encoding="utf-8", newline="\n")
    try:
        desktop_file.chmod(desktop_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def copy_runtime_folders(app_dist_dir: Path) -> None:
    print(f"> Copying tools/, examples/, icons/, and USER_MANUAL.md into {app_dist_dir}...")
    _copy_tree_filtered(REPO_ROOT / "tools", app_dist_dir / "tools")
    _copy_tree_filtered(REPO_ROOT / "examples", app_dist_dir / "examples")
    _copy_tree_filtered(ICONS_DIR, app_dist_dir / "icons", extra_ignore=("*.svg",))
    for asset_name in ("app_icon_master.png", "setup_icon.png"):
        src_asset = ASSETS_DIR / asset_name
        if src_asset.is_file():
            (app_dist_dir / "icons").mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_asset, app_dist_dir / "icons" / asset_name)
    if USER_MANUAL_FILE.is_file():
        shutil.copy2(USER_MANUAL_FILE, app_dist_dir / "USER_MANUAL.md")
    if VERSION_FILE.is_file():
        shutil.copy2(VERSION_FILE, app_dist_dir / "VERSION")
    if SCREENSHOTS_MANUAL_DIR.is_dir():
        _copy_tree_filtered(SCREENSHOTS_MANUAL_DIR, app_dist_dir / "screenshots" / "manual")
    if IS_LINUX:
        _write_linux_desktop_entry(app_dist_dir)


def _detect_arch_tag() -> str:
    mach = platform.machine().lower()
    return "arm64" if mach in ("arm64", "aarch64") else "x64"


def _read_version_tag(override: str = "") -> str:
    if override.strip():
        return override.strip().lstrip("vV")
    if VERSION_FILE.is_file():
        v = VERSION_FILE.read_text(encoding="utf-8").strip().lstrip("vV")
        if v:
            return v
    return "0.0.0"


def _zip_directory(src_dir: Path, dest_zip: Path) -> None:
    """Create a zip archive containing `src_dir` as its top-level folder (preserving POSIX modes/symlinks)."""
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    if dest_zip.exists():
        dest_zip.unlink()
    if IS_MAC and shutil.which("ditto"):
        _run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(src_dir), str(dest_zip)])
        return
    base = src_dir.parent
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(src_dir.rglob("*")):
            arcname = item.relative_to(base).as_posix()
            if item.is_symlink():
                zi = zipfile.ZipInfo(arcname)
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, os.readlink(item))
            elif item.is_file():
                zf.write(item, arcname)


def _create_macos_dmg(app_bundle: Path, dest_dmg: Path, volume_name: str = "C64U Studio") -> None:
    """Create a compressed drag-to-Applications `.dmg` disk image on macOS."""
    if not IS_MAC or not shutil.which("hdiutil"):
        return
    dest_dmg.parent.mkdir(parents=True, exist_ok=True)
    if dest_dmg.exists():
        dest_dmg.unlink()
    staging = WORK_ROOT / "dmg_staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    _run(["ditto", str(app_bundle), str(staging / app_bundle.name)])
    apps_link = staging / "Applications"
    if not apps_link.exists():
        apps_link.symlink_to("/Applications")
    _run([
        "hdiutil",
        "create",
        "-volname",
        volume_name,
        "-srcfolder",
        str(staging),
        "-ov",
        "-format",
        "UDZO",
        str(dest_dmg),
    ])


def package_release_artifacts(
    dist_root: Path,
    release_dir: Path,
    *,
    version: str,
    arch: str,
    include_studio: bool = True,
    include_installer: bool = True,
) -> list[Path]:
    """Package built executables into versioned release archives matching `install_c64u_studio.py`."""
    release_dir.mkdir(parents=True, exist_ok=True)
    produced: list[Path] = []
    vtag = f"v{version}"

    if IS_WIN:
        if include_studio and (dist_root / "C64U-Studio").is_dir():
            out_zip = release_dir / f"C64U-Studio-{vtag}-windows-{arch}.zip"
            _zip_directory(dist_root / "C64U-Studio", out_zip)
            produced.append(out_zip)
        if include_installer and (dist_root / "C64U-Studio-Installer.exe").is_file():
            out_inst = release_dir / f"C64U-Studio-Installer-{vtag}-windows-{arch}.exe"
            shutil.copy2(dist_root / "C64U-Studio-Installer.exe", out_inst)
            produced.append(out_inst)
    elif IS_LINUX:
        if include_studio and (dist_root / "C64U-Studio").is_dir():
            out_tgz = release_dir / f"C64U-Studio-{vtag}-linux-{arch}.tar.gz"
            with tarfile.open(out_tgz, "w:gz") as tf:
                tf.add(dist_root / "C64U-Studio", arcname="C64U-Studio")
            produced.append(out_tgz)
        if include_installer and (dist_root / "C64U-Studio-Installer").is_file():
            out_inst = release_dir / f"C64U-Studio-Installer-{vtag}-linux-{arch}"
            shutil.copy2(dist_root / "C64U-Studio-Installer", out_inst)
            out_inst.chmod(out_inst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            produced.append(out_inst)
    elif IS_MAC:
        app_bundle = dist_root / "C64U-Studio.app"
        if include_studio and app_bundle.is_dir():
            out_zip = release_dir / f"C64U-Studio-{vtag}-macos-{arch}.zip"
            _zip_directory(app_bundle, out_zip)
            produced.append(out_zip)
            out_dmg = release_dir / f"C64U-Studio-{vtag}-macos-{arch}.dmg"
            _create_macos_dmg(app_bundle, out_dmg, volume_name=f"C64U Studio {vtag}")
            if out_dmg.is_file():
                produced.append(out_dmg)
        inst_app = dist_root / "C64U-Studio-Installer.app"
        inst_bin = dist_root / "C64U-Studio-Installer"
        if include_installer and inst_app.is_dir():
            out_inst_zip = release_dir / f"C64U-Studio-Installer-{vtag}-macos-{arch}.zip"
            _zip_directory(inst_app, out_inst_zip)
            produced.append(out_inst_zip)
        elif include_installer and inst_bin.is_file():
            out_inst = release_dir / f"C64U-Studio-Installer-{vtag}-macos-{arch}"
            shutil.copy2(inst_bin, out_inst)
            out_inst.chmod(out_inst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            produced.append(out_inst)

    return produced


def main() -> None:
    ap = argparse.ArgumentParser(description="Build C64U Studio and Setup executables for Windows, Linux, or macOS")
    ap.add_argument("--skip-studio", action="store_true", help="Skip building C64U-Studio executable")
    ap.add_argument("--skip-setup", action="store_true", help="Skip building C64U-Studio-Setup executable")
    ap.add_argument("--skip-installer", action="store_true", help="Skip building standalone C64U-Studio-Installer executable")
    ap.add_argument(
        "--dist-dir",
        type=Path,
        default=DEFAULT_DIST_ROOT,
        help=f"Output distribution root directory (default: {DEFAULT_DIST_ROOT})",
    )
    ap.add_argument(
        "--package-release",
        action="store_true",
        help="Also package versioned release archives (.zip/.tar.gz/.dmg/installer) into --release-dir",
    )
    ap.add_argument(
        "--release-dir",
        type=Path,
        default=REPO_ROOT / "dist" / "release",
        help="Output folder for packaged release archives (used with --package-release)",
    )
    ap.add_argument("--version", default="", help="Version string for release archive filenames (defaults to VERSION)")
    ap.add_argument("--arch", default="", help="Architecture tag override (x64 or arm64)")
    args = ap.parse_args()

    dist_root = args.dist_dir.resolve()
    # On macOS, bundle runtime files & Setup right inside C64U-Studio.app/Contents/Resources so .app is self-contained!
    app_dist_dir = (
        dist_root / "C64U-Studio.app" / "Contents" / "Resources"
        if IS_MAC
        else dist_root / "C64U-Studio"
    )

    py_exe = sys.executable
    if not args.skip_studio:
        build_studio(py_exe, dist_root)
    if not args.skip_setup:
        build_setup(py_exe, app_dist_dir)
    if not args.skip_installer:
        build_installer(py_exe, dist_root)
    copy_runtime_folders(app_dist_dir)

    exe_suffix = ".exe" if IS_WIN else ""
    print(f"\nBuild complete ({PLATFORM_TAG}):")
    if IS_MAC:
        print(f"  IDE:       {dist_root / 'C64U-Studio.app'}")
        print(f"  Resources: {app_dist_dir}")
    else:
        print(f"  IDE:       {app_dist_dir / ('C64U-Studio' + exe_suffix)}")
    print(f"  Setup:     {app_dist_dir / ('C64U-Studio-Setup' + exe_suffix)}")
    if not args.skip_installer:
        inst_out = (dist_root / "C64U-Studio-Installer.app") if IS_MAC else (dist_root / ("C64U-Studio-Installer" + exe_suffix))
        print(f"  Installer: {inst_out}")

    if args.package_release:
        ver = _read_version_tag(args.version)
        arch = args.arch.strip() or _detect_arch_tag()
        artifacts = package_release_artifacts(
            dist_root,
            args.release_dir.resolve(),
            version=ver,
            arch=arch,
            include_studio=not args.skip_studio,
            include_installer=not args.skip_installer,
        )
        print("\nPackaged release artifacts:")
        for p in artifacts:
            print(f"  - {p} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
