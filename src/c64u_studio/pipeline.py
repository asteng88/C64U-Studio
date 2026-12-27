"""
Python 3.11+ `asyncio.TaskGroup` Parallel Compile, Package & Deploy Pipeline.

Runs independent build steps concurrently with structured cancellation and error
aggregation:
1. Compile source while concurrently probing the target (C64U REST or VICE 3.11)
2. Package `.d64`, `.d81`, `.crt`, `.tap`, and per-title `.cfg` in parallel
3. Deploy built artifacts to C64U DMA, VICE 3.11 Binary Monitor, and/or FTP storage concurrently
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from .client import AsyncC64UClient
from .compiler import CompilationResult, CrossCompiler
from .crt import save_prg_to_crt
from .d64 import save_prg_to_d64
from .d81 import save_prg_to_d81
from .ftp_deploy import deploy_to_c64u_ftp
from .tap import save_prg_to_tap
from .title_config import TitleConfig, write_title_config
from .vice_client import AsyncViceMonitorClient


@dataclass
class ArtifactPackagingResult:
    prg_path: Path
    d64_path: Optional[Path] = None
    d81_path: Optional[Path] = None
    crt_path: Optional[Path] = None
    tap_path: Optional[Path] = None
    cfg_path: Optional[Path] = None
    created_files: List[Path] = field(default_factory=list)


@dataclass
class PipelineDeployResult:
    ok: bool
    compile_result: Optional[CompilationResult] = None
    packaging: Optional[ArtifactPackagingResult] = None
    preflight_info: Dict[str, Any] = field(default_factory=dict)
    deploy_results: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

    def summary(self) -> str:
        status = "OK" if self.ok else "FAILED"
        parts = [f"Pipeline {status}"]
        if self.packaging and self.packaging.created_files:
            parts.append("artifacts=" + ",".join(p.name for p in self.packaging.created_files))
        if self.deploy_results:
            parts.append("targets=" + ",".join(self.deploy_results.keys()))
        if self.errors:
            parts.append("errors=" + "; ".join(self.errors))
        return " | ".join(parts)


async def package_artifacts_parallel(
    prg_path: Union[str, Path],
    *,
    include_d64: bool = True,
    include_d81: bool = True,
    include_crt: bool = True,
    include_tap: bool = False,
    include_cfg: bool = True,
    title: Optional[str] = None,
    title_config: Optional[TitleConfig] = None,
    source_path: Optional[Union[str, Path]] = None,
    manifest_path: Optional[Union[str, Path]] = None,
) -> ArtifactPackagingResult:
    """Generate `.d64`, `.d81`, `.crt`, `.tap`, and per-title `.cfg` concurrently via `asyncio.TaskGroup`."""
    prg = Path(prg_path).resolve()
    if not prg.is_file():
        raise FileNotFoundError(f"PRG binary not found: {prg}")

    label = (title or prg.stem).upper()
    result = ArtifactPackagingResult(prg_path=prg)

    tasks: Dict[str, asyncio.Task[Path]] = {}
    async with asyncio.TaskGroup() as tg:
        if include_d64:
            tasks["d64"] = tg.create_task(
                asyncio.to_thread(
                    save_prg_to_d64,
                    prg,
                    d64_path=prg.with_suffix(".d64"),
                    disk_name=label[:16],
                    file_name=prg.stem.upper()[:16],
                    write_cfg=False,
                )
            )
        if include_d81:
            tasks["d81"] = tg.create_task(
                asyncio.to_thread(
                    save_prg_to_d81,
                    prg,
                    d81_path=prg.with_suffix(".d81"),
                    disk_name=label[:16],
                    file_name=prg.stem.upper()[:16],
                    write_cfg=False,
                )
            )
        if include_crt:
            tasks["crt"] = tg.create_task(
                asyncio.to_thread(
                    save_prg_to_crt,
                    prg,
                    crt_path=prg.with_suffix(".crt"),
                    title=label[:32],
                )
            )
        if include_tap:
            tasks["tap"] = tg.create_task(
                asyncio.to_thread(
                    save_prg_to_tap,
                    prg,
                    tap_path=prg.with_suffix(".tap"),
                    tape_name=label[:16],
                )
            )
        if include_cfg:
            # If .d81 is generated without .d64, mark drive type 1581 automatically
            cfg_overrides = {"drive_a_type": "1581"} if (include_d81 and not include_d64) else None
            tasks["cfg"] = tg.create_task(
                asyncio.to_thread(
                    write_title_config,
                    prg,
                    config=title_config,
                    source_path=source_path,
                    manifest_path=manifest_path,
                    overrides=cfg_overrides,
                )
            )

    if "d64" in tasks:
        result.d64_path = tasks["d64"].result()
        result.created_files.append(result.d64_path)
    if "d81" in tasks:
        result.d81_path = tasks["d81"].result()
        result.created_files.append(result.d81_path)
    if "crt" in tasks:
        result.crt_path = tasks["crt"].result()
        result.created_files.append(result.crt_path)
    if "tap" in tasks:
        result.tap_path = tasks["tap"].result()
        result.created_files.append(result.tap_path)
    if "cfg" in tasks:
        result.cfg_path = tasks["cfg"].result()
        result.created_files.append(result.cfg_path)
    return result


async def run_compile_and_deploy_parallel(
    source_path: Optional[Union[str, Path]] = None,
    *,
    prg_path: Optional[Union[str, Path]] = None,
    compiler: Optional[CrossCompiler] = None,
    include_d64: bool = True,
    include_d81: bool = True,
    include_crt: bool = True,
    include_tap: bool = False,
    include_cfg: bool = True,
    targets: Sequence[str] = (),
    c64u_client: Optional[AsyncC64UClient] = None,
    vice_client: Optional[AsyncViceMonitorClient] = None,
    ftp_host: Optional[str] = None,
    ftp_remote_dir: Optional[str] = None,
    title_config: Optional[TitleConfig] = None,
) -> PipelineDeployResult:
    """Execute compile + target preflight, then packaging + multi-target deploy using `asyncio.TaskGroup`."""
    norm_targets = [t.strip().lower() for t in targets if t and t.strip()]
    out = PipelineDeployResult(ok=False)

    async def _probe_c64u() -> Dict[str, Any]:
        assert c64u_client is not None
        return await c64u_client.get_info()

    async def _probe_vice() -> Dict[str, Any]:
        assert vice_client is not None
        return await vice_client.get_info()

    # Stage 1: Run compile + target health preflight checks concurrently
    compile_task: Optional[asyncio.Task[CompilationResult]] = None
    preflight_tasks: Dict[str, asyncio.Task[Dict[str, Any]]] = {}

    async def _safe_probe(name: str, coro: Any) -> Dict[str, Any]:
        try:
            return await coro
        except Exception as exc:
            return {"error": str(exc), "target": name}

    async with asyncio.TaskGroup() as tg:
        if source_path is not None and prg_path is None:
            comp = compiler or CrossCompiler()
            compile_task = tg.create_task(
                asyncio.to_thread(comp.compile, Path(source_path).resolve())
            )
        if "c64u" in norm_targets and c64u_client is not None:
            preflight_tasks["c64u"] = tg.create_task(_safe_probe("c64u", _probe_c64u()))
        if "vice" in norm_targets and vice_client is not None:
            preflight_tasks["vice"] = tg.create_task(_safe_probe("vice", _probe_vice()))

    for name, task in preflight_tasks.items():
        out.preflight_info[name] = task.result()

    resolved_prg: Optional[Path]
    if prg_path is not None:
        resolved_prg = Path(prg_path).resolve()
    elif compile_task is not None:
        cres = compile_task.result()
        out.compile_result = cres
        if not cres.success or not cres.output_prg or not cres.output_prg.is_file():
            out.errors.append(cres.error_message or cres.stderr or "Compilation failed")
            return out
        resolved_prg = cres.output_prg.resolve()
    else:
        out.errors.append("Either source_path or prg_path must be supplied")
        return out

    # Stage 2: Package requested formats + deploy to requested targets in parallel
    deploy_tasks: Dict[str, asyncio.Task[Any]] = {}
    pkg_task: Optional[asyncio.Task[ArtifactPackagingResult]] = None

    async def _deploy_c64u(prg: Path) -> Any:
        assert c64u_client is not None
        return await c64u_client.run_prg(prg)

    async def _deploy_vice(prg: Path) -> Any:
        assert vice_client is not None
        return await vice_client.run_prg(prg)

    async def _deploy_ftp(files: List[Path]) -> Any:
        return await asyncio.to_thread(
            deploy_to_c64u_ftp,
            files,
            host=ftp_host,
            remote_dir=ftp_remote_dir,
            include_cfg=True,
        )

    async def _safe_deploy(coro: Any) -> Any:
        try:
            return await coro
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async with asyncio.TaskGroup() as tg:
        if any((include_d64, include_d81, include_crt, include_tap, include_cfg)):
            pkg_task = tg.create_task(
                package_artifacts_parallel(
                    resolved_prg,
                    include_d64=include_d64,
                    include_d81=include_d81,
                    include_crt=include_crt,
                    include_tap=include_tap,
                    include_cfg=include_cfg,
                    title_config=title_config,
                    source_path=source_path,
                )
            )
        if "c64u" in norm_targets and c64u_client is not None:
            deploy_tasks["c64u"] = tg.create_task(_safe_deploy(_deploy_c64u(resolved_prg)))
        if "vice" in norm_targets and vice_client is not None:
            deploy_tasks["vice"] = tg.create_task(_safe_deploy(_deploy_vice(resolved_prg)))

    if pkg_task is not None:
        out.packaging = pkg_task.result()

    for name, task in deploy_tasks.items():
        res = task.result()
        out.deploy_results[name] = res
        if isinstance(res, dict) and res.get("ok") is False:
            out.errors.append(f"{name}: {res.get('error')}")

    # If FTP target requested, upload PRG + newly packaged artifacts (now that packaging finished)
    if "ftp" in norm_targets:
        bundle: List[Path] = [resolved_prg]
        if out.packaging is not None:
            for p in out.packaging.created_files:
                if p not in bundle:
                    bundle.append(p)
        ftp_res = await _deploy_ftp(bundle)
        out.deploy_results["ftp"] = ftp_res
        if hasattr(ftp_res, "ok") and not ftp_res.ok:
            out.errors.append(f"ftp: {ftp_res.error}")

    out.ok = not out.errors
    return out


def run_pipeline_sync(**kwargs: Any) -> PipelineDeployResult:
    """Synchronous convenience wrapper around `run_compile_and_deploy_parallel()`."""
    return asyncio.run(run_compile_and_deploy_parallel(**kwargs))


__all__ = [
    "ArtifactPackagingResult",
    "PipelineDeployResult",
    "package_artifacts_parallel",
    "run_compile_and_deploy_parallel",
    "run_pipeline_sync",
]
