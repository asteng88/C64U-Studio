"""
Hardware-free tests covering:
1. Commodore 1581 `.d81` disk image reader/writer (80 tracks × 40 sectors = 819,200 bytes)
2. Per-title `.cfg` drive/SID/cartridge profiles + stdlib `tomllib` config loading
3. `pyftpdlib` build-output FTP server (`list_build_artifacts`, `set_root_dir`, MCP `c64_ftp_server`)
4. VICE 3.11 `asyncio` Binary Monitor Protocol v2 client + mock TCP server + `DeploymentValidator`
5. Python 3.11+ `httpx.Timeout` / retries, `AsyncC64UClient`, and `asyncio.TaskGroup` parallel pipeline
"""

from __future__ import annotations

import asyncio
import ftplib
import json
import struct
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from c64u_studio.client import AsyncC64UClient, C64UClient
from c64u_studio.compiler import CompilationResult
from c64u_studio.d81 import (
    D81_BAM1_SECTOR,
    D81_BAM2_SECTOR,
    D81_HEADER_SECTOR,
    D81_HEADER_TRACK,
    D81_SECTORS_PER_TRACK,
    D81_SIZE,
    D81_TRACKS,
    create_d81,
    read_d81,
    read_d81_file,
    save_prg_to_d81,
    track_sector_to_offset,
)
from c64u_studio.env import get_studio_config, load_toml_config
from c64u_studio.ftp_server import C64StudioFTPServer
from c64u_studio.pipeline import package_artifacts_parallel, run_compile_and_deploy_parallel
from c64u_studio.release_packager import package_release
from c64u_studio.server import MCPServerHandler, create_tool_definitions
from c64u_studio.title_config import TitleConfig, infer_title_config, parse_title_cfg, write_title_config
from c64u_studio.validation_report import DeploymentValidator
from c64u_studio.vice_client import (
    CMD_AUTOSTART,
    CMD_EXIT,
    CMD_KEYBOARD_FEED,
    CMD_MEMORY_GET,
    CMD_MEMORY_SET,
    CMD_RESET,
    CMD_VICE_INFO,
    VICE_BM_API_VERSION,
    VICE_BM_ASYNC_REQ_ID,
    VICE_BM_REQ_HEADER,
    VICE_BM_RESP_HEADER,
    VICE_BM_STX,
    AsyncViceMonitorClient,
    ViceDeployClient,
)


# ---------------------------------------------------------------------------
# 1. In-process mock VICE 3.11 Binary Monitor Protocol v2 asyncio TCP server
# ---------------------------------------------------------------------------


