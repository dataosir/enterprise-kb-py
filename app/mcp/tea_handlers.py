from __future__ import annotations

import json

from app.integrations.tea.router import tea_health_probe
from app.integrations.tea.tools import TOOL_CATALOG, tea_tool_result_payload


def tea_health_json() -> str:
    return json.dumps(tea_health_probe(), ensure_ascii=False)


def tea_tool_json(tool_name: str, code: str | None = None) -> str:
    return json.dumps(tea_tool_result_payload(tool_name, code=code), ensure_ascii=False)


def tea_tools_catalog_json() -> str:
    items = [
        {"name": spec.name, "label": spec.label, "description": spec.description}
        for spec in TOOL_CATALOG
    ]
    return json.dumps({"tools": items}, ensure_ascii=False)
