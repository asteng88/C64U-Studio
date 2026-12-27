"""
VICE 3.11 Binary Monitor Protocol v2 Deploy Target (`asyncio` streams).

Allows C64U Studio, CLI, MCP agents, and CI pipelines to deploy, execute,
read/write memory, feed keys, and run the **exact same `DeploymentValidator`
validation report** against VICE 3.11 without physical C64U hardware.

Launch VICE with:
    x64sc -binarymonitor -binarymonitoraddress ip4://127.0.0.1:6502

Protocol reference (VICE Binary Monitor API v2):
- Request header (11 bytes):  STX (0x02), API (0x02), uint32 LE body_len, uint32 LE req_id, uint8 cmd_id
- Response header (12 bytes): STX (0x02), API (0x02), uint32 LE body_len, uint8 resp_type, uint8 err_code, uint32 LE req_id
- Unsolicited async events arrive with req_id == 0xFFFFFFFF and are skipped while awaiting a command reply.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from .client import encode_petscii_keys

VICE_BM_STX = 0x02
VICE_BM_API_VERSION = 0x02
VICE_BM_REQ_HEADER = struct.Struct("<BBIIB")
VICE_BM_RESP_HEADER = struct.Struct("<BBIBBI")
VICE_BM_ASYNC_REQ_ID = 0xFFFFFFFF

# VICE Binary Monitor Command IDs
CMD_MEMORY_GET = 0x01
CMD_MEMORY_SET = 0x02
CMD_KEYBOARD_FEED = 0x72
CMD_VICE_INFO = 0x85
CMD_EXIT = 0xAA
CMD_QUIT = 0xBB
CMD_RESET = 0xCC
CMD_AUTOSTART = 0xDD

DEFAULT_VICE_HOST = "127.0.0.1"
DEFAULT_VICE_PORT = 6502


class ViceMonitorError(Exception):
    """Raised on VICE binary monitor protocol, connection, or command errors."""

    def __init__(self, message: str, *, error_code: Optional[int] = None):
        super().__init__(message)
        self.error_code = error_code


def _parse_vice_info_body(body: bytes) -> Dict[str, Any]:
    """Decode `0x85` VICE info response body into a C64U-compatible info dict."""
    info: Dict[str, Any] = {
        "product": "VICE",
        "version": "UNKNOWN",
        "api_version": VICE_BM_API_VERSION,
    }
    if not body:
        return info
    idx = 0
    if idx < len(body):
        maj_len = body[idx]
        idx += 1
        ver_bytes = body[idx : idx + maj_len]
        idx += maj_len
        if ver_bytes:
            info["version"] = ".".join(str(b) for b in ver_bytes[:3]) if len(ver_bytes) >= 2 else str(ver_bytes[0])
    if idx < len(body):
        svn_len = body[idx]
        idx += 1
        svn_bytes = body[idx : idx + svn_len]
        if len(svn_bytes) == 4:
            info["svn_revision"] = struct.unpack("<I", svn_bytes)[0]
        elif svn_bytes:
            info["svn_revision"] = int.from_bytes(svn_bytes, "little")
    return info


class AsyncViceMonitorClient:
    """Async TCP client speaking VICE 3.11 Binary Monitor Protocol v2 via `asyncio` streams."""

    target_kind: str = "vice"

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        timeout: float = 10.0,
        *,
        max_retries: int = 3,
        retry_backoff: float = 0.25,
        on_event: Optional[Callable[[int, bytes], None]] = None,
    ):
        self.host = host or os.getenv("VICE_HOST", DEFAULT_VICE_HOST)
        if port is not None:
            self.port = int(port)
        elif os.getenv("VICE_PORT"):
            self.port = int(os.environ["VICE_PORT"])
        else:
            self.port = DEFAULT_VICE_PORT
        self.timeout = float(timeout)
        self.max_retries = max(1, int(max_retries))
        self.retry_backoff = max(0.0, float(retry_backoff))
        self.on_event = on_event

        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._req_id: int = 1
        self._lock = asyncio.Lock()
        self._temp_files: List[Path] = []
        self.async_events: List[Tuple[int, bytes]] = []

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        if self.is_connected:
            return
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port),
                    timeout=self.timeout,
                )
                return
            except (OSError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries:
                    await asyncio.sleep(self.retry_backoff * (attempt + 1))
        raise ViceMonitorError(
            f"Failed to connect to VICE binary monitor at {self.host}:{self.port}: {last_exc}"
        ) from last_exc

    async def close(self) -> None:
        writer = self._writer
        self._writer = None
        self._reader = None
        if writer is not None:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
            except Exception:
                pass
        for tf in self._temp_files:
            try:
                tf.unlink(missing_ok=True)
            except OSError:
                pass
        self._temp_files.clear()

    async def __aenter__(self) -> "AsyncViceMonitorClient":
        await self.connect()
        return self

    async def __aexit__(self, _exc_type, _exc, _tb) -> None:
        await self.close()

    def _next_req_id(self) -> int:
        rid = self._req_id
        self._req_id = (self._req_id + 1) & 0xFFFFFFFE
        if self._req_id == 0:
            self._req_id = 1
        return rid

    async def _send_command(self, cmd_id: int, body: bytes = b"") -> Tuple[int, bytes]:
        async with self._lock:
            if not self.is_connected:
                await self.connect()
            assert self._reader is not None and self._writer is not None

            req_id = self._next_req_id()
            packet = VICE_BM_REQ_HEADER.pack(
                VICE_BM_STX,
                VICE_BM_API_VERSION,
                len(body),
                req_id,
                cmd_id,
            ) + body

            try:
                self._writer.write(packet)
                await asyncio.wait_for(self._writer.drain(), timeout=self.timeout)
            except (OSError, asyncio.TimeoutError) as exc:
                await self.close()
                raise ViceMonitorError(f"Failed sending VICE command 0x{cmd_id:02X}: {exc}") from exc

            # Loop past unsolicited async events (req_id == 0xFFFFFFFF)
            while True:
                try:
                    hdr = await asyncio.wait_for(
                        self._reader.readexactly(VICE_BM_RESP_HEADER.size),
                        timeout=self.timeout,
                    )
                    stx, _api, body_len, resp_type, err_code, resp_req_id = VICE_BM_RESP_HEADER.unpack(hdr)
                    if stx != VICE_BM_STX:
                        raise ViceMonitorError(f"Invalid VICE binary monitor STX byte: 0x{stx:02X}")
                    resp_body = (
                        await asyncio.wait_for(self._reader.readexactly(body_len), timeout=self.timeout)
                        if body_len > 0
                        else b""
                    )
                except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError) as exc:
                    await self.close()
                    raise ViceMonitorError(
                        f"Lost connection reading VICE reply for 0x{cmd_id:02X}: {exc}"
                    ) from exc

                if resp_req_id == VICE_BM_ASYNC_REQ_ID:
                    self.async_events.append((resp_type, resp_body))
                    if len(self.async_events) > 64:
                        del self.async_events[:-64]
                    if self.on_event is not None:
                        try:
                            self.on_event(resp_type, resp_body)
                        except Exception:
                            pass
                    continue

                if resp_req_id != req_id:
                    continue

                if err_code != 0x00:
                    raise ViceMonitorError(
                        f"VICE command 0x{cmd_id:02X} failed with error code 0x{err_code:02X}",
                        error_code=err_code,
                    )
                return resp_type, resp_body

    async def get_info(self) -> Dict[str, Any]:
        """Query VICE emulator version via `CMD_VICE_INFO` (`0x85`)."""
        _, body = await self._send_command(CMD_VICE_INFO)
        info = _parse_vice_info_body(body)
        info["host"] = self.host
        info["port"] = self.port
        return info

    async def read_memory(
        self,
        address: int,
        length: int,
        *,
        memspace: int = 0,
        bank_id: int = 0,
        side_effects: bool = False,
    ) -> bytes:
        """Read `length` bytes starting at `address` (VICE end address is inclusive)."""
        if length <= 0:
            return b""
        addr = int(address) & 0xFFFF
        remaining = int(length)
        out = bytearray()
        while remaining > 0:
            chunk_len = min(remaining, 0x10000 - addr, 0x4000)
            end_addr = addr + chunk_len - 1
            body = struct.pack(
                "<BHHBH",
                1 if side_effects else 0,
                addr,
                end_addr,
                memspace & 0xFF,
                bank_id & 0xFFFF,
            )
            _, resp_body = await self._send_command(CMD_MEMORY_GET, body)
            if len(resp_body) >= 2:
                reported = struct.unpack("<H", resp_body[:2])[0]
                out.extend(resp_body[2 : 2 + reported])
            else:
                out.extend(resp_body)
            addr = (addr + chunk_len) & 0xFFFF
            remaining -= chunk_len
        return bytes(out)

    async def write_memory(
        self,
        address: int,
        data: Union[bytes, bytearray, List[int], str],
        *,
        memspace: int = 0,
        bank_id: int = 0,
        side_effects: bool = False,
    ) -> Dict[str, Any]:
        """Write bytes into VICE memory via `CMD_MEMORY_SET` (`0x02`)."""
        if isinstance(data, list):
            payload = bytes(data)
        elif isinstance(data, str):
            payload = bytes.fromhex(data.replace(" ", "").replace("$", ""))
        else:
            payload = bytes(data)
        if not payload:
            return {"status": "success", "bytes_written": 0}
        addr = int(address) & 0xFFFF
        offset = 0
        while offset < len(payload):
            chunk_len = min(len(payload) - offset, 0x10000 - addr, 0x4000)
            chunk = payload[offset : offset + chunk_len]
            end_addr = addr + len(chunk) - 1
            body = struct.pack(
                "<BHHBH",
                1 if side_effects else 0,
                addr,
                end_addr,
                memspace & 0xFF,
                bank_id & 0xFFFF,
            ) + chunk
            await self._send_command(CMD_MEMORY_SET, body)
            addr = (addr + chunk_len) & 0xFFFF
            offset += chunk_len
        return {"status": "success", "bytes_written": len(payload)}

    async def autostart(
        self,
        path: Union[str, Path],
        *,
        run: bool = True,
        file_index: int = 0,
    ) -> Dict[str, Any]:
        """Autostart a `.prg`, `.d64`, `.d81`, `.tap`, or `.crt` via `CMD_AUTOSTART` (`0xDD`)."""
        target = Path(path).resolve()
        path_bytes = str(target).encode("utf-8")
        if len(path_bytes) > 255:
            raise ViceMonitorError(f"Autostart path exceeds 255-byte VICE limit: {target}")
        body = struct.pack("<BHB", 1 if run else 0, file_index & 0xFFFF, len(path_bytes)) + path_bytes
        await self._send_command(CMD_AUTOSTART, body)
        if run:
            await self.resume()
        return {"status": "success", "path": str(target), "run": run}

    async def run_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        """Deploy and execute a `.prg` in VICE 3.11 via `CMD_AUTOSTART` + `CMD_EXIT`."""
        if isinstance(prg, (str, Path)):
            p = Path(prg).resolve()
            if not p.is_file():
                raise ViceMonitorError(f"PRG file not found: {p}")
            res = await self.autostart(p, run=True)
            res["bytes_sent"] = p.stat().st_size
            return res

        data = bytes(prg)
        fd, raw_path = tempfile.mkstemp(prefix="c64u_vice_", suffix=".prg")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            tmp_path = Path(raw_path)
            self._temp_files.append(tmp_path)
            res = await self.autostart(tmp_path, run=True)
            res["bytes_sent"] = len(data)
            return res
        except Exception:
            try:
                Path(raw_path).unlink(missing_ok=True)
            except OSError:
                pass
            raise

    async def load_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        """Load a `.prg` directly into RAM at its 2-byte little-endian load address without executing."""
        data = Path(prg).read_bytes() if isinstance(prg, (str, Path)) else bytes(prg)
        if len(data) < 3:
            raise ViceMonitorError("PRG binary is too short (< 3 bytes)")
        load_addr = data[0] | (data[1] << 8)
        await self.write_memory(load_addr, data[2:])
        return {"status": "success", "load_address": load_addr, "bytes_sent": len(data)}

    async def mount_disk(self, image_path: Union[str, Path], *, autostart: bool = True) -> Dict[str, Any]:
        """Attach/autostart a `.d64` or `.d81` disk image in VICE."""
        return await self.autostart(image_path, run=autostart, file_index=0)

    async def reset(self, hard: bool = False) -> Dict[str, Any]:
        await self._send_command(CMD_RESET, struct.pack("<B", 1 if hard else 0))
        return {"status": "success", "action": "hard_reset" if hard else "reset"}

    async def pause(self) -> Dict[str, Any]:
        # Issuing VICE_INFO enters/confirms monitor pause cleanly in binary monitor v2
        await self._send_command(CMD_VICE_INFO)
        return {"status": "paused"}

    async def resume(self) -> Dict[str, Any]:
        await self._send_command(CMD_EXIT)
        return {"status": "resumed"}

    async def quit(self) -> Dict[str, Any]:
        await self._send_command(CMD_QUIT)
        await self.close()
        return {"status": "quit"}

    async def send_keys(self, text: str) -> Dict[str, Any]:
        petscii = encode_petscii_keys(text)
        if not petscii:
            return {"status": "keys_sent", "text": text, "bytes_sent": 0, "method": "vice_keyboard_feed"}
        # VICE keyboard feed length byte is uint8 (max 255)
        for off in range(0, len(petscii), 255):
            chunk = petscii[off : off + 255]
            await self._send_command(CMD_KEYBOARD_FEED, struct.pack("<B", len(chunk)) + chunk)
        return {"status": "keys_sent", "text": text, "bytes_sent": len(petscii), "method": "vice_keyboard_feed"}


class ViceDeployClient:
    """Synchronous duck-typed twin of `C64UClient` backed by `AsyncViceMonitorClient`.

    Runs its own background `asyncio` event loop thread so it works cleanly inside
    sync scripts, pytest, CLI commands, MCP servers, and Tkinter IDE threads.
    """

    target_kind: str = "vice"

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        timeout: float = 10.0,
        *,
        max_retries: int = 3,
        retry_backoff: float = 0.25,
    ):
        self._async = AsyncViceMonitorClient(
            host=host,
            port=port,
            timeout=timeout,
            max_retries=max_retries,
            retry_backoff=retry_backoff,
        )
        self.host = self._async.host
        self.port = self._async.port
        self.timeout = self._async.timeout
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and not self._loop.is_closed() and self._thread is not None and self._thread.is_alive():
                return self._loop
            ready = threading.Event()

            def _runner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    loop.close()

            self._thread = threading.Thread(target=_runner, name="c64u-vice-loop", daemon=True)
            self._thread.start()
            ready.wait(timeout=5.0)
            assert self._loop is not None
            return self._loop

    def _run(self, coro: Any) -> Any:
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        return fut.result(timeout=max(self.timeout * 2 + 2.0, 5.0))

    def get_info(self) -> Dict[str, Any]:
        return self._run(self._async.get_info())

    def read_memory(self, address: int, length: int) -> bytes:
        return self._run(self._async.read_memory(address, length))

    def write_memory(self, address: int, data: Union[bytes, bytearray, List[int], str]) -> Dict[str, Any]:
        return self._run(self._async.write_memory(address, data))

    def autostart(self, path: Union[str, Path], *, run: bool = True, file_index: int = 0) -> Dict[str, Any]:
        return self._run(self._async.autostart(path, run=run, file_index=file_index))

    def run_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        return self._run(self._async.run_prg(prg))

    def load_prg(self, prg: Union[bytes, Path, str]) -> Dict[str, Any]:
        return self._run(self._async.load_prg(prg))

    def mount_disk(self, image_path: Union[str, Path], *, autostart: bool = True) -> Dict[str, Any]:
        return self._run(self._async.mount_disk(image_path, autostart=autostart))

    def reset(self, reboot: bool = False) -> Dict[str, Any]:
        return self._run(self._async.reset(hard=reboot))

    def pause(self) -> Dict[str, Any]:
        return self._run(self._async.pause())

    def resume(self) -> Dict[str, Any]:
        return self._run(self._async.resume())

    def quit(self) -> Dict[str, Any]:
        try:
            return self._run(self._async.quit())
        finally:
            self.close()

    def send_keys(self, text: str, delay_ms: int = 0) -> Dict[str, Any]:
        res = self._run(self._async.send_keys(text))
        if delay_ms > 0:
            time.sleep(min(delay_ms / 1000.0, 0.25))
        return res

    def close(self) -> None:
        with self._lock:
            loop = self._loop
            thread = self._thread
            self._loop = None
            self._thread = None
        if loop is not None and not loop.is_closed():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._async.close(), loop)
                fut.result(timeout=2.0)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def __enter__(self) -> "ViceDeployClient":
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()


def find_vice_binary(preferred: Optional[str] = None) -> Optional[Path]:
    """Locate VICE's `x64sc` binary from `preferred`, `VICE_BIN`, `PATH`, or common install locations."""
    for cand in (preferred, os.getenv("VICE_BIN")):
        if cand:
            p = Path(cand).expanduser()
            if p.is_file():
                return p.resolve()
            hit = shutil.which(cand)
            if hit:
                return Path(hit).resolve()

    for name in ("x64sc", "x64sc.exe", "x64", "x64.exe"):
        hit = shutil.which(name)
        if hit:
            return Path(hit).resolve()

    common: List[Path] = []
    if os.name == "nt":
        for pf in (os.getenv("ProgramFiles"), os.getenv("ProgramFiles(x86)"), os.getenv("LOCALAPPDATA")):
            if pf:
                root = Path(pf)
                for pat in ("GTK3VICE*/bin/x64sc.exe", "VICE*/bin/x64sc.exe", "VICE*/x64sc.exe"):
                    common.extend(sorted(root.glob(pat), reverse=True))
    else:
        common.extend(
            [
                Path("/opt/homebrew/bin/x64sc"),
                Path("/usr/local/bin/x64sc"),
                Path("/usr/bin/x64sc"),
                Path("/Applications/VICE/x64sc.app/Contents/MacOS/x64sc"),
            ]
        )
    for cand in common:
        if cand.is_file():
            return cand.resolve()
    return None


