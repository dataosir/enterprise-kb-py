from __future__ import annotations

import json
from unittest.mock import patch

from app.mcp import tea_handlers as th


def test_tea_tool_json_shape():
    with patch(
        "app.mcp.tea_handlers.tea_tool_result_payload",
        return_value={"tool": "tea_weather", "ok": True, "exitCode": 0, "text": "ok", "command": []},
    ):
        raw = th.tea_tool_json("tea_weather")
    data = json.loads(raw)
    assert data["tool"] == "tea_weather"
    assert data["ok"] is True


def test_tea_tools_catalog_json():
    raw = th.tea_tools_catalog_json()
    data = json.loads(raw)
    assert "tools" in data
    names = {t["name"] for t in data["tools"]}
    assert "tea_weather" in names
    assert "tea_eval" in names
