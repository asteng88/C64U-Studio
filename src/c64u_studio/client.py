"""
C64U REST API Client
Provides synchronous and asynchronous methods to interact with the Commodore 64 Ultimate (C64U) hardware.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import httpx

from .env import load_env

# Ensure .env is loaded
load_env()

MIN_RECOMMENDED_FIRMWARE = "1.2.1"
_FW_VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


@dataclass(frozen=True)
class FirmwareStatus:
    """Parsed C64 Ultimate firmware version and 1.2.1 capability check."""

    raw_version: str
    parsed_version: Tuple[int, ...] = ()
    minimum_recommended: str = MIN_RECOMMENDED_FIRMWARE
    is_below_recommended: bool = False
    supports_monitor: bool = True
    supports_per_title_cfg: bool = True
    supports_ftp: bool = True
    warning_message: Optional[str] = None


def parse_firmware_version(
    info_or_version: Union[str, Dict[str, Any], None],
) -> Tuple[str, Tuple[int, ...]]:
    """Extract raw firmware version string and `(major, minor, patch)` tuple from C64U `/v1/info`."""
    raw = ""
    if isinstance(info_or_version, dict):
        for key in ("firmware_version", "firmware", "version", "product_version"):
            val = info_or_version.get(key)
            if val not in (None, ""):
                raw = str(val).strip()
                break
        if not raw and info_or_version.get("product"):
            raw = str(info_or_version["product"]).strip()
    elif info_or_version is not None:
        raw = str(info_or_version).strip()

    if not raw:
        return ("UNKNOWN", ())
    m = _FW_VERSION_RE.search(raw)
    if not m:
        return (raw, ())
    major = int(m.group(1))
    minor = int(m.group(2))
    patch = int(m.group(3)) if m.group(3) is not None else 0
    return (raw, (major, minor, patch))


def check_firmware_version(
    info_or_version: Union[str, Dict[str, Any], None],
    minimum: str = MIN_RECOMMENDED_FIRMWARE,
) -> FirmwareStatus:
    """Check whether a connected C64U reports firmware >= 1.2.1 and build a warning if older."""
    raw, parsed = parse_firmware_version(info_or_version)
    _, min_tuple = parse_firmware_version(minimum)
    if not min_tuple:
        min_tuple = (1, 2, 1)

    if parsed and parsed < min_tuple:
        warn = (
            f"C64U firmware {raw} is below recommended {minimum}. "
            f"Update to Firmware {minimum}+ for per-title .cfg auto-load, "
            f"the built-in machine code monitor, FTP storage support, and 4 MB .crt cartridges."
        )
        return FirmwareStatus(
            raw_version=raw,
            parsed_version=parsed,
            minimum_recommended=minimum,
            is_below_recommended=True,
            supports_monitor=False,
            supports_per_title_cfg=False,
            supports_ftp=False,
            warning_message=warn,
        )

    return FirmwareStatus(
        raw_version=raw,
        parsed_version=parsed,
        minimum_recommended=minimum,
        is_below_recommended=False,
        supports_monitor=True,
        supports_per_title_cfg=True,
        supports_ftp=True,
        warning_message=None,
    )


_PETSCII_KEY_TOKENS: Dict[str, int] = {
    "RETURN": 0x0D,
    "CR": 0x0D,
    "ENTER": 0x0D,
    "CLR": 0x93,
    "CLEAR": 0x93,
    "HOME": 0x13,
    "DEL": 0x14,
    "BS": 0x14,
    "INS": 0x94,
    "UP": 0x91,
    "DOWN": 0x11,
    "LEFT": 0x9D,
    "RIGHT": 0x1D,
    "RUN": 0x83,
    "STOP": 0x03,
}

KERNAL_KEYBUF_ADDR = 0x0277  # $0277-$0280: 10-byte C64 KERNAL keyboard buffer (KEYD)
KERNAL_KEYBUF_LEN_ADDR = 0x00C6  # $00C6: number of chars waiting in keyboard buffer (NDX)
KERNAL_KEYBUF_MAX = 10


def encode_petscii_keys(text: str) -> bytes:
    """Encode an ASCII/token command string into C64 PETSCII keyboard-buffer bytes.

    Supports ``\\r`` / ``\\n`` (both real control chars and literal two-char escapes
    from single-line GUI entries) as PETSCII RETURN (``$0D``), plus optional
    brace tokens such as ``{CLR}``, ``{HOME}``, ``{RETURN}``, ``{UP}``, ``{DOWN}``,
    ``{LEFT}``, ``{RIGHT}``, ``{DEL}``.
    """
    out = bytearray()
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        # Handle literal \r / \n typed into a single-line Entry widget
        if ch == "\\" and i + 1 < n and text[i + 1] in ("r", "n"):
            out.append(0x0D)
            i += 2
            continue
        # Handle {TOKEN} special keys
        if ch == "{":
            end = text.find("}", i + 1)
            if end != -1:
                tok = text[i + 1 : end].strip().upper()
                if tok in _PETSCII_KEY_TOKENS:
                    out.append(_PETSCII_KEY_TOKENS[tok])
                    i = end + 1
                    continue
        if ch in ("\r", "\n"):
            out.append(0x0D)
        else:
            code = ord(ch)
            if 0x61 <= code <= 0x7A:
                # Map ASCII lowercase a-z -> standard unshifted C64 BASIC A-Z ($41-$5A)
                out.append(code - 0x20)
            elif 0x20 <= code <= 0x5F:
                out.append(code)
            elif 0x00 <= code <= 0xFF:
                out.append(code)
        i += 1
    return bytes(out)


class C64UClientError(Exception):
    """Base exception for C64U client operations."""
    pass


class C64UClient:
    """Client for controlling the Commodore 64 Ultimate (C64U) via its HTTP REST API."""

    target_kind: str = "c64u"

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        password: Optional[str] = None,
        timeout: float = 10.0,
        *,
        connect_timeout: float = 3.0,
        read_timeout: Optional[float] = None,
        write_timeout: Optional[float] = None,
        pool_timeout: float = 5.0,
        max_retries: int = 3,
        retry_backoff: float = 0.25,
    ):
        """
        Initialize the C64U REST client.

        Args:
            host: IP address or hostname of the C64U (defaults to env C64U_HOST or 'c64u.local').
            port: REST API port (defaults to env C64U_PORT or 80).
            password: Optional network security password (defaults to env C64U_PASSWORD).
            timeout: Default request timeout in seconds.
            connect_timeout: TCP/mDNS connection timeout in seconds (capped at `timeout`).
            read_timeout: Response read timeout in seconds (defaults to `timeout`).
            write_timeout: Request body write timeout in seconds (defaults to `timeout`).
            pool_timeout: Connection pool timeout in seconds.
            max_retries: Total retry attempts on transient network/502-504 errors (minimum 1).
            retry_backoff: Base linear backoff delay in seconds between retry attempts.
        """
        self.host = host or os.getenv("C64U_HOST", "c64u.local")
        if port is not None:
            self.port = port
        elif os.getenv("C64U_PORT"):
            self.port = int(os.environ["C64U_PORT"])
        else:
            self.port = 80
        self.password = password or os.getenv("C64U_PASSWORD")
        self.timeout = float(timeout)
        self.connect_timeout = min(float(connect_timeout), self.timeout)
        self.read_timeout = float(read_timeout) if read_timeout is not None else self.timeout
        self.write_timeout = float(write_timeout) if write_timeout is not None else self.timeout
        self.pool_timeout = float(pool_timeout)
        self.http_timeout = httpx.Timeout(
            timeout=self.timeout,
            connect=self.connect_timeout,
            read=self.read_timeout,
            write=self.write_timeout,
            pool=self.pool_timeout,
        )
        env_retries = os.getenv("C64U_RETRIES")
        if max_retries == 3 and env_retries:
            try:
                max_retries = int(env_retries)
            except ValueError:
                pass
        self.max_retries = max(1, int(max_retries))
        self.retry_backoff = max(0.0, float(retry_backoff))
        self.base_url = f"http://{self.host}:{self.port}/v1"

    def configure(
        self,
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        password: Optional[str] = None,
        clear_password: bool = False,
    ) -> None:
        """Update C64U target host/IP, port, and optional network password live."""
        if host is not None:
            cleaned = host.strip()
            for prefix in ("http://", "https://"):
                if cleaned.lower().startswith(prefix):
                    cleaned = cleaned[len(prefix):]
            cleaned = cleaned.split("/", 1)[0].strip()
            self.host = cleaned or "c64u.local"
        if port is not None:
            self.port = int(port)
        if clear_password:
            self.password = None
        elif password is not None:
            self.password = password if password != "" else None
        self.base_url = f"http://{self.host}:{self.port}/v1"

    def _headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self.password:
            headers["X-Password"] = self.password
        return headers

    def _resolve_timeout(self, timeout: Optional[Union[float, httpx.Timeout]] = None) -> httpx.Timeout:
        if isinstance(timeout, httpx.Timeout):
            return timeout
        if timeout is None:
            return self.http_timeout
        t = float(timeout)
        return httpx.Timeout(
            timeout=t,
            connect=min(self.connect_timeout, t),
            read=t,
            write=t,
            pool=self.pool_timeout,
        )

    def _new_http_client(self, *, timeout: Optional[Union[float, httpx.Timeout]] = None) -> httpx.Client:
        """Create a direct-LAN IPv4-preferred HTTP client tuned for the C64U's embedded lwIP server.

        - ``trust_env=False`` prevents OS/VPN HTTP proxies from hijacking local LAN/mDNS traffic.
        - ``Connection: close`` ensures the C64U immediately frees its limited lwIP TCP sockets.
        - ``local_address="0.0.0.0"`` forces IPv4 so mDNS (``c64u.local``) doesn't stall on IPv6 AAAA queries.
        - Structured ``httpx.Timeout`` gives independent connect, read, write, and pool bounds.
        """
        eff_timeout = self._resolve_timeout(timeout)
        kwargs: Dict[str, Any] = {
            "timeout": eff_timeout,
            "trust_env": False,
            "headers": {"Connection": "close"},
        }
        # Only force IPv4 transport when host isn't an IPv6 literal and httpx.Client hasn't been mocked
        if ":" not in (self.host or "") and isinstance(httpx.Client, type):
            try:
                kwargs["transport"] = httpx.HTTPTransport(local_address="0.0.0.0")
            except Exception:
                pass
        try:
            return httpx.Client(**kwargs)
        except TypeError:
            return httpx.Client(timeout=eff_timeout)

    def _run_with_retry(
        self,
        op: Any,
        *,
        retries: Optional[int] = None,
        retry_delay: Optional[float] = None,
    ) -> Any:
        """Execute a C64U HTTP operation with bounded retry on transient LAN/Wi-Fi/502-504 hiccups."""
        transient_types = (
            httpx.TimeoutException,
            httpx.ConnectError,
            httpx.RemoteProtocolError,
            httpx.ReadError,
            httpx.WriteError,
            OSError,
        )
        attempts = max(1, self.max_retries if retries is None else (int(retries) + 1))
        backoff = self.retry_backoff if retry_delay is None else max(0.0, float(retry_delay))
        last_exc: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                return op()
            except C64UClientError:
                raise
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (502, 503, 504) and attempt + 1 < attempts:
                    last_exc = exc
                    time.sleep(backoff * (attempt + 1))
                    continue
                raise
            except transient_types as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(backoff * (attempt + 1))
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        raise C64UClientError("C64U request failed unexpectedly")

    @staticmethod
    def _safe_json(res: httpx.Response) -> Dict[str, Any]:
        """Parse a C64U JSON response, falling back gracefully on empty or plain-text HTTP 200 bodies."""
        if not res.content:
            return {"status": "ok"}
        try:
            data = res.json()
            return data if isinstance(data, dict) else {"value": data}
        except Exception:
            txt = (res.text or "").strip()
            return {"version": txt or "ONLINE", "raw": txt}

    def get_info(self) -> Dict[str, Any]:
        """Fetch device information, firmware version, and hardware status (with retries & endpoint fallbacks)."""
        def _attempt() -> Dict[str, Any]:
            last_res: Optional[httpx.Response] = None
            for ep in ("/info", "/version", "/about"):
                with self._new_http_client() as client:
                    res = client.get(f"{self.base_url}{ep}", headers=self._headers())
                    last_res = res
                    if res.status_code in (401, 403):
                        raise C64UClientError(
                            f"Authentication required by C64U at {self.base_url} (HTTP {res.status_code}) — "
                            "verify Network Password in Settings (Ctrl+,)."
                        )
                    if res.status_code == 200:
                        return self._safe_json(res)
                    if res.status_code in (404, 405, 501):
                        continue
                    res.raise_for_status()
            if last_res is not None:
                last_res.raise_for_status()
            raise C64UClientError(f"No supported info endpoint responded at {self.base_url}")

        try:
            return self._run_with_retry(_attempt)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to connect to C64U at {self.base_url}: {e}") from e

    def check_firmware(self, minimum: str = MIN_RECOMMENDED_FIRMWARE) -> FirmwareStatus:
        """Query C64U `/v1/info` via `httpx` and validate the firmware version against 1.2.1."""
        info = self.get_info()
        return check_firmware_version(info, minimum=minimum)

    def run_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        """
        DMA upload and execute a compiled Commodore 64 .prg binary immediately.
        
        Args:
            prg: Raw binary bytes or path to the .prg file.
        """
        data = prg.read_bytes() if isinstance(prg, Path) else (Path(prg).read_bytes() if isinstance(prg, str) else prg)
        url = f"{self.base_url}/runners:run_prg"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.post(url, content=data, headers=self._headers())
                res.raise_for_status()
                return self._safe_json(res) if res.content else {"status": "success", "bytes_sent": len(data)}

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to DMA run PRG: {e}") from e

    def load_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        """DMA load a .prg into memory at its start address without automatic execution."""
        data = prg.read_bytes() if isinstance(prg, Path) else (Path(prg).read_bytes() if isinstance(prg, str) else prg)
        url = f"{self.base_url}/runners:load_prg"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.post(url, content=data, headers=self._headers())
                res.raise_for_status()
                return self._safe_json(res) if res.content else {"status": "success", "bytes_sent": len(data)}

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to DMA load PRG: {e}") from e

    def run_crt(self, crt: Union[bytes, Path, str]) -> Dict[str, Any]:
        """Upload and execute a Cartridge image (.crt)."""
        data = crt.read_bytes() if isinstance(crt, Path) else (Path(crt).read_bytes() if isinstance(crt, str) else crt)
        url = f"{self.base_url}/runners:run_crt"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.post(url, content=data, headers=self._headers())
                res.raise_for_status()
                return self._safe_json(res) if res.content else {"status": "success", "bytes_sent": len(data)}

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to run Cartridge: {e}") from e

    def play_sid(
        self,
        sid: Union[bytes, Path, str],
        song: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Upload a PSID/RSID file and start the Ultimate's built-in SID player.

        Args:
            sid: Raw SID bytes or a path to a .sid file.
            song: Optional one-based subtune number. The SID's default is used
                when this is omitted.
        """
        if song is not None and song < 1:
            raise ValueError("SID song number must be 1 or greater")

        if isinstance(sid, Path):
            data = sid.read_bytes()
            filename = sid.name
        elif isinstance(sid, str):
            path = Path(sid)
            data = path.read_bytes()
            filename = path.name
        else:
            data = sid
            filename = "music.sid"

        headers = self._headers()
        headers.update(
            {
                "Content-Type": "application/octet-stream",
                "Content-Disposition": f'attachment; filename="{filename.replace(chr(34), "_")}"',
            }
        )
        params = {"songnr": str(song)} if song is not None else None
        url = f"{self.base_url}/runners:sidplay"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.post(url, content=data, params=params, headers=headers)
                res.raise_for_status()
                result = self._safe_json(res) if res.content else {"status": "success"}
                errors = result.get("errors", []) if isinstance(result, dict) else []
                if errors:
                    raise C64UClientError("; ".join(str(error) for error in errors))
                if isinstance(result, dict):
                    result.setdefault("bytes_sent", len(data))
                return result

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to play SID on C64U: {e}") from e

    def read_memory(self, address: int, length: int) -> bytes:
        """
        Read a block of memory from the C64 via DMA.
        
        Args:
            address: 16-bit start address in hex/int (e.g. 0x0400 for Screen RAM, 0xD000 for VIC-II).
            length: Number of bytes to read.
        """
        params = {"address": f"{address:04X}", "length": str(length)}
        headers = self._headers()

        def _do() -> bytes:
            with self._new_http_client() as client:
                # Official Ultimate 64 endpoint: /machine:readmem (without underscore)
                url = f"{self.base_url}/machine:readmem"
                res = client.get(url, params=params, headers=headers)
                if res.status_code == 404:
                    # Fallback to alternate naming if on non-standard firmware
                    res = client.get(f"{self.base_url}/machine:read_mem", params=params, headers=headers)
                res.raise_for_status()
                # API returns raw binary data
                return res.content

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to read memory at ${address:04X}: {e}") from e

    def write_memory(self, address: int, data: Union[bytes, List[int], str]) -> Dict[str, Any]:
        """
        Write data directly into C64 memory / registers via DMA.
        
        Args:
            address: 16-bit start address.
            data: Raw bytes, list of integers, or hex string.
        """
        if isinstance(data, list):
            payload = bytes(data)
        elif isinstance(data, str):
            payload = bytes.fromhex(data.replace(" ", "").replace("$", ""))
        else:
            payload = data

        chunk_size = 64
        headers = self._headers()
        try:
            url = f"{self.base_url}/machine:writemem"
            for offset in range(0, len(payload), chunk_size):
                chunk = payload[offset : offset + chunk_size]
                cur_addr = address + offset
                params = {"address": f"{cur_addr:04X}", "data": chunk.hex()}

                def _put(p: Dict[str, str] = params) -> None:
                    with self._new_http_client() as client:
                        res = client.put(url, params=p, headers=headers)
                        res.raise_for_status()

                self._run_with_retry(_put, retries=1)
            return {"status": "success", "bytes_written": len(payload)}
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to write memory at ${address:04X}: {e}") from e

    def reset(self, reboot: bool = False) -> Dict[str, Any]:
        """Reset or reboot the C64 machine."""
        endpoint = "reboot" if reboot else "reset"
        url = f"{self.base_url}/machine:{endpoint}"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.put(url, headers=self._headers())
                res.raise_for_status()
                return {"status": "success", "action": endpoint}

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to {endpoint} machine: {e}") from e

    def pause(self) -> Dict[str, Any]:
        """Pause the 6510 CPU via DMA."""
        url = f"{self.base_url}/machine:pause"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.put(url, headers=self._headers())
                res.raise_for_status()
                return {"status": "paused"}

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to pause machine: {e}") from e

    def resume(self) -> Dict[str, Any]:
        """Resume the 6510 CPU from paused state."""
        url = f"{self.base_url}/machine:resume"

        def _do() -> Dict[str, Any]:
            with self._new_http_client() as client:
                res = client.put(url, headers=self._headers())
                res.raise_for_status()
                return {"status": "resumed"}

        try:
            return self._run_with_retry(_do, retries=1)
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to resume machine: {e}") from e

    def send_keys(self, text: str, delay_ms: int = 40) -> Dict[str, Any]:
        """
        Inject keystrokes directly into the C64 KERNAL keyboard buffer via DMA.

        Writes PETSCII bytes into ``$0277-$0280`` (KEYD) and sets the pending
        character count in ``$00C6`` (NDX), chunked into <=10-byte bursts while
        waiting for the C64 KERNAL to drain the buffer between chunks.

        Args:
            text: String to type (supports PETSCII conversions, ``\\r``/``\\n`` for Return,
                  and brace tokens like ``{CLR}``, ``{HOME}``, ``{RETURN}``).
            delay_ms: Inter-chunk polling/settle delay in milliseconds.
        """
        petscii = encode_petscii_keys(text)
        if not petscii:
            return {"status": "keys_sent", "text": text, "bytes_sent": 0, "chunks": 0, "method": "kernal_dma"}

        poll_s = max(0.015, min(delay_ms / 1000.0, 0.1))
        chunks = 0
        try:
            for offset in range(0, len(petscii), KERNAL_KEYBUF_MAX):
                chunk = petscii[offset : offset + KERNAL_KEYBUF_MAX]
                # Wait briefly for KERNAL to drain previous keys before writing into $0277
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    cur = self.read_memory(KERNAL_KEYBUF_LEN_ADDR, 1)
                    if not cur or cur[0] == 0:
                        break
                    time.sleep(poll_s)

                self.write_memory(KERNAL_KEYBUF_ADDR, chunk)
                self.write_memory(KERNAL_KEYBUF_LEN_ADDR, [len(chunk)])
                chunks += 1

                if offset + KERNAL_KEYBUF_MAX < len(petscii):
                    time.sleep(poll_s)

            return {
                "status": "keys_sent",
                "text": text,
                "bytes_sent": len(petscii),
                "chunks": chunks,
                "method": "kernal_dma",
            }
        except C64UClientError:
            raise
        except Exception as e:
            raise C64UClientError(f"Failed to send keystrokes: {e}") from e


