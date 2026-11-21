from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.integrations.tea.config import tea_settings
from app.integrations.tea.runner import TeaResult
from app.integrations.tea.subprocess_transport import SubprocessTeaTransport
from app.integrations.tea.transport import MCP_TOOL_NAME

_eval_fallback = SubprocessTeaTransport()


def _payload_to_result(payload: dict[str, Any]) -> TeaResult:
    ok = bool(payload.get("ok"))
    text = str(payload.get("text") or "")
    exit_code = int(payload.get("exitCode", 1 if not ok else 0))
    command = payload.get("command")
    if not isinstance(command, list):
        command = []
    return TeaResult(
        ok=ok,
        stdout=text if ok else "",
        stderr=text if not ok else "",
        exit_code=exit_code,
        command=[str(x) for x in command],
    )


def _parse_tool_json(raw: str) -> TeaResult:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        return TeaResult(
            ok=False,
            stdout="",
            stderr=f"TEA MCP 返回非 JSON: {exc}",
            exit_code=-5,
            command=[],
        )
    if not isinstance(payload, dict):
        return TeaResult(ok=False, stdout="", stderr="TEA MCP 返回格式错误", exit_code=-5, command=[])
    return _payload_to_result(payload)


def _stdio_env() -> dict[str, str]:
    env = {**os.environ, "TEA_HOME": str(tea_settings.home)}
    py_path = str(tea_settings.home)
    existing = env.get("PYTHONPATH")
    if existing:
        env["PYTHONPATH"] = f"{py_path}{os.pathsep}{existing}"
    else:
        env["PYTHONPATH"] = py_path
    return env


def _server_params() -> StdioServerParameters:
    cfg = tea_settings
    return StdioServerParameters(
        command=cfg.mcp_command,
        args=list(cfg.mcp_args),
        env=_stdio_env(),
    )


async def _call_mcp_tool(mcp_tool: str, arguments: dict[str, Any] | None = None) -> str:
    params = _server_params()
    timeout = tea_settings.mcp_timeout_sec
    arguments = arguments or {}

    async def _run() -> str:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(mcp_tool, arguments)
        if not result.content:
            return ""
        parts: list[str] = []
        for block in result.content:
            text = getattr(block, "text", None)
            if text:
                parts.append(text)
        return "\n".join(parts)

    return await asyncio.wait_for(_run(), timeout=timeout)


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class McpTeaTransport:
    def execute_tool(self, tool_name: str, *, code: str | None = None) -> TeaResult:
        name = tool_name.strip()
        if name == "tea_eval":
            return _eval_fallback.execute_tool(name, code=code)

        mcp_name = MCP_TOOL_NAME.get(name)
        if not mcp_name:
            return TeaResult(ok=False, stdout="", stderr=f"未知工具: {name}", exit_code=1, command=[])

        if not tea_settings.available():
            return TeaResult(
                ok=False,
                stdout="",
                stderr=f"TEA 未启用或 TEA_HOME 不存在: {tea_settings.home}",
                exit_code=-1,
                command=[],
            )

        argv = [tea_settings.mcp_command, *tea_settings.mcp_args, mcp_name]
        try:
            raw = _run_async(_call_mcp_tool(mcp_name))
        except TimeoutError:
            return TeaResult(
                ok=False,
                stdout="",
                stderr=f"TEA MCP 调用超时（>{tea_settings.mcp_timeout_sec}s）",
                exit_code=-2,
                command=argv,
            )
        except OSError as exc:
            return TeaResult(ok=False, stdout="", stderr=str(exc), exit_code=-3, command=argv)
        except Exception as exc:  # noqa: BLE001 — 统一为 TeaResult
            return TeaResult(
                ok=False,
                stdout="",
                stderr=f"TEA MCP 失败: {exc}",
                exit_code=-3,
                command=argv,
            )

        if not raw.strip():
            return TeaResult(ok=False, stdout="", stderr="TEA MCP 空响应", exit_code=-5, command=argv)
        result = _parse_tool_json(raw)
        if not result.command:
            result = TeaResult(
                ok=result.ok,
                stdout=result.stdout,
                stderr=result.stderr,
                exit_code=result.exit_code,
                command=argv,
            )
        return result

    def health_probe(self) -> dict:
        cfg = tea_settings
        base = {
            "enabled": cfg.enabled,
            "teaHome": str(cfg.home),
            "homeExists": cfg.home.is_dir(),
            "kbTenant": cfg.kb_tenant,
            "python": cfg.python,
            "transport": cfg.transport,
            "mcpCommand": cfg.mcp_command,
            "mcpArgs": list(cfg.mcp_args),
        }
        if not cfg.available():
            base["status"] = "disabled"
            return base
        try:
            raw = _run_async(_call_mcp_tool("tea_health"))
            probe = json.loads(raw) if raw.strip() else {}
        except (TimeoutError, json.JSONDecodeError, OSError) as exc:
            base["status"] = "error"
            base["probeError"] = str(exc)[:300]
            return base
        except Exception as exc:  # noqa: BLE001
            base["status"] = "error"
            base["probeError"] = str(exc)[:300]
            return base
        if isinstance(probe, dict):
            base.update({k: v for k, v in probe.items() if k not in base})
        base["status"] = probe.get("status", "ok") if isinstance(probe, dict) else "ok"
        return base
