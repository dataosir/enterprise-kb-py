from __future__ import annotations

from dataclasses import dataclass

from app.config import TEA_ENABLED, TEA_KB_TENANT
from app.integrations.tea.config import tea_settings
from app.integrations.tea.tools import TOOL_CATALOG, execute_tea_tool_by_name
from app.integrations.tea.router import tea_enabled_for_tenant


@dataclass(frozen=True)
class CapabilityDef:
    id: str
    label: str
    description: str
    category: str
    slash_triggers: tuple[str, ...]
    mention_triggers: tuple[str, ...]
    invoke_mode: str  # chat | direct | ui
    ui_action: str | None = None
    insert_text: str | None = None
    tea_tool: str | None = None
    requires_roles: tuple[str, ...] = ()
    requires_tea: bool = False
    requires_editor: bool = False


_UI_CAPABILITIES: tuple[CapabilityDef, ...] = (
    CapabilityDef(
        id="ui_sources",
        label="打开来源侧栏",
        description="文档列表、上传与服务端目录导入",
        category="界面",
        slash_triggers=("sources", "来源"),
        mention_triggers=("来源", "导入"),
        invoke_mode="ui",
        ui_action="open_sources",
    ),
    CapabilityDef(
        id="ui_import_browse",
        label="浏览服务端 Markdown 目录",
        description="点选文件夹并导入知识库",
        category="界面",
        slash_triggers=("import", "导入"),
        mention_triggers=("目录", "文件夹"),
        invoke_mode="ui",
        ui_action="import_browse",
        requires_editor=True,
    ),
    CapabilityDef(
        id="ui_settings",
        label="知识库参数",
        description="检索模式、Top-K、Rerank 等 RAG 调参",
        category="界面",
        slash_triggers=("settings", "参数", "rag"),
        mention_triggers=("知识库", "参数", "RAG"),
        invoke_mode="ui",
        ui_action="open_settings",
        requires_editor=True,
    ),
    CapabilityDef(
        id="ui_new_chat",
        label="新对话",
        description="清空当前聊天区并创建新会话",
        category="界面",
        slash_triggers=("new", "新对话"),
        mention_triggers=("新对话",),
        invoke_mode="ui",
        ui_action="new_chat",
    ),
    CapabilityDef(
        id="ui_close_sources",
        label="收起来源侧栏",
        description="关闭文档列表与导入侧栏，回到全屏对话",
        category="界面",
        slash_triggers=("close", "收起来源"),
        mention_triggers=("收起来源",),
        invoke_mode="ui",
        ui_action="close_sources",
    ),
    CapabilityDef(
        id="ui_help",
        label="能力菜单帮助",
        description="在对话中列出当前可用的 / 与 @ 命令",
        category="界面",
        slash_triggers=("help", "?", "menu", "菜单", "commands"),
        mention_triggers=("帮助", "菜单", "命令"),
        invoke_mode="ui",
        ui_action="show_help",
    ),
    CapabilityDef(
        id="ui_eval_dashboard",
        label="评测看板",
        description="在新标签页打开 RAG 评测看板",
        category="运维",
        slash_triggers=("eval-dash", "评测看板", "dashboard"),
        mention_triggers=("评测", "看板"),
        invoke_mode="ui",
        ui_action="open_eval_dashboard",
    ),
    CapabilityDef(
        id="ui_middleware_map",
        label="中间件导图",
        description="在新标签页打开中间件依赖关系图",
        category="运维",
        slash_triggers=("middleware", "中间件", "map"),
        mention_triggers=("中间件", "导图"),
        invoke_mode="ui",
        ui_action="open_middleware_map",
    ),
    CapabilityDef(
        id="ui_token",
        label="访问令牌（联调）",
        description="展开 JWT 粘贴面板（开发/验收）",
        category="界面",
        slash_triggers=("token", "jwt", "令牌"),
        mention_triggers=("令牌", "登录"),
        invoke_mode="ui",
        ui_action="open_token_panel",
    ),
    CapabilityDef(
        id="kb_ask",
        label="知识库问答",
        description="基于已入库文档检索并回答（默认对话模式）",
        category="知识库",
        slash_triggers=("ask", "问", "检索", "search"),
        mention_triggers=("知识库", "kb", "文档"),
        invoke_mode="chat",
        insert_text="请在企业知识库中回答：",
    ),
)