class _MockViceBinaryMonitorServer:
    """Minimal VICE 3.11 binary monitor v2 server for hardware-free asyncio & CI tests."""

    def __init__(self, *, inject_async_event: bool = True):
        self.memory = bytearray(65536)
        # Seed Screen RAM ($0400) with "READY." in screen codes
        ready_codes = bytes([18, 5, 1, 4, 25, 46])  # R E A D Y .
        self.memory[0x0400 : 0x0400 + len(ready_codes)] = ready_codes
        self.memory[0x0400 + len(ready_codes) : 0x0400 + 1000] = b"\x20" * (1000 - len(ready_codes))
        # Seed Color RAM ($D800) with light blue (14)
        self.memory[0xD800 : 0xD800 + 1000] = b"\x0e" * 1000
        # Seed VIC-II defaults
        self.memory[0xD011] = 0x1B
        self.memory[0xD020] = 0x0E
        self.memory[0xD021] = 0x06

        self.autostarted: list[tuple[bool, int, str]] = []
        self.keyboard_fed: list[bytes] = []
        self.resets: list[int] = []
        self.exited: int = 0
        self.inject_async_event = inject_async_event
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = int(sock.getsockname()[1])
        return self.port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _send_resp(
        self,
        writer: asyncio.StreamWriter,
        resp_type: int,
        body: bytes,
        req_id: int,
        err: int = 0x00,
    ) -> None:
        hdr = VICE_BM_RESP_HEADER.pack(VICE_BM_STX, VICE_BM_API_VERSION, len(body), resp_type, err, req_id)
        writer.write(hdr + body)
        await writer.drain()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                try:
                    hdr = await reader.readexactly(VICE_BM_REQ_HEADER.size)
                except asyncio.IncompleteReadError:
                    break
                stx, _api, body_len, req_id, cmd_id = VICE_BM_REQ_HEADER.unpack(hdr)
                assert stx == VICE_BM_STX
                body = await reader.readexactly(body_len) if body_len > 0 else b""

                # Periodically inject unsolicited async event (0xFFFFFFFF) before reply
                if self.inject_async_event and cmd_id == CMD_VICE_INFO:
                    await self._send_resp(writer, 0x62, b"\x00\x00", VICE_BM_ASYNC_REQ_ID, 0x00)

                if cmd_id == CMD_VICE_INFO:
                    # 4-byte version tuple (3.11.0.0) + 4-byte SVN revision
                    ver_payload = bytes([4, 3, 11, 0, 0, 4]) + struct.pack("<I", 45678)
                    await self._send_resp(writer, CMD_VICE_INFO, ver_payload, req_id)
                elif cmd_id == CMD_MEMORY_GET:
                    _fx, start_addr, end_addr, _ms, _bank = struct.unpack("<BHHBH", body)
                    data = bytes(self.memory[start_addr : end_addr + 1])
                    await self._send_resp(writer, CMD_MEMORY_GET, struct.pack("<H", len(data)) + data, req_id)
                elif cmd_id == CMD_MEMORY_SET:
                    _fx, start_addr, end_addr, _ms, _bank = struct.unpack("<BHHBH", body[:8])
                    payload = body[8:]
                    self.memory[start_addr : end_addr + 1] = payload
                    await self._send_resp(writer, CMD_MEMORY_SET, b"", req_id)
                elif cmd_id == CMD_AUTOSTART:
                    run_flag, file_idx, path_len = struct.unpack("<BHB", body[:4])
                    path_str = body[4 : 4 + path_len].decode("utf-8")
                    self.autostarted.append((bool(run_flag), file_idx, path_str))
                    await self._send_resp(writer, CMD_AUTOSTART, b"", req_id)
                elif cmd_id == CMD_KEYBOARD_FEED:
                    slen = body[0]
                    self.keyboard_fed.append(body[1 : 1 + slen])
                    await self._send_resp(writer, CMD_KEYBOARD_FEED, b"", req_id)
                elif cmd_id == CMD_RESET:
                    self.resets.append(body[0])
                    await self._send_resp(writer, CMD_RESET, b"", req_id)
                elif cmd_id == CMD_EXIT:
                    self.exited += 1
                    await self._send_resp(writer, CMD_EXIT, b"", req_id)
                else:
                    await self._send_resp(writer, cmd_id, b"", req_id, err=0x8F)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 2. Commodore 1581 `.d81` disk image tests
# ---------------------------------------------------------------------------


def test_d81_geometry_header_and_dual_bam():
    raw = create_d81(disk_name="EPIC 64", disk_id="E6")
    assert len(raw) == D81_SIZE == 819_200
    assert D81_TRACKS == 80
    assert D81_SECTORS_PER_TRACK == 40
    assert track_sector_to_offset(1, 0) == 0
    assert track_sector_to_offset(80, 39) == D81_SIZE - 256

    hdr_off = track_sector_to_offset(D81_HEADER_TRACK, D81_HEADER_SECTOR)
    assert raw[hdr_off + 0] == 40
    assert raw[hdr_off + 1] == 3
    assert raw[hdr_off + 2] == 0x44  # 'D'
    assert raw[hdr_off + 25 : hdr_off + 27] == b"3D"

    bam1_off = track_sector_to_offset(D81_HEADER_TRACK, D81_BAM1_SECTOR)
    bam2_off = track_sector_to_offset(D81_HEADER_TRACK, D81_BAM2_SECTOR)
    assert bam1_off < bam2_off
    # Track 40 has sectors 0,1,2,3 allocated -> 36 free
    t40_entry = bam1_off + 0x10 + (40 - 1) * 6
    assert raw[t40_entry] == 36
    assert (raw[t40_entry + 1] & 0x0F) == 0x00

    disk = read_d81(raw)
    assert disk.disk_name == "EPIC 64"
    assert disk.disk_id == "E6"
    assert disk.dos_type == "3D"
    assert disk.blocks_free() == 79 * 40