def launch_vice_monitor(
    *,
    host: str = DEFAULT_VICE_HOST,
    port: int = DEFAULT_VICE_PORT,
    vice_bin: Optional[str] = None,
    headless: bool = False,
    extra_args: Optional[List[str]] = None,
) -> subprocess.Popen[bytes]:
    """Launch `x64sc` configured with VICE Binary Monitor on `ip4://<host>:<port>`."""
    exe = find_vice_binary(vice_bin)
    if exe is None:
        raise FileNotFoundError(
            "VICE (x64sc) not found. Install VICE 3.11+ or set VICE_BIN in your environment / c64u_studio.toml."
        )
    cmd = [
        str(exe),
        "-binarymonitor",
        "-binarymonitoraddress",
        f"ip4://{host}:{port}",
    ]
    if headless:
        cmd.extend(["-sounddev", "dummy", "-warp"])
    if extra_args:
        cmd.extend(extra_args)
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


__all__ = [
    "AsyncViceMonitorClient",
    "CMD_AUTOSTART",
    "CMD_EXIT",
    "CMD_KEYBOARD_FEED",
    "CMD_MEMORY_GET",
    "CMD_MEMORY_SET",
    "CMD_QUIT",
    "CMD_RESET",
    "CMD_VICE_INFO",
    "DEFAULT_VICE_HOST",
    "DEFAULT_VICE_PORT",
    "VICE_BM_API_VERSION",
    "VICE_BM_ASYNC_REQ_ID",
    "VICE_BM_STX",
    "ViceDeployClient",
    "ViceMonitorError",
    "find_vice_binary",
    "launch_vice_monitor",
]
