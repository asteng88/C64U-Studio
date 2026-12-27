"""
Hub Launcher for C64U Studio.

Launches the full-screen Tkinter **C64U Studio** (`c64_studio.py`) multi-language IDE
(6502 Assembly, C/Oscar64, Python + Google Antigravity / Claude Code CLI) as the central
hub by default, while routing headless `mcp` and `deploy` invocations cleanly.
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional


def _run_ftp_deploy_cli(argv: list[str]) -> None:
    from .ftp_deploy import DEFAULT_C64U_FTP_DIR, DEFAULT_C64U_FTP_PORT, deploy_to_c64u_ftp

    ap = argparse.ArgumentParser(
        prog="c64u-studio deploy",
        description="Persist .prg, .d64, .crt (and sibling .cfg) files to C64U storage over FTP (ftplib).",
    )
    ap.add_argument("files", nargs="+", help="Build artifact(s) to upload (.prg, .d64, .crt, .cfg)")
    ap.add_argument("--host", help="C64U hostname or IP (defaults to C64U_HOST)")
    ap.add_argument("--port", type=int, default=None, help=f"C64U FTP port (default: {DEFAULT_C64U_FTP_PORT})")
    ap.add_argument("--user", default=None, help="FTP username (default: anonymous)")
    ap.add_argument("--password", default=None, help="FTP password (defaults to C64U_FTP_PASSWORD / C64U_PASSWORD)")
    ap.add_argument(
        "--remote-dir",
        default=None,
        help=f"Target storage directory on C64U (default: {DEFAULT_C64U_FTP_DIR})",
    )
    ap.add_argument("--no-cfg", action="store_true", help="Do not automatically upload sibling .cfg files")
    ns = ap.parse_args(argv)

    res = deploy_to_c64u_ftp(
        ns.files,
        host=ns.host,
        port=ns.port,
        username=ns.user,
        password=ns.password,
        remote_dir=ns.remote_dir,
        include_cfg=not ns.no_cfg,
    )
    print(res.summary())
    if not res.ok:
        sys.exit(1)


def _run_serve_ftp_cli(argv: list[str]) -> None:
    import time

    from .ftp_server import C64StudioFTPServer, DEFAULT_FTP_BIND_HOST, DEFAULT_FTP_PORT

    ap = argparse.ArgumentParser(
        prog="c64u-studio serve-ftp",
        description="Serve a build output folder over read-only LAN FTP (pyftpdlib) for C64U Firmware 1.2.1.",
    )
    ap.add_argument("directory", nargs="?", default=".", help="Directory containing .prg/.d64/.d81/.crt/.cfg files")
    ap.add_argument("--host", default=DEFAULT_FTP_BIND_HOST, help=f"Bind address (default: {DEFAULT_FTP_BIND_HOST})")
    ap.add_argument("--port", type=int, default=DEFAULT_FTP_PORT, help=f"FTP port (default: {DEFAULT_FTP_PORT})")
    ap.add_argument("--allow-all", action="store_true", help="Allow connections outside private LAN ranges")
    ns = ap.parse_args(argv)

    srv = C64StudioFTPServer(
        ns.directory,
        host=ns.host,
        port=ns.port,
        lan_only=not ns.allow_all,
    )
    st = srv.start()
    print(f"C64U Studio FTP Build Server live at {st.url} (serving {st.root_dir})")
    artifacts = srv.list_build_artifacts(limit=15)
    if artifacts:
        print("Available build artifacts:")
        for item in artifacts:
            print(f"  - {item['name']} ({item['size']:,} bytes) -> {item['ftp_url']}")
    print("Press Ctrl+C to stop.")
    try:
        while srv.is_running:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.stop()


def _run_validate_cli(argv: list[str]) -> None:
    from pathlib import Path

    from .client import C64UClient
    from .validation_report import DeploymentValidator
    from .vice_client import ViceDeployClient

    ap = argparse.ArgumentParser(
        prog="c64u-studio validate",
        description="Deploy and run the Deployment Validation Report against C64U hardware or VICE 3.11.",
    )
    ap.add_argument("artifact", help="Path to .prg, .d64, .d81, or .crt file")
    ap.add_argument("--target", choices=("vice", "c64u"), default="vice", help="Deploy target (default: vice)")
    ap.add_argument("--host", default=None, help="Target host (default: 127.0.0.1 for vice, C64U_HOST for c64u)")
    ap.add_argument("--port", type=int, default=None, help="Target port (default: 6502 for vice, 80 for c64u)")
    ap.add_argument("--settle", type=float, default=0.5, help="Settle delay in seconds before reading RAM")
    ns = ap.parse_args(argv)

    artifact = Path(ns.artifact).resolve()
    if not artifact.is_file():
        print(f"Error: artifact not found: {artifact}", file=sys.stderr)
        sys.exit(1)

    validator = DeploymentValidator()
    if ns.target == "vice":
        with ViceDeployClient(host=ns.host, port=ns.port) as vc:
            sfx = artifact.suffix.lower()
            res = vc.autostart(artifact, run=True) if sfx in (".d64", ".d81", ".crt") else vc.run_prg(artifact)
            report = validator.validate_deployment(
                client=vc,
                source_name=artifact.name,
                prg_path=artifact,
                execution_mode="VICE_BM",
                load_and_exec_success=True,
                runner_response=str(res),
                settle_delay_sec=ns.settle,
            )
    else:
        client = C64UClient(host=ns.host, port=ns.port)
        sfx = artifact.suffix.lower()
        res = client.run_crt(artifact) if sfx == ".crt" else client.run_prg(artifact)
        report = validator.validate_deployment(
            client=client,
            source_name=artifact.name,
            prg_path=artifact,
            execution_mode="CRT_RUN" if sfx == ".crt" else "DMA_RUN",
            load_and_exec_success=True,
            runner_response=str(res),
            settle_delay_sec=ns.settle,
        )

    print(report.format_report(include_full_screen=True))
    sys.exit(0 if report.c64u_connected else 1)


def main(argv: Optional[list[str]] = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)

    # Headless MCP server mode for AI agents
    if args and args[0].lower() == "mcp":
        from .server import run_stdio_server

        run_stdio_server()
        return

    # Persistent FTP deploy path (`c64u-studio deploy game.crt --remote-dir /SD/games`)
    if args and args[0].lower() in ("deploy", "ftp-deploy"):
        _run_ftp_deploy_cli(args[1:])
        return

    # Read-only LAN FTP build-output server (`c64u-studio serve-ftp ./build --port 2121`)
    if args and args[0].lower() in ("serve-ftp", "ftp-server"):
        _run_serve_ftp_cli(args[1:])
        return

    # Hardware-free VICE 3.11 or C64U validation report (`c64u-studio validate game.prg --target vice`)
    if args and args[0].lower() == "validate":
        _run_validate_cli(args[1:])
        return

    # Subcommand aliases (`c64u-studio c64u-studio`, `c64-studio`, `studio`, `tui`) -> boot into C64U Studio
    if args and args[0].lower() in ("c64u-studio", "c64-studio", "studio", "tui"):
        args = args[1:]

    from .c64_studio import main as run_studio_hub

    run_studio_hub(args)


if __name__ == "__main__":
    main()