def test_d81_multi_file_directory_chain_and_large_file(tmp_path):
    # 12 files -> spans 2 directory sectors (T40 S3 -> T40 S4), plus a >64KB asset spanning multiple tracks
    files = [(f"FILE{i:02d}", struct.pack("<H", 0x0801) + bytes([i]) * (200 + i * 17)) for i in range(11)]
    big_payload = bytes((i * 37) & 0xFF for i in range(70_000))
    files.append(("BIGDATA", big_payload, "SEQ"))

    raw = create_d81(disk_name="MULTIDISK", files=files)
    assert len(raw) == D81_SIZE
    disk = read_d81(raw)
    assert len(disk.entries) == 12
    assert disk.find_file("FILE10") is not None
    assert disk.find_file("BIGDATA").file_type == "SEQ"

    name, extracted = read_d81_file(raw, "BIGDATA")
    assert name == "BIGDATA"
    assert extracted == big_payload

    # save_prg_to_d81 writes sibling .cfg configured with Drive Type=1581
    prg = tmp_path / "epic64.prg"
    prg.write_bytes(struct.pack("<H", 0x0801) + b"\x00\x00\x00\x60")
    out_d81 = save_prg_to_d81(prg, write_cfg=True)
    assert out_d81.is_file() and out_d81.stat().st_size == D81_SIZE
    sib_cfg = out_d81.with_suffix(".cfg")
    assert sib_cfg.is_file()
    parsed = parse_title_cfg(sib_cfg.read_text(encoding="utf-8"))
    assert parsed["Drive A Settings"]["Drive"] == "Enabled"
    assert parsed["Drive A Settings"]["Drive Type"] == "1581"
    assert parsed["Drive A Settings"]["Drive Bus ID"] == "8"


