# TEA × 企业知识库 整合技术方案

> **目标**：把 [TEA](file:///Users/renwentao/Downloads/code/tea)（A 股交易准入引擎）的**日更报告与结构化状态**纳入 RAG；并在知识库 **Web 对话框**（及可选 MCP）中**按需调用 TEA 只读/受控能力**。  
> **原则**：TEA 仍是纪律与写盘的唯一真相源；知识库不复制交易逻辑，只做**编排、检索、呈现**。

---

## 1. 背景

| 系统 | 定位 | 对外接口 |
|------|------|----------|
| **TEA** | 道/法/术串联、日循环 seed/review/run | CLI `python -m tea`（见 tea `docs/tech/02-api-specs.md`） |
| **enterprise-kb-py** | 多租户 RAG + Web UI + MCP（kb_search / kb_ask） | HTTP `:8081`、stdio MCP |

TEA 每日产出（典型）：

- `reports/SEED_*.md` — 14:30 种子扫描报告（主阅读材料）
- `reports/WEEKLY_*.md`、`reports/retrospective_*.md` — 周报 / 追溯
- `reports/SEED_TRACE.md` — 人类可读落选追溯
- `docs/` — 产品/运维文档（已有 `tea/ops/sync-docs-to-nas.sh` 同步 NAS）

用户诉求：

1. **自动进库**：日更文档可被「今天 SEED 为什么 EMPTY」「上周纪律复盘」类问题 RAG 命中。  
2. **对话框直调**：如「今天市场天气」「拉最新 SEED 摘要」「观察池有几只」— 需要**实时**读 TEA 状态/跑只读命令，不能仅靠昨晚入库的 Markdown。

---

## 2. 整合原则（硬约束）

1. **不 merge 代码库**：TEA 保持独立 repo；知识库通过 **路径 + 子进程 CLI** 或 **极薄 Python 适配层** 调用（与 TEA「CLI 无 HTTP」一致，易维护）。  
2. **写操作默认不对话暴露**：`seed-plan`、`run`、`plan-check` 等会改 `trade_plan.json` / 观察池 —  Phase 1 仅 **只读**；Phase 2 写操作需 **显式确认 + 审计 + 角色 admin**。  
3. **租户**：TEA 为个人/单团队工具，建议固定 `tenant_id=tea`（或 `.env` 的 `TEA_KB_TENANT`）；ingest 与 tool 调用均带该 tenant，与 F14 隔离一致。  
4. **环境**：`TEA_HOME` 指向 TEA 根目录（含 `data/`、`reports/`、`tea_config.json`）；与 NAS 部署一致时可为 `/vol1/@team/code/tea`。  
5. **失败降级**：TEA 子进程超时/非 0 退出 → 工具返回可读错误；RAG 仍可答历史入库文档。

---

## 3. 总体架构

```text
                    ┌─────────────────────────────────────┐
                    │  static/index.html 对话框            │
                    └──────────────┬──────────────────────┘
                                   │ POST /api/chat/stream
                                   ▼
                    ┌─────────────────────────────────────┐
                    │  ChatOrchestrator（新增）            │
                    │  · 意图：RAG / TEA_TOOL / 混合       │
                    │  · LLM function calling 或规则路由     │
                    └──────┬──────────────────┬───────────┘
                           │                  │
              retrieve+LLM │                  │ tea_adapter
                           ▼                  ▼
                    ┌──────────────┐   ┌──────────────────┐
                    │  RagEngine   │   │  subprocess       │
                    │  tenant_id   │   │  python -m tea …  │
                    └──────────────┘   │  TEA_HOME=…       │
                           ▲           └─────────┬─────────┘
                           │                     │
                    ┌──────┴──────┐               │
                    │ 向量/ES    │◄── ingest ────┤ reports/*.md
                    └─────────────┘   (定时)      │ docs/*.md
```

**两条链路**

| 链路 | 触发 | 数据 |
|------|------|------|
| **A · 文档同步 + RAG 入库** | cron / launchd（seed-plan、weekly 之后） | Markdown → `DocumentRecord` + 向量 metadata |
| **B · 对话框 Tool 调用** | 用户自然语言 | 实时 CLI 输出或读 `reports/` / `data/*.json` |

---

## 4. 链路 A：日更文档 → 知识库

### 4.1 纳入范围

| 路径（相对 TEA_HOME） | 类型 | ingest 策略 |
|----------------------|------|-------------|
| `reports/SEED_*.md` | 日更 | 每文件一条文档；`doc_id=tea-seed-YYYYMMDD` |
| `reports/WEEKLY_*.md` | 周更 | `doc_id=tea-weekly-YYYYWW` |
| `reports/retrospective_*.md` | 按需 | 文件名 hash |
| `docs/**/*.md` | 静态 | 与 tea `sync-docs-to-nas` 一致；低频率全量 rsync 后增量 ingest |
| **排除** | — | `data/*.json`、`logs/`、`tea_config.json`（敏感/非叙事） |

### 4.2 元数据（向量 + DocumentStore）

```json
{
  "tenant_id": "tea",
  "source": "tea",
  "doc_type": "seed|weekly|retrospective|prd",
  "trade_date": "2026-11-04",
  "filename": "SEED_20261104_143051.md"
}
```

### 4.3 入库实现选项（推荐顺序）

| 方案 | 说明 |
|------|------|
| **A1 · 脚本调 HTTP** | `scripts/tea-sync-ingest.sh`：`curl -F upload` 到 `/api/documents/upload`（需 Token 或 `AUTH_ENABLED=false` 内网） |
| **A2 · 进程内 ingest** | `python -m app.jobs.tea_ingest` 直接 `RagEngine.ingest_path(..., tenant_id=TEA_KB_TENANT)` — 适合 NAS cron，无 HTTP 开销 |
| **A3 · 文件 watcher** | 仅开发机；生产用 cron 即可 |

### 4.4 调度建议（与 TEA ops 对齐）

| 时刻 | TEA 动作 | 知识库动作 |
|------|----------|------------|
| 工作日 ~14:31 | launchd `seed-plan` 完成 | `scripts/tea-ingest-post-seed.sh` 或 `tea-ingest-reports.sh 'SEED_YYYYMMDD*.md'` |
| 周五 ~17:05 | `weekly-email` / `weekly` | `scripts/tea-ingest-weekly.sh` |
| 日终 | `review` 可选 | 可选 ingest 当日 `logs/daily/review/*.log` 摘要（Phase 2） |

NAS 上 TEA 与 KB 同机时：`TEA_HOME=/vol1/@team/code/tea`，ingest job 与 `kb-app-ctl` 同用户 cron。

### 4.5 去重与更新

- 同一 `doc_id` 已存在 → **delete + re-ingest**（或 upsert API，若后续补 F02）。  
- SEED 文件名含时间戳 → 逻辑日只保留 **当日最新一份** 进库（按 mtime 或解析文件名）。

---

## 5. 链路 B：对话框调用 TEA 能力

### 5.1 现状缺口

- Web `stream_chat` 为 **纯 RAG**，无 tool loop。  
- MCP 仅有 kb_*，无 TEA。

需在知识库新增 **`ChatOrchestrator`**（或 `app/services/agent/`）：在调用 LLM 前/中支持 **工具定义 + 执行 + 再生成**。

### 5.2 TEA 工具分级

**Phase 1 — 只读（推荐先上线）**

| Tool 名 | 等价 CLI / 模块 | 返回 |
|---------|-------------------|------|
| `tea_weather` | `tea weather` 或 `Market`+`format_weather` | 市场天气文本 |
| `tea_seed_show` | `tea seed-show` / 读最新 `SEED_*.md` | Markdown 摘要（可截断） |
| `tea_status` | `tea status` | 计划/门禁状态 |
| `tea_watch_summary` | 读 `watch_pool.json` 条数+代码列表 | JSON 摘要 |
| `tea_followthrough` | `tea followthrough`（只读） | 跟涨/缺口看板文本 |

**Phase 2 — 受控写（需二次确认）**

| Tool | CLI | 门禁 |
|------|-----|------|
| `tea_eval` | `tea eval --code` | 仅模拟，不落仓 |
| `tea_run` | `tea run --code` | **禁止**默认开放；或仅 admin + 弹窗确认 |

**Phase 3 — 与 MCP 对齐**

- 在 `app/mcp/server.py` 注册同名 `tea_*` tools，供 Cursor/goose 与 Web 共用 `tea_adapter`（✅ 默认 `KB_MCP_EMBED_TEA=true` 内嵌；设为 `false` 时仅 IDE 双 Server 暴露 `tea_*`）。
- **P0 补充**：TEA 仓库独立 MCP `scripts/mcp_tea_server.py` — IDE 可双 Server；详见 `tea/docs/tech/MCP.md` 与 KB `docs/tech/MCP.md` §TEA。

### 5.3 适配层 `app/integrations/tea/`

```text
app/integrations/tea/
  __init__.py
  config.py          # TEA_HOME, TEA_PYTHON, TIMEOUT, TEA_KB_TENANT, TEA_TRANSPORT
  runner.py            # run_cli(argv) -> TeaResult（子进程白名单）
  transport.py         # subprocess | mcp 工厂
  subprocess_transport.py
  mcp_transport.py     # stdio Client 调 tea/scripts/mcp_tea_server.py
  tools.py             # TOOL_CATALOG + execute_tea_tool_by_name → transport
  sanitize.py          # 去掉 ANSI、截断长度
```

**核心实现（维护成本最低）**：

```python
def run_tea_cli(args: list[str], timeout: int = 120) -> TeaResult:
    env = {**os.environ, "TEA_HOME": settings.TEA_HOME}
    proc = subprocess.run(
        [settings.TEA_PYTHON, "-m", "tea", *args],
        cwd=settings.TEA_HOME,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return TeaResult(...)
```

- **不** `import tea.screening` 进知识库进程（避免双份配置、行情依赖、版本耦合）。  
- 例外：仅 **读文件** 类 tool 可直接 `Path(TEA_HOME)/"reports"` glob，免起 Python。

### 5.4 对话编排策略

**方案 B1 — LLM Function Calling（推荐）**

1. System prompt 说明：交易纪律问题可调用 `tea_*`；政策/企业文档用 RAG。  
2. 第一轮：LLM 返回 `tool_calls` 或纯文本。  
3. 执行 tool → 将结果注入 messages → 第二轮流式输出。  
4. 前端：可选展示「已调用：市场天气」折叠块（与 sources 并列）。

**方案 B2 — 规则路由（MVP 更快）**

- 正则/关键词：`天气|SEED|种子|观察池|trade_plan` → 映射固定 tool；其余走 RAG。  
- 缺点：误路由；适合内测。

**方案 B3 — 混合**

- 先 `kb_search`；若 top 分低且命中 TEA 关键词 → 再调 tool。

### 5.5 API 变更（草案）

| 端点 | 变更 |
|------|------|
| `GET /api/chat/stream` | 内部改 orchestrator；响应可增加 SSE event `tool_start` / `tool_end` |
| `POST /api/chat` | 同上，返回 `toolsUsed: []` |
| `GET /api/integrations/tea/health` | 检查 `TEA_HOME`、`tea weather` 探测 |

配置（`.env.example`）：

```bash
TEA_ENABLED=true
TEA_HOME=/vol1/@team/code/tea
TEA_PYTHON=/vol1/@team/code/tea/.venv/bin/python
TEA_CLI_TIMEOUT_SEC=120
TEA_KB_TENANT=tea
TEA_TRANSPORT=mcp
# KB MCP 瘦身：false 时 Cursor 需同时挂 tea MCP（见 docs/tech/MCP.md）
# KB_MCP_EMBED_TEA=false
TEA_INGEST_AFTER_SEED=true
```

---

## 6. 与 NAS / tea 部署的关系

| 拓扑 | 说明 |
|------|------|
| Mac KB + NAS 中间件 + NAS/MAC TEA | `TEA_HOME` 指向本机 tea  clone；ingest 读本机 `reports/` |
| NAS 双应用（见 `NAS_APP_DEPLOY.md`） | `@team/code/tea` + `@team/code/enterprise-kb-py`；ingest cron 在 NAS；`TEA_HOME` 用相对同机路径 |
| 仅 sync docs | 继续用 `tea/ops/sync-docs-to-nas.sh`；ingest 只扫 `docs/` 也可独立启用 |

**不需要**为整合把 TEA 打成 Docker；与现有 **venv + launchd** 模型一致。

---

## 7. 安全与审计

| 项 | 措施 |
|----|------|
| `tea_config.json` | 不进知识库、不 ingest |
| 子进程 | 固定 argv 白名单，禁止 `shell=True` |
| 审计 | `_audit_from_request` 增加 `action=tea_tool`, `tool_name`, `exit_code` |
| 多租户 | 工具仅绑定 `TEA_KB_TENANT`；其他 tenant 调用 `tea_*` → 403 或隐藏 tools |
| MCP | `AUTH_ENABLED` 时 MCP 仍无 HTTP 鉴权 — TEA tool 生产环境建议仅内网 Web 或 HTTP MCP Phase 2 |

---

## 8. 实施分期

| 阶段 | 交付 | 验收 |
|------|------|------|
| **P0** | `tea_adapter` + `scripts/tea-ingest-reports.sh` + cron 文档 | 问「今天 SEED 裁决」能引用昨日入库 SEED；`tea seed-show` 脚本通 |
| **P1** | Orchestrator + 只读 `tea_*` + Web 展示 tool 痕迹 | 对话框「今天市场天气」返回与 CLI 一致 |
| **P2** | MCP `tea_*` + ingest `docs/` | ✅ MCP 已注册；`POST …/ingest?include_docs=true` + 「同步 TEA docs」 |
| **P3** | `tea_eval` + admin 确认 UI | ✅ `POST /api/integrations/tea/eval` + 高级面板模拟评估 |
| **P4** | 混合路由 + ingest 去重 + 编排统一层 | ✅ `TEA_HYBRID_RAG`、`filter_tea_report_files`、`tea/service.py`、SSE `[TOOL_START]`、`toolsUsed`、cron 脚本 |

---

## 9. 测试

- `tests/test_tea_adapter.py`：mock `subprocess.run`，断言 argv / timeout。  
- `tests/test_tea_ingest.py`：临时目录 fake `SEED_*.md` → ingest → `list_by_tenant(tea)`。  
- `tests/test_chat_tea_tools.py`：mock adapter，断言 orchestrator 路由。

---

## 10. 不在范围内

- 券商下单、自动 `seed-plan --force` 由对话触发（默认不做）。  
- 将 TEA 全套逻辑迁入 `app/` monorepo。  
- 替代 TEA 交互菜单 — CLI 仍是运维主路径。

---

## 11. 参考

- TEA：`docs/tech/01-architecture.md`、`docs/tech/02-api-specs.md`、`docs/prd/02-daily-workflow.md`  
- KB：`docs/tech/MCP.md`、`docs/enterprise/NAS_APP_DEPLOY.md`、F14 租户隔离
