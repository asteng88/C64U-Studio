"""
Environment & Configuration Loader for C64U Studio
Loads .env variables and discovers local toolchain binaries automatically.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any, Dict, MutableMapping, Optional


def is_frozen() -> bool:
    """Return True when running from a PyInstaller frozen executable."""
    return bool(getattr(sys, "frozen", False))


def _frozen_app_roots() -> list[Path]:
    """Return candidate application roots for a frozen executable (including macOS .app bundle paths)."""
    exe_dir = Path(sys.executable).resolve().parent
    roots: list[Path] = []
    if sys.platform == "darwin" and exe_dir.name == "MacOS" and exe_dir.parent.name == "Contents":
        resources_dir = exe_dir.parent / "Resources"
        bundle_parent = exe_dir.parent.parent.parent
        # Prefer bundle parent if user installed tools beside C64U-Studio.app, and always check Contents/Resources
        for cand in (resources_dir, bundle_parent, exe_dir):
            if cand not in roots:
                roots.append(cand)
        return roots
    roots.append(exe_dir)
    return roots


def get_app_root() -> Path:
    """Return the application root directory (bundle/exe folder when frozen, else repo root)."""
    if is_frozen():
        roots = _frozen_app_roots()
        for cand in roots:
            if (cand / "tools").is_dir() or (cand / "USER_MANUAL.md").is_file():
                return cand
        return roots[0]
    return Path(__file__).resolve().parent.parent.parent


def get_studio_settings_path() -> Path:
    """Return the persistent user settings JSON path for C64 Studio."""
    override = os.getenv("C64U_STUDIO_SETTINGS")
    if override and override.strip():
        return Path(override.strip()).expanduser()
    return Path.home() / ".config" / "c64u-studio" / "studio_settings.json"


def load_studio_settings(settings_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load persisted C64 Studio preferences (e.g., AGY model and reasoning effort)."""
    target = settings_path or get_studio_settings_path()
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_studio_settings(updates: Dict[str, Any], settings_path: Optional[Path] = None) -> Path:
    """Persist C64 Studio preferences to disk, merging with any existing settings."""
    target = settings_path or get_studio_settings_path()
    data = load_studio_settings(target)
    data.update(updates)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass
    return target


def find_project_root(start: Optional[Path] = None) -> Path:
    """Find repository or application root by walking up towards pyproject.toml, .git, or tools/."""
    if is_frozen() and start is None:
        return get_app_root()
    curr = (start or Path.cwd()).resolve()
    for parent in [curr] + list(curr.parents):
        if (parent / "pyproject.toml").exists() or (parent / ".git").exists():
            return parent
    if is_frozen():
        return get_app_root()
    return curr


def _search_roots() -> list[Path]:
    """Ordered, deduplicated list of root folders to search for .env and local toolchains."""
    candidates: list[Path] = []
    if is_frozen():
        candidates.extend(_frozen_app_roots())
    candidates.extend([get_app_root(), find_project_root(), find_project_root(Path(__file__)), Path.cwd()])
    out: list[Path] = []
    seen: set[str] = set()
    for r in candidates:
        try:
            res = r.resolve()
        except OSError:
            res = r
        k = str(res).lower()
        if k not in seen:
            seen.add(k)
            out.append(res)
    return out