def test_release_packager_ships_both_d64_and_d81(tmp_path):
    prg = tmp_path / "starforce.prg"
    prg.write_bytes(struct.pack("<H", 0x0801) + b"\xEA" * 64)
    res = package_release(prg, version="1.0", include_d64=True, include_d81=True, include_crt=True, include_cfg=True)
    assert res.ok is True
    with zipfile.ZipFile(res.zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "starforce.prg" in names
        assert "starforce.d64" in names
        assert "starforce.d81" in names
        assert "starforce.crt" in names
        assert "starforce.cfg" in names
        assert len(zf.read("starforce.d81")) == D81_SIZE
        assert "1581" in zf.read("README.txt").decode("utf-8")


# ---------------------------------------------------------------------------
# 3. Per-title `.cfg` drive profiles & Python 3.11 stdlib `tomllib`
# ---------------------------------------------------------------------------


def test_title_config_drive_sid_cartridge_and_tomllib(tmp_path):
    toml_file = tmp_path / "c64u_title.toml"
    toml_file.write_text(
        """
title = "TURBO RUNNER"
video_standard = "NTSC"

[sid]
model = "8580"
address = "$D400"
second_sid_address = "$D420"

[drive]
type = "1581"
bus_id = 9
rom = "1581.rom"
drive_b_enabled = true
drive_b_type = "1541"
drive_b_bus_id = 10
soft_iec_enabled = true

[cartridge]
preference = "EasyFlash"
rom = "custom.crt"
reu_enabled = true
reu_size = "2 MB"
""",
        encoding="utf-8",
    )
    src = tmp_path / "runner.asm"
    src.write_text("; sample\n", encoding="utf-8")

    cfg = infer_title_config(source_path=src)
    assert cfg.title == "TURBO RUNNER"
    assert cfg.video_standard == "NTSC"
    assert cfg.sid_model == "8580"
    assert cfg.drive_a_type == "1581"
    assert cfg.drive_a_bus_id == 9
    assert cfg.drive_b_enabled is True
    assert cfg.soft_iec_enabled is True
    assert cfg.cartridge_rom == "custom.crt"

    parsed = parse_title_cfg(cfg.render_cfg())
    assert parsed["Drive A Settings"]["Drive Type"] == "1581"
    assert parsed["Drive A Settings"]["Drive Bus ID"] == "9"
    assert parsed["Drive A Settings"]["ROM for 1581 mode"] == "1581.rom"
    assert parsed["Drive B Settings"]["Drive Bus ID"] == "10"
    assert parsed["Software IEC Settings"]["IEC Drive"] == "Enabled"
    assert parsed["C64 and Cartridge Settings"]["Custom Cartridge"] == "custom.crt"
    assert parsed["UltiSID Configuration"]["UltiSID 1 Combined Waveforms"] == "8580"

    # write_title_config automatically selects 1581 for .d81
    d81_path = tmp_path / "diskgame.d81"
    d81_path.write_bytes(b"")
    cfg_out = write_title_config(d81_path)
    d81_parsed = parse_title_cfg(cfg_out.read_text(encoding="utf-8"))
    assert d81_parsed["Drive A Settings"]["Drive Type"] == "1581"


def test_env_load_toml_config_and_precedence(tmp_path, monkeypatch):
    cfg_file = tmp_path / "c64u_studio.toml"
    cfg_file.write_text(
        """
[c64u]
host = "10.0.0.64"
port = 8080
timeout = 4.5
retries = 5

[vice]
host = "127.0.0.1"
port = 6510

[ftp]
server_port = 2221
""",
        encoding="utf-8",
    )
    loaded = load_toml_config(cfg_file)
    assert loaded["c64u"]["host"] == "10.0.0.64"
    assert loaded["vice"]["port"] == 6510

    monkeypatch.delenv("C64U_HOST", raising=False)
    monkeypatch.delenv("C64U_TIMEOUT", raising=False)
    monkeypatch.setenv("C64U_PORT", "9090")  # Env must override TOML
    eff = get_studio_config(search_dir=tmp_path)
    assert eff["c64u_host"] == "10.0.0.64"
    assert eff["c64u_port"] == 9090
    assert eff["c64u_timeout"] == 4.5
    assert eff["c64u_retries"] == 5
    assert eff["vice_port"] == 6510
    assert eff["ftp_server_port"] == 2221


# ---------------------------------------------------------------------------
# 4. `pyftpdlib` build-output FTP server & MCP tool
# ---------------------------------------------------------------------------


def test_ftp_server_serves_build_artifacts_and_switches_root(tmp_path):
    dir_a = tmp_path / "build_a"
    dir_b = tmp_path / "build_b"
    dir_a.mkdir()
    dir_b.mkdir()
    (dir_a / "demo.prg").write_bytes(b"\x01\x08\x60")
    (dir_a / "demo.d81").write_bytes(b"\x00" * 16)
    (dir_a / "demo.cfg").write_text("[Drive A Settings]\nDrive Type=1581\n", encoding="utf-8")
    (dir_a / "ignore.tmp").write_text("ignored", encoding="utf-8")
    (dir_b / "next.d64").write_bytes(b"\xAA" * 32)

    with C64StudioFTPServer(dir_a, host="127.0.0.1", port=0, lan_only=True) as srv:
        names = {item["name"] for item in srv.list_build_artifacts()}
        assert names == {"demo.prg", "demo.d81", "demo.cfg"}

        ftp = ftplib.FTP()
        ftp.connect("127.0.0.1", srv.actual_port, timeout=5)
        ftp.login()
        listed = set(ftp.nlst())
        assert {"demo.prg", "demo.d81", "demo.cfg"}.issubset(listed)
        buf = bytearray()
        ftp.retrbinary("RETR demo.prg", buf.extend)
        assert bytes(buf) == b"\x01\x08\x60"
        ftp.quit()

        st = srv.set_root_dir(dir_b)
        assert st.root_dir == dir_b.resolve()
        assert {item["name"] for item in srv.list_build_artifacts()} == {"next.d64"}

    # MCP c64_ftp_server lifecycle
    tool_names = {t["name"] for t in create_tool_definitions()}
    assert "c64_ftp_server" in tool_names
    handler = MCPServerHandler()
    started = json.loads(
        handler.execute_tool("c64_ftp_server", {"action": "start", "root_dir": str(dir_a), "host": "127.0.0.1", "port": 0})
    )
    try:
        assert started["running"] is True
        assert started["url"].startswith("ftp://127.0.0.1:")
        status = json.loads(handler.execute_tool("c64_ftp_server", {"action": "status"}))
        assert status["running"] is True
        assert any(a["name"] == "demo.d81" for a in status["artifacts"])
    finally:
        stopped = json.loads(handler.execute_tool("c64_ftp_server", {"action": "stop"}))
        assert stopped["running"] is False


# ---------------------------------------------------------------------------
# 5. VICE 3.11 Asyncio Binary Monitor & hardware-free Validation Report
# ---------------------------------------------------------------------------


def test_vice_binary_monitor_async_and_validation_report(tmp_path):
    prg = tmp_path / "hello.prg"
    prg.write_bytes(struct.pack("<H", 0x0810) + b"\xA9\x01\x8D\x20\xD0\x60")

    async def _run() -> None:
        mock = _MockViceBinaryMonitorServer(inject_async_event=True)
        port = await mock.start()
        try:
            async with AsyncViceMonitorClient(host="127.0.0.1", port=port, timeout=3.0) as vc:
                info = await vc.get_info()
                assert info["product"] == "VICE"
                assert info["version"].startswith("3.11")
                # Unsolicited 0xFFFFFFFF event was skipped and recorded
                assert len(vc.async_events) >= 1

                await vc.write_memory(0xC000, b"\xDE\xAD\xBE\xEF")
                got = await vc.read_memory(0xC000, 4)
                assert got == b"\xDE\xAD\xBE\xEF"

                await vc.run_prg(prg)
                assert len(mock.autostarted) == 1
                assert mock.autostarted[0][0] is True
                assert mock.exited == 1

                await vc.send_keys("RUN\r")
                assert mock.keyboard_fed == [b"RUN\r"]

                await vc.reset(hard=False)
                assert mock.resets == [0]
        finally:
            await mock.stop()

    asyncio.run(_run())

    # End-to-end DeploymentValidator via sync ViceDeployClient (zero hardware!)
    async def _start_mock_for_sync():
        m = _MockViceBinaryMonitorServer(inject_async_event=True)
        await m.start()
        return m

    loop = asyncio.new_event_loop()
    mock = loop.run_until_complete(_start_mock_for_sync())
    import threading

    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    try:
        with ViceDeployClient(host="127.0.0.1", port=mock.port, timeout=3.0) as vdc:
            res = vdc.run_prg(prg)
            validator = DeploymentValidator(state_file=tmp_path / "vice_state.json")
            report = validator.validate_deployment(
                client=vdc,
                source_name="hello.prg",
                prg_path=prg,
                execution_mode="VICE_BM",
                load_and_exec_success=True,
                runner_response=str(res),
                settle_delay_sec=0.0,
            )
            txt = report.format_report(include_full_screen=False)
            assert report.target_kind == "vice"
            assert report.c64u_connected is True
            assert report.firmware_warning is None
            assert "Target: VICE 3.11" in txt
            assert report.screen_captured is True
            assert "READY." in (report.active_screen_rows[0][1] if report.active_screen_rows else "")

        # MCP c64_run_binary with target="vice"
        handler = MCPServerHandler(validator=DeploymentValidator(state_file=tmp_path / "mcp_state.json"))
        out = handler.execute_tool(
            "c64_run_binary",
            {"prg_path": str(prg), "target": "vice", "vice_host": "127.0.0.1", "vice_port": mock.port},
        )
        assert "VICE" in out
        assert "Target: VICE 3.11" in out
    finally:
        fut = asyncio.run_coroutine_threadsafe(mock.stop(), loop)
        fut.result(timeout=3.0)
        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=2.0)
        loop.close()