_TEA_SLASH_ALIASES: dict[str, tuple[str, ...]] = {
    "tea_weather": ("weather", "天气", "wd"),
    "tea_seed_show": ("seed", "seed-show", "报告"),
    "tea_status": ("status", "状态"),
    "tea_followthrough": ("follow", "followthrough", "跟涨"),
    "tea_watch": ("watch", "观察池", "pool"),
    "tea_eval": ("eval", "评估", "模拟"),
}


def _tea_capabilities() -> list[CapabilityDef]:
    items: list[CapabilityDef] = []
    for spec in TOOL_CATALOG:
        aliases = _TEA_SLASH_ALIASES.get(spec.name, (spec.name.removeprefix("tea_"),))
        mention = (spec.label,)
        if spec.name == "tea_weather":
            mention = ("市场天气", "天气", spec.label)
        elif spec.name == "tea_seed_show":
            mention = ("SEED", "最新报告", spec.label)
        requires_roles: tuple[str, ...] = ()
        if spec.name == "tea_eval":
            requires_roles = ("admin",)
        items.append(
            CapabilityDef(
                id=spec.name,
                label=spec.label,
                description=spec.description,
                category="TEA",
                slash_triggers=aliases,
                mention_triggers=mention,
                invoke_mode="direct",
                tea_tool=spec.name,
                requires_tea=True,
                requires_roles=requires_roles,
            )
        )
    items.append(
        CapabilityDef(
            id="tea_ingest_reports",
            label="同步 TEA 报告入库",
            description="将 reports/SEED_*.md 等写入当前租户向量库",
            category="TEA",
            slash_triggers=("tea-sync", "sync-seed", "同步报告"),
            mention_triggers=("同步报告", "TEA报告"),
            invoke_mode="ui",
            ui_action="tea_ingest_reports",
            requires_tea=True,
            requires_editor=True,
        )
    )
    items.append(
        CapabilityDef(
            id="tea_ingest_docs",
            label="同步 TEA docs 入库",
            description="将 TEA 项目 docs/**/*.md 写入知识库",
            category="TEA",
            slash_triggers=("tea-docs", "sync-docs"),
            mention_triggers=("TEA文档", "sync-docs"),
            invoke_mode="ui",
            ui_action="tea_ingest_docs",
            requires_tea=True,
            requires_editor=True,
        )
    )
    return items


ALL_CAPABILITIES: tuple[CapabilityDef, ...] = _UI_CAPABILITIES + tuple(_tea_capabilities())


def _role_ok(roles: list[str], requires: tuple[str, ...]) -> bool:
    if not requires:
        return True
    return any(r in roles for r in requires)


def _editor_ok(roles: list[str], requires_editor: bool) -> bool:
    if not requires_editor:
        return True
    return any(r in roles for r in ("admin", "editor"))


def capability_available(
    cap: CapabilityDef, *, tenant_id: str, roles: list[str]
) -> tuple[bool, str | None]:
    if cap.requires_editor and not _editor_ok(roles, True):
        return False, "需要编辑者或管理员角色"
    if cap.requires_roles and not _role_ok(roles, cap.requires_roles):
        return False, "需要管理员角色"
    if cap.requires_tea:
        if not TEA_ENABLED:
            return False, "未启用 TEA（TEA_ENABLED=false）"
        if not tea_settings.home.is_dir():
            return False, f"TEA_HOME 不可用: {tea_settings.home}"
        if not tea_enabled_for_tenant(tenant_id):
            return False, f"当前租户非 TEA 租户（应为 {TEA_KB_TENANT}）"
    return True, None


