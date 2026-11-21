from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from app.config import BASE_DIR, _env


@dataclass(frozen=True)
class TeaSettings:
    enabled: bool
    home: Path
    python: str
    timeout_sec: int
    kb_tenant: str
    transport: str
    mcp_command: str
    mcp_args: tuple[str, ...]
    mcp_timeout_sec: int

    def available(self) -> bool:
        return self.enabled and self.home.is_dir()

    def uses_mcp(self) -> bool:
        return self.transport == "mcp"


def _default_tea_home() -> Path:
    sibling = BASE_DIR.parent / "tea"
    if sibling.is_dir():
        return sibling.resolve()
    return Path("/vol1/@team/code/tea")


def _default_tea_python(home: Path) -> str:
    venv_py = home / ".venv" / "bin" / "python"
    if venv_py.is_file():
        return str(venv_py)
    return "python3"


def _default_mcp_script(home: Path) -> str:
    script = home / "scripts" / "mcp_tea_server.py"
    return str(script)


def _parse_mcp_args(raw: str | None, home: Path) -> tuple[str, ...]:
    if raw:
        return tuple(part for part in raw.split() if part)
    return (_default_mcp_script(home),)


def load_tea_settings() -> TeaSettings:
    home_raw = _env("TEA_HOME")
    home = Path(home_raw).expanduser().resolve() if home_raw else _default_tea_home()
    enabled = _env("TEA_ENABLED", "false").lower() in {"1", "true", "yes"}
    python = _env("TEA_PYTHON") or _default_tea_python(home)
    timeout = int(os.getenv("TEA_CLI_TIMEOUT_SEC", "120"))
    tenant = _env("TEA_KB_TENANT", "tea")
    transport = (_env("TEA_TRANSPORT", "subprocess") or "subprocess").strip().lower()
    if transport not in {"subprocess", "mcp"}:
        transport = "subprocess"
    mcp_command = _env("TEA_MCP_COMMAND") or python
    mcp_args = _parse_mcp_args(_env("TEA_MCP_ARGS"), home)
    mcp_timeout = int(os.getenv("TEA_MCP_TIMEOUT_SEC", str(timeout)))
    return TeaSettings(
        enabled=enabled,
        home=home,
        python=python,
        timeout_sec=timeout,
        kb_tenant=tenant,
        transport=transport,
        mcp_command=mcp_command,
        mcp_args=mcp_args,
        mcp_timeout_sec=mcp_timeout,
    )


tea_settings = load_tea_settings()