# ---------------------------------------------------------------------------
# 6. `httpx.Timeout`, retries, `AsyncC64UClient`, and `asyncio.TaskGroup`
# ---------------------------------------------------------------------------


def test_httpx_granular_timeout_and_retry_on_503():
    sync_client = C64UClient(
        host="192.168.1.64",
        timeout=6.0,
        connect_timeout=1.5,
        read_timeout=4.0,
        write_timeout=3.0,
        pool_timeout=2.0,
        max_retries=3,
        retry_backoff=0.0,
    )
    assert isinstance(sync_client.http_timeout, httpx.Timeout)
    assert sync_client.http_timeout.connect == 1.5
    assert sync_client.http_timeout.read == 4.0
    assert sync_client.max_retries == 3

    attempts = {"n": 0}

    def _flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            req = httpx.Request("GET", "http://192.168.1.64/v1/info")
            resp = httpx.Response(503, request=req)
            raise httpx.HTTPStatusError("busy", request=req, response=resp)
        return {"ok": True}

    assert sync_client._run_with_retry(_flaky) == {"ok": True}
    assert attempts["n"] == 3

    async def _test_async():
        ac = AsyncC64UClient(host="192.168.1.64", timeout=5.0, connect_timeout=1.0, max_retries=2, retry_backoff=0.0)
        assert isinstance(ac.http_timeout, httpx.Timeout)
        calls = {"n": 0}

        async def _fake_request(method, endpoint, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ReadTimeout("transient")
            req = httpx.Request(method, f"{ac.base_url}{endpoint}")
            return httpx.Response(200, json={"version": "1.2.1"}, request=req)

        with patch.object(ac, "_request", side_effect=_fake_request):
            info = await ac.get_info()
            assert info["version"] == "1.2.1"
            assert calls["n"] == 2

    asyncio.run(_test_async())


def test_taskgroup_parallel_package_and_deploy_pipeline(tmp_path):
    src = tmp_path / "demo.asm"
    src.write_text("; demo\n", encoding="utf-8")
    prg = tmp_path / "demo.prg"
    prg.write_bytes(struct.pack("<H", 0x0801) + b"\xEA" * 32)

    async def _run() -> None:
        pkg = await package_artifacts_parallel(
            prg,
            include_d64=True,
            include_d81=True,
            include_crt=True,
            include_tap=False,
            include_cfg=True,
        )
        assert pkg.d64_path is not None and pkg.d64_path.is_file()
        assert pkg.d81_path is not None and pkg.d81_path.stat().st_size == D81_SIZE
        assert pkg.crt_path is not None and pkg.crt_path.is_file()
        assert pkg.cfg_path is not None and pkg.cfg_path.is_file()

        mock_vice = _MockViceBinaryMonitorServer(inject_async_event=False)
        port = await mock_vice.start()
        try:
            fake_compiler = Mock()
            fake_compiler.compile.return_value = CompilationResult(
                success=True,
                output_prg=prg,
                stdout="ok",
                stderr="",
            )
            async with AsyncViceMonitorClient(host="127.0.0.1", port=port, timeout=3.0) as vc:
                res = await run_compile_and_deploy_parallel(
                    source_path=src,
                    compiler=fake_compiler,
                    include_d64=True,
                    include_d81=True,
                    include_crt=True,
                    include_cfg=True,
                    targets=("vice",),
                    vice_client=vc,
                )
            assert res.ok is True
            assert res.preflight_info["vice"]["product"] == "VICE"
            assert res.deploy_results["vice"]["status"] == "success"
            assert len(mock_vice.autostarted) == 1
        finally:
            await mock_vice.stop()

    asyncio.run(_run())
