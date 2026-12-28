"""
Direct GitHub Releases auto-updater for C64U Studio (Windows, Linux, and macOS).

Mirrors the verified SignalWin updater architecture:
- Queries GitHub Releases API (``asteng88/c64u-studio/releases/latest``)
- Compares semantic versions against the single-source ``VERSION`` file
- Selects the matching platform asset (Windows ``.exe``/``.zip``, Linux ``.tar.gz``/``.zip``/ELF,
  macOS ``.zip``/``.dmg``/``.tar.gz``)
- Streams HTTPS-only downloads with live progress, cancellation, exact byte-length verification,
  and SHA-256 digest verification when published by GitHub
- Replaces frozen executables or onedir bundles in-place with atomic rollback, ``.old`` cleanup,
  and clean detached relaunch across Windows, Linux, and macOS
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional, Tuple

from .version import APP_VERSION

GITHUB_REPO = os.getenv("C64_STUDIO_GITHUB_REPO", "asteng88/c64u-studio")
GITHUB_LATEST_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases"


@dataclass(frozen=True)
class ReleaseInfo:
    tag_name: str
    version: str
    name: str
    body: str
    html_url: str
    asset_name: Optional[str]
    asset_url: Optional[str]
    asset_size: int
    asset_sha256: Optional[str]
    is_newer: bool


class CheckStatus(str, Enum):
    UPDATE_AVAILABLE = "update_available"
    UP_TO_DATE = "up_to_date"
    NO_RELEASES = "no_releases"
    ERROR = "error"


@dataclass(frozen=True)
class CheckResult:
    status: CheckStatus
    current_version: str
    latest_version: Optional[str] = None
    release: Optional[ReleaseInfo] = None
    error: Optional[str] = None


def parse_version(version_str: str) -> Tuple[int, ...]:
    """Extract an integer version tuple from a tag/version string like ``v0.2.3`` -> ``(0, 2, 3)``."""
    clean = (version_str or "").strip().lstrip("vV")
    nums: list[int] = []
    cur: list[str] = []
    for ch in clean:
        if ch.isdigit():
            cur.append(ch)
        elif cur:
            nums.append(int("".join(cur)))
            cur.clear()
    if cur:
        nums.append(int("".join(cur)))
    return tuple(nums) if nums else (0,)


def is_newer_version(current: str, candidate: str) -> bool:
    """Return True if ``candidate`` is strictly newer than ``current`` (zero-padded tuple compare)."""
    v_curr = parse_version(current)
    v_cand = parse_version(candidate)
    max_len = max(len(v_curr), len(v_cand))
    for i in range(max_len):
        a = v_curr[i] if i < len(v_curr) else 0
        b = v_cand[i] if i < len(v_cand) else 0
        if b != a:
            return b > a
    return False


def is_allowed_download_url(url: str) -> bool:
    """Allow update downloads strictly over HTTPS with a non-empty host."""
    trimmed = (url or "").strip()
    if not trimmed.startswith("https://"):
        return False
    rest = trimmed[len("https://") :]
    host = rest.split("/", 1)[0]
    return bool(host) and not any(ch.isspace() for ch in host)


def find_asset_sha256(assets: list[dict[str, Any]], asset_name: str) -> Optional[str]:
    """Extract a 64-char hex SHA-256 digest for ``asset_name`` if provided by GitHub's API."""
    for asset in assets:
        if asset.get("name") != asset_name:
            continue
        digest = str(asset.get("digest") or "").strip()
        if digest.lower().startswith("sha256:"):
            hex_part = digest[7:].strip().lower()
            if len(hex_part) == 64 and all(c in "0123456789abcdef" for c in hex_part):
                return hex_part
    return None


def _asset_tuple(asset: dict[str, Any]) -> Tuple[str, Optional[str], int]:
    name = str(asset.get("name") or "")
    url = asset.get("browser_download_url")
    size = int(asset.get("size") or 0)
    return (name, str(url) if url else None, size)