class AsyncC64UClient:
    """Async ``httpx.AsyncClient`` REST client for C64U with structured timeouts and retries.

    Ideal for Python 3.11+ ``asyncio.TaskGroup`` compile/deploy pipelines.
    """

    target_kind: str = "c64u"

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        password: Optional[str] = None,
        timeout: float = 10.0,
        *,
        connect_timeout: float = 3.0,
        read_timeout: Optional[float] = None,
        write_timeout: Optional[float] = None,
        pool_timeout: float = 5.0,
        max_retries: int = 3,
        retry_backoff: float = 0.25,
    ):
        self.host = host or os.getenv("C64U_HOST", "c64u.local")
        if port is not None:
            self.port = int(port)
        elif os.getenv("C64U_PORT"):
            self.port = int(os.environ["C64U_PORT"])
        else:
            self.port = 80
        self.password = password or os.getenv("C64U_PASSWORD")
        self.timeout = float(timeout)
        self.connect_timeout = min(float(connect_timeout), self.timeout)
        self.read_timeout = float(read_timeout) if read_timeout is not None else self.timeout
        self.write_timeout = float(write_timeout) if write_timeout is not None else self.timeout
        self.pool_timeout = float(pool_timeout)
        self.http_timeout = httpx.Timeout(
            timeout=self.timeout,
            connect=self.connect_timeout,
            read=self.read_timeout,
            write=self.write_timeout,
            pool=self.pool_timeout,
        )
        self.max_retries = max(1, int(max_retries))
        self.retry_backoff = max(0.0, float(retry_backoff))
        self.base_url = f"http://{self.host}:{self.port}/v1"
        self._client: Optional[httpx.AsyncClient] = None

    def _headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self.password:
            headers["X-Password"] = self.password
        return headers

    def _new_async_client(self, *, timeout: Optional[Union[float, httpx.Timeout]] = None) -> httpx.AsyncClient:
        eff_timeout = self.http_timeout if timeout is None else timeout
        kwargs: Dict[str, Any] = {
            "timeout": eff_timeout,
            "trust_env": False,
            "headers": {"Connection": "close"},
        }
        if ":" not in (self.host or "") and isinstance(httpx.AsyncClient, type):
            try:
                kwargs["transport"] = httpx.AsyncHTTPTransport(local_address="0.0.0.0")
            except Exception:
                pass
        try:
            return httpx.AsyncClient(**kwargs)
        except TypeError:
            return httpx.AsyncClient(timeout=eff_timeout)

    async def __aenter__(self) -> "AsyncC64UClient":
        self._client = self._new_async_client()
        return self

    async def __aexit__(self, _exc_type, _exc, _tb) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _run_with_retry_async(self, op: Any, *, max_retries: Optional[int] = None) -> Any:
        transient_types = (
            httpx.TimeoutException,
            httpx.ConnectError,
            httpx.RemoteProtocolError,
            httpx.ReadError,
            httpx.WriteError,
            OSError,
        )
        attempts = max(1, self.max_retries if max_retries is None else int(max_retries))
        last_exc: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                return await op()
            except C64UClientError:
                raise
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (502, 503, 504) and attempt + 1 < attempts:
                    last_exc = exc
                    await asyncio.sleep(self.retry_backoff * (attempt + 1))
                    continue
                raise
            except transient_types as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    await asyncio.sleep(self.retry_backoff * (attempt + 1))
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        raise C64UClientError("Async C64U request failed unexpectedly")

    async def _request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> httpx.Response:
        url = f"{self.base_url}{endpoint}"
        headers = {**self._headers(), **kwargs.pop("headers", {})}
        if self._client is not None:
            return await self._client.request(method, url, headers=headers, **kwargs)
        async with self._new_async_client() as client:
            return await client.request(method, url, headers=headers, **kwargs)

    async def get_info(self) -> Dict[str, Any]:
        async def _attempt() -> Dict[str, Any]:
            last_res: Optional[httpx.Response] = None
            for ep in ("/info", "/version", "/about"):
                res = await self._request("GET", ep)
                last_res = res
                if res.status_code in (401, 403):
                    raise C64UClientError(
                        f"Authentication required by C64U at {self.base_url} (HTTP {res.status_code})"
                    )
                if res.status_code == 200:
                    return C64UClient._safe_json(res)
                if res.status_code in (404, 405, 501):
                    continue
                res.raise_for_status()
            if last_res is not None:
                last_res.raise_for_status()
            raise C64UClientError(f"No supported info endpoint responded at {self.base_url}")

        try:
            return await self._run_with_retry_async(_attempt)
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to connect to C64U at {self.base_url}: {exc}") from exc

    async def run_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        data = prg.read_bytes() if isinstance(prg, Path) else (Path(prg).read_bytes() if isinstance(prg, str) else prg)

        async def _do() -> Dict[str, Any]:
            res = await self._request("POST", "/runners:run_prg", content=data)
            res.raise_for_status()
            return C64UClient._safe_json(res) if res.content else {"status": "success", "bytes_sent": len(data)}

        try:
            return await self._run_with_retry_async(_do)
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to DMA run PRG: {exc}") from exc

    async def load_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        data = prg.read_bytes() if isinstance(prg, Path) else (Path(prg).read_bytes() if isinstance(prg, str) else prg)

        async def _do() -> Dict[str, Any]:
            res = await self._request("POST", "/runners:load_prg", content=data)
            res.raise_for_status()
            return C64UClient._safe_json(res) if res.content else {"status": "success", "bytes_sent": len(data)}

        try:
            return await self._run_with_retry_async(_do)
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to DMA load PRG: {exc}") from exc

    async def read_memory(self, address: int, length: int) -> bytes:
        params = {"address": f"{address:04X}", "length": str(length)}

        async def _do() -> bytes:
            res = await self._request("GET", "/machine:readmem", params=params)
            if res.status_code == 404:
                res = await self._request("GET", "/machine:read_mem", params=params)
            res.raise_for_status()
            return res.content

        try:
            return await self._run_with_retry_async(_do)
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to read memory at ${address:04X}: {exc}") from exc

    async def write_memory(self, address: int, data: Union[bytes, List[int], str]) -> Dict[str, Any]:
        if isinstance(data, list):
            payload = bytes(data)
        elif isinstance(data, str):
            payload = bytes.fromhex(data.replace(" ", "").replace("$", ""))
        else:
            payload = data

        chunk_size = 64
        try:
            for offset in range(0, len(payload), chunk_size):
                chunk = payload[offset : offset + chunk_size]
                params = {"address": f"{address + offset:04X}", "data": chunk.hex()}

                async def _put(p: Dict[str, str] = params) -> None:
                    res = await self._request("PUT", "/machine:writemem", params=p)
                    res.raise_for_status()

                await self._run_with_retry_async(_put)
            return {"status": "success", "bytes_written": len(payload)}
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to write memory at ${address:04X}: {exc}") from exc

    async def reset(self, reboot: bool = False) -> Dict[str, Any]:
        endpoint = "reboot" if reboot else "reset"

        async def _do() -> Dict[str, Any]:
            res = await self._request("PUT", f"/machine:{endpoint}")
            res.raise_for_status()
            return {"status": "success", "action": endpoint}

        try:
            return await self._run_with_retry_async(_do)
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to {endpoint} machine: {exc}") from exc

    async def pause(self) -> Dict[str, Any]:
        async def _do() -> Dict[str, Any]:
            res = await self._request("PUT", "/machine:pause")
            res.raise_for_status()
            return {"status": "paused"}

        return await self._run_with_retry_async(_do)

    async def resume(self) -> Dict[str, Any]:
        async def _do() -> Dict[str, Any]:
            res = await self._request("PUT", "/machine:resume")
            res.raise_for_status()
            return {"status": "resumed"}

        return await self._run_with_retry_async(_do)

    async def send_keys(self, text: str, delay_ms: int = 40) -> Dict[str, Any]:
        petscii = encode_petscii_keys(text)
        if not petscii:
            return {"status": "keys_sent", "text": text, "bytes_sent": 0, "chunks": 0, "method": "kernal_dma"}
        poll_s = max(0.015, min(delay_ms / 1000.0, 0.1))
        chunks = 0
        for offset in range(0, len(petscii), KERNAL_KEYBUF_MAX):
            chunk = petscii[offset : offset + KERNAL_KEYBUF_MAX]
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                cur = await self.read_memory(KERNAL_KEYBUF_LEN_ADDR, 1)
                if not cur or cur[0] == 0:
                    break
                await asyncio.sleep(poll_s)
            await self.write_memory(KERNAL_KEYBUF_ADDR, chunk)
            await self.write_memory(KERNAL_KEYBUF_LEN_ADDR, [len(chunk)])
            chunks += 1
            if offset + KERNAL_KEYBUF_MAX < len(petscii):
                await asyncio.sleep(poll_s)
        return {
            "status": "keys_sent",
            "text": text,
            "bytes_sent": len(petscii),
            "chunks": chunks,
            "method": "kernal_dma",
        }

    async def mount_disk(self, drive: str, image_path: Union[str, Path]) -> Dict[str, Any]:
        p = Path(image_path).resolve()
        data = p.read_bytes()
        ext = p.suffix.lstrip(".").lower() or "d64"

        async def _do() -> Dict[str, Any]:
            res = await self._request(
                "POST",
                f"/drives/{drive}:mount",
                params={"type": ext},
                content=data,
            )
            res.raise_for_status()
            return C64UClient._safe_json(res) if res.content else {"status": "mounted", "drive": drive, "image": p.name}

        try:
            return await self._run_with_retry_async(_do)
        except C64UClientError:
            raise
        except Exception as exc:
            raise C64UClientError(f"Failed to mount {p.name} on drive {drive}: {exc}") from exc


__all__ = [
    "AsyncC64UClient",
    "C64UClient",
    "C64UClientError",
    "FirmwareStatus",
    "KERNAL_KEYBUF_ADDR",
    "KERNAL_KEYBUF_LEN_ADDR",
    "KERNAL_KEYBUF_MAX",
    "MIN_RECOMMENDED_FIRMWARE",
    "check_firmware_version",
    "encode_petscii_keys",
    "parse_firmware_version",
]
