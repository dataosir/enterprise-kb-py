from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

from app.integrations.tea.config import tea_settings

# 子进程 argv 白名单（禁止 shell=True）
_ALLOWED_ROOT_COMMANDS = frozenset(
    {"weather", "seed-show", "status", "followthrough", "eval"}
)


@dataclass
class TeaResult:
    ok: bool
    stdout: str
    stderr: str
    exit_code: int
    command: list[str]

    @property
    def text(self) -> str:
        out = (self.stdout or "").strip()
        err = (self.stderr or "").strip()
        if self.ok:
            return out or "（无输出）"
        if err:
            return f"TEA 调用失败 (exit {self.exit_code}): {err[:500]}"
        return f"TEA 调用失败 (exit {self.exit_code}): {out[:500] or '未知错误'}"


def run_tea_cli(args: list[str], *, timeout: int | None = None) -> TeaResult:
    cfg = tea_settings
    if not cfg.available():
        return TeaResult(
            ok=False,
            stdout="",
            stderr=f"TEA 未启用或 TEA_HOME 不存在: {cfg.home}",
            exit_code=-1,
            command=[],
        )

    if not args or args[0] not in _ALLOWED_ROOT_COMMANDS:
        return TeaResult(
            ok=False,
            stdout="",
            stderr=f"不允许的 TEA 命令: {args[:1]}",
            exit_code=-4,
            command=[],
        )
    if args[0] == "eval":
        if len(args) < 2 or not args[1].isdigit() or len(args[1]) != 6:
            return TeaResult(
                ok=False,
                stdout="",
                stderr="eval 需要 6 位数字股票代码",
                exit_code=-4,
                command=[],
            )

    argv = [cfg.python, "-m", "tea", *args]
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cfg.home),
            capture_output=True,
            text=True,
            timeout=timeout or cfg.timeout_sec,
            env={**os.environ, "TEA_HOME": str(cfg.home)},
        )
    except subprocess.TimeoutExpired:
        return TeaResult(
            ok=False,
            stdout="",
            stderr=f"TEA 命令超时（>{timeout or cfg.timeout_sec}s）",
            exit_code=-2,
            command=argv,
        )
    except OSError as exc:
        return TeaResult(
            ok=False,
            stdout="",
            stderr=str(exc),
            exit_code=-3,
            command=argv,
        )

    return TeaResult(
        ok=proc.returncode == 0,
        stdout=proc.stdout or "",
        stderr=proc.stderr or "",
        exit_code=proc.returncode,
        command=argv,
    )