def list_capabilities(*, tenant_id: str, roles: list[str]) -> list[dict]:
    out: list[dict] = []
    for cap in ALL_CAPABILITIES:
        ok, reason = capability_available(cap, tenant_id=tenant_id, roles=roles)
        out.append(
            {
                "id": cap.id,
                "label": cap.label,
                "description": cap.description,
                "category": cap.category,
                "slashTriggers": list(cap.slash_triggers),
                "mentionTriggers": list(cap.mention_triggers),
                "invokeMode": cap.invoke_mode,
                "uiAction": cap.ui_action,
                "insertText": cap.insert_text,
                "teaTool": cap.tea_tool,
                "available": ok,
                "unavailableReason": reason,
            }
        )
    return out


def get_capability(capability_id: str) -> CapabilityDef | None:
    for cap in ALL_CAPABILITIES:
        if cap.id == capability_id:
            return cap
    return None


def invoke_capability(
    capability_id: str,
    *,
    tenant_id: str,
    roles: list[str],
    query: str | None = None,
    code: str | None = None,
) -> dict:
    cap = get_capability(capability_id)
    if not cap:
        return {"ok": False, "text": f"未知能力: {capability_id}", "label": None, "invokeMode": None}

    ok, reason = capability_available(cap, tenant_id=tenant_id, roles=roles)
    if not ok:
        return {"ok": False, "text": reason or "不可用", "label": cap.label, "invokeMode": cap.invoke_mode}

    if cap.invoke_mode == "ui":
        return {
            "ok": True,
            "text": "",
            "label": cap.label,
            "invokeMode": "ui",
            "uiAction": cap.ui_action,
        }

    if cap.invoke_mode == "chat":
        prefix = cap.insert_text or ""
        q = (query or "").strip()
        question = f"{prefix}{q}".strip() if q else prefix.strip()
        return {
            "ok": True,
            "text": "",
            "label": cap.label,
            "invokeMode": "chat",
            "chatQuestion": question or prefix,
        }

    if cap.invoke_mode == "direct" and cap.tea_tool:
        if cap.tea_tool == "tea_eval":
            if not code or len(code) != 6 or not code.isdigit():
                return {
                    "ok": False,
                    "text": "请提供 6 位股票代码，例如 /eval 600519",
                    "label": cap.label,
                    "invokeMode": "direct",
                }
        payload = execute_tea_tool_by_name(cap.tea_tool, code=code)
        return {
            "ok": payload["ok"],
            "text": payload["text"],
            "label": cap.label,
            "invokeMode": "direct",
            "tool": cap.tea_tool,
        }

    return {"ok": False, "text": "无法执行该能力", "label": cap.label, "invokeMode": cap.invoke_mode}


def match_capabilities_by_trigger(
    trigger: str, *, tenant_id: str, roles: list[str], prefix: str
) -> list[dict]:
    """prefix 为 '/' 或 '@'，trigger 为光标后的查询片段（小写）。"""
    needle = trigger.lower()
    matched: list[tuple[int, CapabilityDef]] = []
    for cap in ALL_CAPABILITIES:
        ok, _ = capability_available(cap, tenant_id=tenant_id, roles=roles)
        if not ok:
            continue
        keys = cap.slash_triggers if prefix == "/" else cap.mention_triggers
        for key in keys:
            k = key.lower()
            if not needle or k.startswith(needle) or needle in k:
                score = 0 if k.startswith(needle) else 1
                matched.append((score, cap))
                break
    matched.sort(key=lambda x: (x[0], x[1].label))
    seen: set[str] = set()
    result: list[dict] = []
    for _, cap in matched:
        if cap.id in seen:
            continue
        seen.add(cap.id)
        result.append(
            {
                "id": cap.id,
                "label": cap.label,
                "description": cap.description,
                "category": cap.category,
                "invokeMode": cap.invoke_mode,
            }
        )
    return result[:12]
