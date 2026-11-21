from __future__ import annotations

import json
import re
from pathlib import Path

from app.integrations.tea.config import tea_settings
from app.integrations.tea.runner import TeaResult, run_tea_cli
from app.integrations.tea.sanitize import strip_ansi, truncate


def _latest_seed_markdown() -> TeaResult:
    reports = Path(tea_settings.home) / "reports"
    if not reports.is_dir():
        return TeaResult(
            ok=False,
            stdout="",
            stderr=f"reports 目录不存在: {reports}",
            exit_code=1,
            command=[],
        )
    files = sorted(reports.glob("SEED_*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return run_tea_cli(["seed-show"])
    latest = files[0]
    try:
        body = latest.read_text(encoding="utf-8")
    except OSError as exc:
        return TeaResult(ok=False, stdout="", stderr=str(exc), exit_code=1, command=[])
    header = f"文件: {latest.name}\n\n"
    return TeaResult(ok=True, stdout=header + body, stderr="", exit_code=0, command=["read", str(latest)])


def _watch_pool_summary() -> TeaResult:
    path = Path(tea_settings.home) / "data" / "watch_pool.json"
    if not path.is_file():
        return TeaResult(ok=False, stdout="", stderr="watch_pool.json 不存在", exit_code=1, command=[])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return TeaResult(ok=False, stdout="", stderr=str(exc), exit_code=1, command=[])
    if isinstance(data, list):
        codes = [str(x.get("code", x)) if isinstance(x, dict) else str(x) for x in data]
        text = f"观察池 {len(codes)} 只: {', '.join(codes[:30])}"
        if len(codes) > 30:
            text += " …"
        return TeaResult(ok=True, stdout=text, stderr="", exit_code=0, command=["read", str(path)])
    return TeaResult(ok=True, stdout=str(data)[:4000], stderr="", exit_code=0, command=["read", str(path)])


def _normalize_result(result: TeaResult) -> TeaResult:
    stdout = truncate(strip_ansi(result.stdout))
    stderr = strip_ansi(result.stderr)
    return TeaResult(
        ok=result.ok,
        stdout=stdout,
        stderr=stderr,
        exit_code=result.exit_code,
        command=result.command,
    )


class SubprocessTeaTransport:
    def execute_tool(self, tool_name: str, *, code: str | None = None) -> TeaResult:
        name = tool_name.strip()
        if name == "tea_weather":
            return _normalize_result(run_tea_cli(["weather"]))
        if name == "tea_seed_show":
            cli = run_tea_cli(["seed-show"])
            if cli.ok and cli.stdout.strip():
                return _normalize_result(cli)
            return _normalize_result(_latest_seed_markdown())
        if name == "tea_status":
            return _normalize_result(run_tea_cli(["status", "--weather"]))
        if name == "tea_followthrough":
            return _normalize_result(run_tea_cli(["followthrough"]))
        if name == "tea_watch":
            return _normalize_result(_watch_pool_summary())
        if name == "tea_eval":
            if not code or not re.fullmatch(r"\d{6}", code):
                return TeaResult(
                    ok=False,
                    stdout="",
                    stderr="需要 6 位股票代码",
                    exit_code=1,
                    command=[],
                )
            return _normalize_result(run_tea_cli(["eval", code]))
        return TeaResult(ok=False, stdout="", stderr=f"未知工具: {name}", exit_code=1, command=[])

    def health_probe(self) -> dict:
        cfg = tea_settings
        base = {
            "enabled": cfg.enabled,
            "teaHome": str(cfg.home),
            "homeExists": cfg.home.is_dir(),
            "kbTenant": cfg.kb_tenant,
            "python": cfg.python,
            "transport": cfg.transport,
        }
        if not cfg.available():
            base["status"] = "disabled"
            return base
        probe = run_tea_cli(["weather"], timeout=min(30, cfg.timeout_sec))
        base["status"] = "ok" if probe.ok else "error"
        base["probeExitCode"] = probe.exit_code
        if not probe.ok:
            base["probeError"] = probe.text[:300]
        return base