def find_platform_asset(
    assets: list[dict[str, Any]],
    *,
    platform_name: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], int]:
    """
    Select the best release asset for ``platform_name`` (``win32``, ``linux``, or ``darwin``).

    Skips standalone installer-only assets when a main C64U-Studio app binary/archive is present.
    """
    plat = (platform_name or sys.platform).lower()

    def _is_installer_only(low: str) -> bool:
        return "setup" in low or "installer" in low

    def _is_studio_named(low: str) -> bool:
        return "c64u" in low or "c64-studio" in low or "c64_studio" in low

    if plat.startswith("win"):
        # 1. Prefer full self-contained C64U-Studio Windows .zip bundle (over portable-only .zip or raw .exe)
        for pred in (
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and ("win" in l) and ("portable" not in l) and l.endswith(".zip"),
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and ("win" in l) and l.endswith(".zip"),
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and l.endswith(".exe"),
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and l.endswith(".zip") and not any(x in l for x in ("linux", "mac", "darwin", "osx")),
            lambda l: not _is_installer_only(l) and l.endswith(".exe"),
        ):
            for a in assets:
                low = str(a.get("name") or "").lower()
                if pred(low):
                    return _asset_tuple(a)
        return (None, None, 0)

    if plat.startswith("linux"):
        for pred in (
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and ("linux" in l or "fedora" in l) and l.endswith((".tar.gz", ".tgz", ".zip")),
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and l.endswith(".appimage"),
            lambda l: not _is_installer_only(l) and ("linux" in l) and l.endswith((".tar.gz", ".tgz", ".zip")),
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and "." not in l,
        ):
            for a in assets:
                low = str(a.get("name") or "").lower()
                if pred(low):
                    return _asset_tuple(a)
        return (None, None, 0)

    if plat == "darwin":
        for pred in (
            lambda l: _is_studio_named(l) and not _is_installer_only(l) and any(k in l for k in ("mac", "darwin", "osx")) and l.endswith((".zip", ".tar.gz", ".tgz", ".dmg")),
            lambda l: not _is_installer_only(l) and any(k in l for k in ("mac", "darwin", "osx")) and l.endswith((".zip", ".tar.gz", ".tgz", ".dmg")),
        ):
            for a in assets:
                low = str(a.get("name") or "").lower()
                if pred(low):
                    return _asset_tuple(a)
        return (None, None, 0)

    return (None, None, 0)


def parse_github_release(
    raw_json: str,
    current_version: str = APP_VERSION,
    *,
    platform_name: Optional[str] = None,
) -> Optional[ReleaseInfo]:
    """Parse a GitHub Releases ``/releases/latest`` JSON payload into :class:`ReleaseInfo`."""
    try:
        data = json.loads(raw_json)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    tag_name = str(data.get("tag_name") or "").strip()
    if not tag_name:
        return None

    version = tag_name.lstrip("vV")
    raw_name = str(data.get("name") or "").strip()
    name = raw_name or tag_name
    body = str(data.get("body") or "")
    html_url = str(data.get("html_url") or GITHUB_RELEASES_PAGE)

    raw_assets = data.get("assets")
    assets: list[dict[str, Any]] = [a for a in raw_assets if isinstance(a, dict)] if isinstance(raw_assets, list) else []
    asset_name, asset_url, asset_size = find_platform_asset(assets, platform_name=platform_name)
    asset_sha256 = find_asset_sha256(assets, asset_name) if asset_name else None
    is_newer = is_newer_version(current_version, version)

    return ReleaseInfo(
        tag_name=tag_name,
        version=version,
        name=name,
        body=body,
        html_url=html_url,
        asset_name=asset_name,
        asset_url=asset_url,
        asset_size=asset_size,
        asset_sha256=asset_sha256,
        is_newer=is_newer,
    )


_SSL_CTX_CACHE: Optional[ssl.SSLContext] = None