def _toml_candidate_paths(search_dir: Optional[Path] = None) -> list[Path]:
    """Ordered list of candidate TOML configuration files (`c64u_studio.toml`, `pyproject.toml`)."""
    candidates: list[Path] = []
    if search_dir is not None:
        sd = Path(search_dir).resolve()
        candidates.append(sd / "c64u_studio.toml")
        candidates.append(sd / "pyproject.toml")
    for root in _search_roots():
        candidates.append(root / "c64u_studio.toml")
        candidates.append(root / "pyproject.toml")
    user_cfg_dirs = [Path.home() / ".config" / "c64u-studio"]
    appdata = os.getenv("APPDATA")
    if appdata:
        user_cfg_dirs.append(Path(appdata) / "C64U-Studio")
    for d in user_cfg_dirs:
        candidates.append(d / "c64u_studio.toml")
    out: list[Path] = []
    seen: set[str] = set()
    for p in candidates:
        k = str(p).lower()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def load_toml_config(
    path: Optional[Path] = None,
    *,
    search_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Load C64U Studio configuration using Python 3.11+ stdlib ``tomllib``.

    If ``path`` is explicitly supplied and contains invalid TOML, raises
    ``ValueError``. Otherwise searches ``c64u_studio.toml`` (then
    ``pyproject.toml`` ``[tool.c64u-studio]``) across the search directory,
    workspace roots, and user config directory.
    """
    if path is not None:
        target = Path(path)
        if not target.is_file():
            return {}
        try:
            data = tomllib.loads(target.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"Invalid TOML in {target}: {exc}") from exc
        if target.name.lower() == "pyproject.toml":
            tool_cfg = data.get("tool", {}).get("c64u-studio", {})
            return dict(tool_cfg) if isinstance(tool_cfg, dict) else {}
        return dict(data) if isinstance(data, dict) else {}

    for cand in _toml_candidate_paths(search_dir):
        if not cand.is_file():
            continue
        try:
            data = tomllib.loads(cand.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        if cand.name.lower() == "pyproject.toml":
            tool_cfg = data.get("tool", {}).get("c64u-studio", {})
            if isinstance(tool_cfg, dict) and tool_cfg:
                return dict(tool_cfg)
            continue
        if isinstance(data, dict):
            return dict(data)
    return {}


_TOML_ENV_MAP: tuple[tuple[str, str, str], ...] = (
    ("c64u", "host", "C64U_HOST"),
    ("c64u", "port", "C64U_PORT"),
    ("c64u", "password", "C64U_PASSWORD"),
    ("c64u", "timeout", "C64U_TIMEOUT"),
    ("c64u", "retries", "C64U_RETRIES"),
    ("vice", "host", "VICE_HOST"),
    ("vice", "port", "VICE_PORT"),
    ("vice", "binary", "VICE_BIN"),
    ("vice", "bin", "VICE_BIN"),
    ("ftp", "server_port", "C64U_FTP_SERVER_PORT"),
    ("ftp", "server_host", "C64U_FTP_SERVER_HOST"),
    ("ftp", "deploy_dir", "C64U_FTP_DIR"),
)


def _apply_toml_defaults_to_env(toml_cfg: Dict[str, Any]) -> Dict[str, str]:
    """Populate unset ``os.environ`` keys from TOML sections without overriding explicit env or ``.env``."""
    applied: Dict[str, str] = {}
    for section, key, env_name in _TOML_ENV_MAP:
        sec_data = toml_cfg.get(section)
        if not isinstance(sec_data, dict):
            continue
        val = sec_data.get(key)
        if val is None or val == "":
            continue
        if env_name not in os.environ:
            sval = str(val)
            os.environ[env_name] = sval
            applied[env_name] = sval
    return applied


def get_studio_config(search_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return effective C64U Studio config layered: defaults < studio_settings.json < c64u_studio.toml < env."""
    cfg: Dict[str, Any] = {
        "c64u_host": "c64u.local",
        "c64u_port": 80,
        "c64u_timeout": 10.0,
        "c64u_retries": 3,
        "vice_host": "127.0.0.1",
        "vice_port": 6502,
        "vice_bin": None,
        "ftp_server_port": 2121,
    }

    settings = load_studio_settings()
    if settings:
        for k in ("c64u_host", "c64u_port", "c64u_timeout", "c64u_retries", "vice_host", "vice_port", "vice_bin", "ftp_server_port"):
            if settings.get(k) not in (None, ""):
                cfg[k] = settings[k]

    toml_cfg = load_toml_config(search_dir=search_dir)
    if toml_cfg:
        c64u_sec = toml_cfg.get("c64u") if isinstance(toml_cfg.get("c64u"), dict) else {}
        vice_sec = toml_cfg.get("vice") if isinstance(toml_cfg.get("vice"), dict) else {}
        ftp_sec = toml_cfg.get("ftp") if isinstance(toml_cfg.get("ftp"), dict) else {}
        if c64u_sec.get("host"):
            cfg["c64u_host"] = str(c64u_sec["host"])
        if c64u_sec.get("port") is not None:
            cfg["c64u_port"] = int(c64u_sec["port"])
        if c64u_sec.get("timeout") is not None:
            cfg["c64u_timeout"] = float(c64u_sec["timeout"])
        if c64u_sec.get("retries") is not None:
            cfg["c64u_retries"] = int(c64u_sec["retries"])
        if vice_sec.get("host"):
            cfg["vice_host"] = str(vice_sec["host"])
        if vice_sec.get("port") is not None:
            cfg["vice_port"] = int(vice_sec["port"])
        if vice_sec.get("binary") or vice_sec.get("bin"):
            cfg["vice_bin"] = str(vice_sec.get("binary") or vice_sec.get("bin"))
        if ftp_sec.get("server_port") is not None:
            cfg["ftp_server_port"] = int(ftp_sec["server_port"])
        cfg["toml"] = toml_cfg

    if os.getenv("C64U_HOST"):
        cfg["c64u_host"] = os.environ["C64U_HOST"]
    if os.getenv("C64U_PORT"):
        try:
            cfg["c64u_port"] = int(os.environ["C64U_PORT"])
        except ValueError:
            pass
    if os.getenv("C64U_TIMEOUT"):
        try:
            cfg["c64u_timeout"] = float(os.environ["C64U_TIMEOUT"])
        except ValueError:
            pass
    if os.getenv("C64U_RETRIES"):
        try:
            cfg["c64u_retries"] = int(os.environ["C64U_RETRIES"])
        except ValueError:
            pass
    if os.getenv("VICE_HOST"):
        cfg["vice_host"] = os.environ["VICE_HOST"]
    if os.getenv("VICE_PORT"):
        try:
            cfg["vice_port"] = int(os.environ["VICE_PORT"])
        except ValueError:
            pass
    if os.getenv("VICE_BIN"):
        cfg["vice_bin"] = os.environ["VICE_BIN"]
    if os.getenv("C64U_FTP_SERVER_PORT"):
        try:
            cfg["ftp_server_port"] = int(os.environ["C64U_FTP_SERVER_PORT"])
        except ValueError:
            pass

    return cfg


def load_env(env_path: Optional[Path] = None) -> Dict[str, str]:
    """
    Load environment variables from a .env file (and unset defaults from c64u_studio.toml)
    into os.environ if not already present. Returns the dictionary of loaded key-value pairs.
    """
    if env_path is None:
        for root in _search_roots():
            candidate = root / ".env"
            if candidate.exists():
                env_path = candidate
                break

    loaded: Dict[str, str] = {}
    if env_path and env_path.exists():
        try:
            lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            for line in lines:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.strip()
                    # Remove enclosing quotes if present
                    if len(val) >= 2 and (
                        (val.startswith('"') and val.endswith('"'))
                        or (val.startswith("'") and val.endswith("'"))
                    ):
                        val = val[1:-1]
                    if key and key not in os.environ:
                        os.environ[key] = val
                        loaded[key] = val
        except Exception:
            pass

    toml_cfg = load_toml_config()
    if toml_cfg:
        loaded.update(_apply_toml_defaults_to_env(toml_cfg))

    return loaded


def find_default_kickass_jar() -> Optional[Path]:
    """Locate KickAss.jar in tools directory or environment."""
    # 1. Environment variable (only if the file actually exists)
    env_jar = os.getenv("KICKASS_JAR")
    if env_jar and Path(env_jar).is_file():
        return Path(env_jar).resolve()

    # 2. Application / project tools directory
    for root in _search_roots():
        candidate = root / "tools" / "kickassembler" / "KickAss.jar"
        if candidate.is_file():
            return candidate.resolve()
        alt_candidate = root / "tools" / "KickAss.jar"
        if alt_candidate.is_file():
            return alt_candidate.resolve()

    return None


def _toolchain_search_roots() -> list[Path]:
    """Return search roots plus user ~/C64U-Studio folder for installed toolchains."""
    roots = list(_search_roots())
    user_inst = Path.home() / "C64U-Studio"
    if user_inst not in roots and user_inst.is_dir():
        roots.append(user_inst)
    return roots


def find_default_java_bin() -> Optional[str]:
    """Locate a working java executable from JAVA_BIN, bundled tools/java, macOS Homebrew/JVM, or PATH."""
    import subprocess

    env_java = os.getenv("JAVA_BIN")
    if env_java and Path(env_java).is_file():
        return str(Path(env_java).resolve())

    exe_name = "java.exe" if os.name == "nt" else "java"
    for root in _toolchain_search_roots():
        for rel in (
            Path("tools") / "java" / "bin" / exe_name,
            Path("tools") / "java" / "Contents" / "Home" / "bin" / exe_name,
            Path("tools") / "jre" / "bin" / exe_name,
            Path("tools") / "jre" / "Contents" / "Home" / "bin" / exe_name,
        ):
            cand = root / rel
            if cand.is_file():
                return str(cand.resolve())
        # Handle nested jdk/jre folder inside tools/java/<subdir>/bin/java or macOS Contents/Home/bin/java
        java_dir = root / "tools" / "java"
        if java_dir.is_dir():
            for pattern in (f"*/bin/{exe_name}", f"*/Contents/Home/bin/{exe_name}"):
                for match in sorted(java_dir.glob(pattern)):
                    if match.is_file():
                        return str(match.resolve())

    if sys.platform == "darwin":
        # 1. Homebrew keg-only OpenJDK (not symlinked to /opt/homebrew/bin by default)
        mac_cands: list[Path] = [
            Path("/opt/homebrew/opt/openjdk/bin/java"),
            Path("/usr/local/opt/openjdk/bin/java"),
        ]
        for brew_opt in (Path("/opt/homebrew/opt"), Path("/usr/local/opt")):
            if brew_opt.is_dir():
                for jdk_dir in sorted(brew_opt.glob("openjdk@*"), reverse=True):
                    mac_cands.append(jdk_dir / "bin" / "java")
        # 2. Standard macOS JVM installations (/Library & ~/Library)
        for jvm_root in (
            Path("/Library/Java/JavaVirtualMachines"),
            Path.home() / "Library" / "Java" / "JavaVirtualMachines",
        ):
            if jvm_root.is_dir():
                for match in sorted(jvm_root.glob("*/Contents/Home/bin/java"), reverse=True):
                    mac_cands.append(match)
        for cand in mac_cands:
            if cand.is_file():
                return str(cand.resolve())
        # 3. Official macOS /usr/libexec/java_home resolver
        java_home_helper = Path("/usr/libexec/java_home")
        if java_home_helper.is_file():
            try:
                proc = subprocess.run(
                    [str(java_home_helper)],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                )
                if proc.returncode == 0:
                    jh = proc.stdout.strip()
                    if jh:
                        cand = Path(jh) / "bin" / "java"
                        if cand.is_file():
                            return str(cand.resolve())
            except Exception:
                pass
        # Avoid returning macOS's non-functional /usr/bin/java stub when no real JVM exists
        hit = shutil.which("java")
        if hit and str(Path(hit)) != "/usr/bin/java":
            return hit
        return None

    return shutil.which("java")


def find_default_oscar64_bin() -> Optional[str]:
    """Locate oscar64 executable from OSCAR64_BIN, local tools/oscar64, Homebrew, or system PATH."""
    env_osc = os.getenv("OSCAR64_BIN")
    if env_osc and Path(env_osc).is_file():
        return str(Path(env_osc).resolve())

    exe_name = "oscar64.exe" if os.name == "nt" else "oscar64"
    for root in _toolchain_search_roots():
        for rel in (
            Path("tools") / "oscar64" / "bin" / exe_name,
            Path("tools") / "oscar64" / exe_name,
        ):
            cand = root / rel
            if cand.is_file():
                return str(cand.resolve())
        osc_dir = root / "tools" / "oscar64"
        if osc_dir.is_dir():
            for match in osc_dir.rglob(exe_name):
                if match.is_file():
                    return str(match.resolve())

    if os.name == "nt":
        for pf_var in ("ProgramFiles(x86)", "ProgramFiles"):
            pf_dir = os.environ.get(pf_var)
            if pf_dir:
                cand = Path(pf_dir) / "oscar64" / "bin" / exe_name
                if cand.is_file():
                    return str(cand.resolve())
    else:
        for cand in (
            Path("/opt/homebrew/bin/oscar64"),
            Path("/usr/local/bin/oscar64"),
            Path.home() / ".local" / "bin" / "oscar64",
        ):
            if cand.is_file():
                return str(cand.resolve())

    return shutil.which("oscar64")


def find_default_cc65_bin() -> Optional[str]:
    """Locate cc65's `cl65` executable from CC65_BIN, local tools/cc65, Homebrew, or system PATH."""
    env_cc = os.getenv("CC65_BIN")
    if env_cc and Path(env_cc).is_file():
        return str(Path(env_cc).resolve())

    exe_name = "cl65.exe" if os.name == "nt" else "cl65"
    for root in _toolchain_search_roots():
        for rel in (
            Path("tools") / "cc65" / "bin" / exe_name,
            Path("tools") / "cc65" / exe_name,
        ):
            cand = root / rel
            if cand.is_file():
                return str(cand.resolve())

    if os.name != "nt":
        for cand in (
            Path("/opt/homebrew/bin/cl65"),
            Path("/usr/local/bin/cl65"),
            Path.home() / ".local" / "bin" / "cl65",
        ):
            if cand.is_file():
                return str(cand.resolve())

    return shutil.which("cl65")


def prepend_local_tool_paths(
    target_env: Optional[MutableMapping[str, str]] = None,
    root: Optional[Path] = None,
) -> MutableMapping[str, str]:
    """Ensure local portable Java, Oscar64, CC65, and macOS Homebrew bin directories are on PATH."""
    env_map: MutableMapping[str, str] = os.environ if target_env is None else target_env
    extra_dirs: list[str] = []
    if root is not None:
        for rel in (Path("tools") / "java" / "bin", Path("tools") / "oscar64" / "bin", Path("tools") / "cc65" / "bin"):
            cand_dir = root / rel
            if cand_dir.is_dir():
                extra_dirs.append(str(cand_dir.resolve()))
    for bin_path in (find_default_java_bin(), find_default_oscar64_bin(), find_default_cc65_bin()):
        if bin_path:
            p = Path(bin_path)
            if p.is_file():
                parent = str(p.parent.resolve())
                if parent not in extra_dirs:
                    extra_dirs.append(parent)
    if sys.platform == "darwin":
        for mac_dir in ("/opt/homebrew/opt/openjdk/bin", "/opt/homebrew/bin", "/usr/local/opt/openjdk/bin", "/usr/local/bin"):
            if Path(mac_dir).is_dir() and mac_dir not in extra_dirs:
                extra_dirs.append(mac_dir)
    if extra_dirs:
        cur = env_map.get("PATH", "")
        cur_parts = cur.split(os.pathsep) if cur else []
        to_add = [d for d in extra_dirs if d not in cur_parts]
        if to_add:
            env_map["PATH"] = os.pathsep.join(to_add + cur_parts)
    return env_map


# Automatically load .env and register local toolchains on module import
load_env()
prepend_local_tool_paths()