def _build_ssl_context() -> ssl.SSLContext:
    """Return a verified TLS SSLContext backed by certifi, bundled cacert.pem, or OS CA roots."""
    global _SSL_CTX_CACHE
    if _SSL_CTX_CACHE is not None:
        return _SSL_CTX_CACHE

    env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
    if env_ca and Path(env_ca).is_file():
        _SSL_CTX_CACHE = ssl.create_default_context(cafile=env_ca)
        return _SSL_CTX_CACHE

    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp = Path(meipass)
        candidates.extend([mp / "assets" / "cacert.pem", mp / "certifi" / "cacert.pem"])
    try:
        import certifi  # type: ignore

        candidates.append(Path(certifi.where()))
    except Exception:
        pass
    candidates.extend([
        Path("/etc/ssl/cert.pem"),
        Path("/private/etc/ssl/cert.pem"),
        Path("/etc/ssl/certs/ca-certificates.crt"),
        Path("/etc/pki/tls/certs/ca-bundle.crt"),
    ])
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 1024:
                _SSL_CTX_CACHE = ssl.create_default_context(cafile=str(cand))
                return _SSL_CTX_CACHE
        except OSError:
            continue

    if sys.platform == "darwin" and shutil.which("security"):
        try:
            proc = subprocess.run(
                ["security", "find-certificate", "-a", "-p", "/System/Library/Keychains/SystemRootCertificates.keychain"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode == 0 and "BEGIN CERTIFICATE" in proc.stdout:
                ctx = ssl.create_default_context()
                ctx.load_verify_locations(cadata=proc.stdout)
                _SSL_CTX_CACHE = ctx
                return _SSL_CTX_CACHE
        except Exception:
            pass

    _SSL_CTX_CACHE = ssl.create_default_context()
    return _SSL_CTX_CACHE


def _urlopen_verified(req: urllib.request.Request, *, timeout: float):
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context())
    except TypeError:
        return urllib.request.urlopen(req, timeout=timeout)


def check_for_updates(
    current_version: str = APP_VERSION,
    *,
    api_url: str = GITHUB_LATEST_API_URL,
    timeout: float = 10.0,
    platform_name: Optional[str] = None,
) -> CheckResult:
    """Query GitHub Releases API for the latest C64U Studio release."""
    req = urllib.request.Request(
        api_url,
        headers={
            "User-Agent": f"C64U-Studio/{current_version}",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with _urlopen_verified(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return CheckResult(status=CheckStatus.NO_RELEASES, current_version=current_version)
        return CheckResult(
            status=CheckStatus.ERROR,
            current_version=current_version,
            error=f"GitHub returned HTTP {exc.code}.",
        )
    except Exception as exc:
        return CheckResult(
            status=CheckStatus.ERROR,
            current_version=current_version,
            error=f"Could not reach GitHub: {exc}",
        )

    info = parse_github_release(raw, current_version=current_version, platform_name=platform_name)
    if info is None:
        return CheckResult(
            status=CheckStatus.ERROR,
            current_version=current_version,
            error="Could not parse GitHub release metadata.",
        )
    if info.is_newer:
        return CheckResult(
            status=CheckStatus.UPDATE_AVAILABLE,
            current_version=current_version,
            latest_version=info.version,
            release=info,
        )
    return CheckResult(
        status=CheckStatus.UP_TO_DATE,
        current_version=current_version,
        latest_version=info.version,
        release=info,
    )


def download_update_asset(
    asset_url: str,
    dest_path: Path,
    *,
    expected_size: int = 0,
    expected_sha256: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
    on_progress: Optional[Callable[[int, int], None]] = None,
    timeout: float = 30.0,
) -> Path:
    """Stream ``asset_url`` to ``dest_path`` with progress, cancellation, size, and SHA-256 checks."""
    if not is_allowed_download_url(asset_url):
        raise ValueError("Refusing non-HTTPS update download URL.")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = dest_path.with_name(dest_path.name + ".tmp_download")
    req = urllib.request.Request(
        asset_url,
        headers={
            "User-Agent": f"C64U-Studio/{APP_VERSION}",
            "Accept": "application/octet-stream",
        },
    )

    try:
        with _urlopen_verified(req, timeout=timeout) as resp:
            cl_hdr = resp.headers.get("Content-Length")
            content_len = int(cl_hdr) if (cl_hdr and cl_hdr.isdigit()) else expected_size
            hasher = hashlib.sha256()
            downloaded = 0
            with temp_file.open("wb") as fh:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("Download cancelled.")
                    chunk = resp.read(65_536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        on_progress(downloaded, content_len)

        if downloaded == 0:
            raise RuntimeError("Downloaded file was empty.")
        if content_len > 0 and downloaded != content_len:
            raise RuntimeError(f"Incomplete download ({downloaded} of {content_len} bytes).")
        if expected_size > 0 and downloaded != expected_size:
            raise RuntimeError(f"Size mismatch ({downloaded} bytes, expected {expected_size}).")
        if expected_sha256:
            actual = hasher.hexdigest().lower()
            if actual != expected_sha256.strip().lower():
                raise RuntimeError("SHA-256 verification failed.")

        os.replace(temp_file, dest_path)
        return dest_path
    except Exception:
        try:
            if temp_file.exists():
                temp_file.unlink()
        except OSError:
            pass
        raise


def is_frozen_executable() -> bool:
    """True when running from a compiled PyInstaller executable on Windows, Linux, or macOS."""
    return bool(getattr(sys, "frozen", False))


def old_backup_path(exe_path: Path) -> Path:
    return exe_path.with_name(exe_path.name + ".old")


def cleanup_old_executable(exe_path: Optional[Path] = None) -> None:
    """Remove leftover ``.old`` backup from a previous in-place update."""
    target = exe_path if exe_path is not None else (Path(sys.executable) if is_frozen_executable() else None)
    if target is None:
        return
    old = old_backup_path(target)
    if old.is_file():
        try:
            old.unlink()
        except OSError:
            pass
    elif old.is_dir():
        try:
            shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


def _windows_hidden_popen_kwargs() -> dict[str, Any]:
    """Return subprocess.Popen kwargs for a truly hidden Windows helper process.

    Important: NEVER combine ``DETACHED_PROCESS`` with ``CREATE_NO_WINDOW`` for
    console hosts (``cmd.exe`` / ``powershell.exe``). On Windows 11 with Windows
    Terminal as the default console host, ``DETACHED_PROCESS`` detaches the
    console and causes every child console utility (such as ``tasklist``, ``find``,
    or ``ping``) to pop up a new visible Windows Terminal window on every loop tick.
    """
    flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    )
    kwargs: dict[str, Any] = {
        "cwd": tempfile.gettempdir(),
        "creationflags": flags,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if hasattr(subprocess, "STARTUPINFO") and hasattr(subprocess, "STARTF_USESHOWWINDOW"):
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
        kwargs["startupinfo"] = si
    return kwargs


def _ps_quote(value: str) -> str:
    """Single-quote a literal string safely for PowerShell."""
    return "'" + value.replace("'", "''") + "'"


def _find_windows_powershell() -> str:
    """Resolve powershell.exe safely even when tests spoof sys.platform=='win32' on POSIX."""
    if os.name == "nt":
        return shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
    return "powershell.exe"


def _schedule_delete_old_backup(old_path: Path) -> None:
    try:
        if sys.platform == "win32":
            ps_exe = _find_windows_powershell()
            ps_cmd = (
                "Start-Sleep -Seconds 2; "
                f"Remove-Item -LiteralPath {_ps_quote(str(old_path))} -Recurse -Force -ErrorAction SilentlyContinue"
            )
            subprocess.Popen(
                [ps_exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                **_windows_hidden_popen_kwargs(),
            )
        else:
            subprocess.Popen(
                ["/bin/sh", "-c", 'sleep 2 && rm -rf "$1"', "_", str(old_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
    except Exception:
        pass


def _extract_archive_to(archive_path: Path, dest_dir: Path) -> Path:
    """Extract a ``.zip`` or ``.tar.gz``/``.tgz`` release archive cleanly into ``dest_dir``."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    low = archive_path.name.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                parts = Path(info.filename).parts
                if not parts or parts[0].startswith("/") or ".." in parts:
                    continue
                target = dest_dir / info.filename
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info.filename))
                    mode = (info.external_attr >> 16) & 0o777
                    if mode and sys.platform != "win32":
                        try:
                            target.chmod(mode)
                        except OSError:
                            pass
    elif low.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive_path, "r:*") as tf:
            for member in tf.getmembers():
                parts = Path(member.name).parts
                if not parts or parts[0].startswith("/") or ".." in parts:
                    continue
                target = dest_dir / member.name
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    fobj = tf.extractfile(member)
                    if fobj is not None:
                        target.write_bytes(fobj.read())
                        if member.mode and sys.platform != "win32":
                            try:
                                target.chmod(member.mode & 0o777)
                            except OSError:
                                pass
    else:
        raise ValueError(f"Unsupported update archive format: {archive_path.name}")

    # Flatten single top-level directory (e.g. C64U-Studio/)
    entries = [p for p in dest_dir.iterdir() if p.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest_dir


_LAST_REPLACE_DEFERRED_RELAUNCH: bool = False


def last_update_deferred_relaunch() -> bool:
    """Return True if the last `replace_executable_in_place()` scheduled a post-exit swap & relaunch."""
    return bool(_LAST_REPLACE_DEFERRED_RELAUNCH)


def _schedule_windows_dir_swap(
    *,
    app_dir: Path,
    staged_dir: Path,
    backup_dir: Path,
    exe_name: str,
    downloaded_archive: Optional[Path] = None,
    wait_pid: Optional[int] = None,
) -> Path:
    """Launch a hidden Windows PowerShell helper that swaps a locked onedir bundle after exit.

    Windows forbids renaming a directory containing a running ``.exe`` or loaded ``.dll``s
    (``WinError 32``). This helper runs entirely in-process via .NET APIs (spawning zero
    child console tools like ``tasklist``, ``find``, or ``ping``) and runs from ``%TEMP%``
    with ``CREATE_NO_WINDOW`` (never ``DETACHED_PROCESS``) so Windows 11 Terminal never
    pops up repeated console windows and the helper never holds a working-directory lock on
    ``app_dir``.
    """
    pid = int(os.getpid() if wait_pid is None else wait_pid)
    script_path = Path(tempfile.gettempdir()) / f"c64u_apply_update_{pid}.ps1"
    exe_path = app_dir / exe_name
    dl_str = str(downloaded_archive) if downloaded_archive is not None else ""

    script_body = (
        "$ErrorActionPreference = 'SilentlyContinue'\r\n"
        f"$targetPid = {pid}\r\n"
        f"$appDir = {_ps_quote(str(app_dir))}\r\n"
        f"$newDir = {_ps_quote(str(staged_dir))}\r\n"
        f"$oldDir = {_ps_quote(str(backup_dir))}\r\n"
        f"$exePath = {_ps_quote(str(exe_path))}\r\n"
        f"$dlFile = {_ps_quote(dl_str)}\r\n"
        "\r\n"
        "# Wait up to 30 seconds for the running C64U Studio PID to exit (pure .NET, zero child consoles)\r\n"
        "$deadline = [DateTime]::UtcNow.AddSeconds(30)\r\n"
        "while ([DateTime]::UtcNow -lt $deadline) {\r\n"
        "  try {\r\n"
        "    $proc = [System.Diagnostics.Process]::GetProcessById($targetPid)\r\n"
        "    if ($proc.HasExited) { break }\r\n"
        "    $null = $proc.WaitForExit(500)\r\n"
        "  } catch {\r\n"
        "    break\r\n"
        "  }\r\n"
        "}\r\n"
        "Start-Sleep -Milliseconds 350\r\n"
        "\r\n"
        "if (Test-Path -LiteralPath $oldDir) {\r\n"
        "  Remove-Item -LiteralPath $oldDir -Recurse -Force -ErrorAction SilentlyContinue\r\n"
        "}\r\n"
        "\r\n"
        "# Retry atomic directory swap while Windows finishes releasing DLL handles\r\n"
        "$swapped = $false\r\n"
        "for ($attempt = 0; $attempt -lt 25; $attempt++) {\r\n"
        "  try {\r\n"
        "    if (Test-Path -LiteralPath $appDir) {\r\n"
        "      [System.IO.Directory]::Move($appDir, $oldDir)\r\n"
        "    }\r\n"
        "    if (-not (Test-Path -LiteralPath $appDir)) {\r\n"
        "      $swapped = $true\r\n"
        "      break\r\n"
        "    }\r\n"
        "  } catch {\r\n"
        "    Start-Sleep -Milliseconds 400\r\n"
        "  }\r\n"
        "}\r\n"
        "\r\n"
        "if ($swapped) {\r\n"
        "  try {\r\n"
        "    [System.IO.Directory]::Move($newDir, $appDir)\r\n"
        "  } catch {\r\n"
        "    if ((-not (Test-Path -LiteralPath $appDir)) -and (Test-Path -LiteralPath $oldDir)) {\r\n"
        "      try { [System.IO.Directory]::Move($oldDir, $appDir) } catch {}\r\n"
        "    }\r\n"
        "  }\r\n"
        "}\r\n"
        "\r\n"
        "if ((Test-Path -LiteralPath $exePath) -and (Test-Path -LiteralPath $oldDir)) {\r\n"
        "  Remove-Item -LiteralPath $oldDir -Recurse -Force -ErrorAction SilentlyContinue\r\n"
        "}\r\n"
        "if ($dlFile -and (Test-Path -LiteralPath $dlFile)) {\r\n"
        "  Remove-Item -LiteralPath $dlFile -Force -ErrorAction SilentlyContinue\r\n"
        "}\r\n"
        "if (Test-Path -LiteralPath $exePath) {\r\n"
        "  Start-Process -FilePath $exePath -WorkingDirectory $appDir\r\n"
        "}\r\n"
        "Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue\r\n"
    )
    script_path.write_text(script_body, encoding="utf-8", newline="")

    ps_exe = _find_windows_powershell()
    subprocess.Popen(
        [
            ps_exe,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script_path),
        ],
        **_windows_hidden_popen_kwargs(),
    )
    return script_path


def replace_executable_in_place(
    new_asset_path: Path,
    current_exe: Optional[Path] = None,
    *,
    schedule_cleanup: bool = True,
) -> Path:
    """
    Replace the running frozen executable (or onedir bundle when given a ``.zip``/``.tar.gz``)
    in-place with atomic rollback across Windows, Linux, and macOS.

    On Windows, when replacing a locked running onedir bundle directory (`WinError 32`),
    stages the extracted update beside the install folder and launches a detached post-exit
    swapper script so the update completes cleanly as soon as the current process exits.
    """
    global _LAST_REPLACE_DEFERRED_RELAUNCH
    _LAST_REPLACE_DEFERRED_RELAUNCH = False

    src = Path(new_asset_path)
    if not src.is_file():
        raise FileNotFoundError("Downloaded update file does not exist.")

    target = (current_exe if current_exe is not None else Path(sys.executable)).resolve()
    low = src.name.lower()

    # Archive update (onedir PyInstaller bundle: .zip / .tar.gz)
    if low.endswith((".zip", ".tar.gz", ".tgz")):
        is_macos_app = (
            sys.platform == "darwin"
            and target.parent.name == "MacOS"
            and target.parent.parent.name == "Contents"
            and target.parent.parent.parent.suffix.lower() == ".app"
        )
        app_dir = target.parent.parent.parent if is_macos_app else target.parent
        staging_root = Path(tempfile.mkdtemp(prefix="c64u_stage_", dir=str(app_dir.parent)))
        keep_staging = False
        try:
            extracted_dir = _extract_archive_to(src, staging_root)
            if is_macos_app:
                # Locate extracted C64U-Studio.app bundle
                if extracted_dir.suffix.lower() == ".app":
                    new_bundle = extracted_dir
                else:
                    apps = [p for p in extracted_dir.rglob("*.app") if p.is_dir()]
                    if not apps:
                        raise RuntimeError(f"Update archive did not contain '{app_dir.name}'.")
                    new_bundle = apps[0]
                new_bin = new_bundle / "Contents" / "MacOS" / target.name
                extracted_dir = new_bundle
            else:
                new_bin = extracted_dir / target.name
                if not new_bin.is_file():
                    # Look for matching binary name anywhere inside extracted tree
                    matches = [p for p in extracted_dir.rglob(target.name) if p.is_file()]
                    if matches:
                        new_bin = matches[0]
                        extracted_dir = new_bin.parent
            if not new_bin.is_file():
                raise RuntimeError(f"Update archive did not contain '{target.name}'.")
            if sys.platform != "win32":
                new_bin.chmod(new_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            backup_dir = old_backup_path(app_dir)
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)
            try:
                os.replace(app_dir, backup_dir)
            except OSError as exc:
                # Windows locks the directory containing the running .exe / loaded DLLs (WinError 32 / 5).
                # Move the extracted update to `<app_dir>.new` and complete the swap right after exit!
                if sys.platform == "win32" and (getattr(exc, "winerror", None) in (5, 32) or isinstance(exc, PermissionError)):
                    staged_new = app_dir.with_name(app_dir.name + ".new")
                    if staged_new.exists():
                        shutil.rmtree(staged_new, ignore_errors=True)
                    os.replace(extracted_dir, staged_new)
                    _schedule_windows_dir_swap(
                        app_dir=app_dir,
                        staged_dir=staged_new,
                        backup_dir=backup_dir,
                        exe_name=target.name,
                        downloaded_archive=src,
                    )
                    _LAST_REPLACE_DEFERRED_RELAUNCH = True
                    return (app_dir / target.name).resolve()
                raise
            try:
                os.replace(extracted_dir, app_dir)
            except Exception:
                if not app_dir.exists() and backup_dir.exists():
                    os.replace(backup_dir, app_dir)
                raise
            if schedule_cleanup:
                _schedule_delete_old_backup(backup_dir)
            return ((app_dir / "Contents" / "MacOS" / target.name) if is_macos_app else (app_dir / target.name)).resolve()
        finally:
            if not keep_staging:
                shutil.rmtree(staging_root, ignore_errors=True)

    # Single-file executable swap
    backup = old_backup_path(target)
    staged = target.with_name(target.name + ".new")
    created_staged = False
    try:
        if src.resolve().parent == target.parent:
            staged_src = src.resolve()
        else:
            shutil.copy2(src, staged)
            staged_src = staged
            created_staged = True
        if sys.platform != "win32":
            staged_src.chmod(staged_src.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except PermissionError as exc:
        raise PermissionError(
            "C64U Studio is in a write-protected folder. Move it to a writable folder or download the update manually."
        ) from exc

    if backup.exists():
        try:
            backup.unlink()
        except OSError:
            pass

    try:
        os.replace(target, backup)
    except PermissionError as exc:
        if created_staged and staged.exists():
            try:
                staged.unlink()
            except OSError:
                pass
        raise PermissionError(
            "C64U Studio is in a write-protected folder. Move it to a writable folder or download the update manually."
        ) from exc

    try:
        os.replace(staged_src, target)
    except Exception:
        if not target.exists() and backup.exists():
            try:
                os.replace(backup, target)
            except OSError:
                pass
        if created_staged and staged.exists():
            try:
                staged.unlink()
            except OSError:
                pass
        raise

    if created_staged and src.exists():
        try:
            src.unlink()
        except OSError:
            pass

    if schedule_cleanup:
        _schedule_delete_old_backup(backup)
    return target


def relaunch_executable(exe_path: Path) -> None:
    """Launch the newly updated executable detached from the current process."""
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
        subprocess.Popen([str(exe_path)], creationflags=flags, close_fds=True)
    else:
        subprocess.Popen(
            [str(exe_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
