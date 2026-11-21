# MCP Server（stdio）

> 将企业知识库 RAG 暴露为 [Model Context Protocol](https://modelcontextprotocol.io/) Tools，供 Cursor、goose、Claude Desktop 等 **MCP 客户端**自动调用。与 FastAPI `:8081` **并行**：共用 `data/`、`.env` 与 `RagEngine` 逻辑。

## 架构

```
MCP 客户端 ──stdio JSON-RPC──► app/mcp/server.py ──► RagEngine / DocumentStore
浏览器     ──HTTP/SSE────────► app/main.py        ──► 同上
```

- **模式 A（默认）**：MCP 子进程直接 `import` `RagEngine`（与 Web 首次请求同样会加载 Embedding / Chroma）。
- **模式 B（规划）**：MCP 仅 `httpx` 调 `KB_API_BASE_URL`，统一 HTTP 鉴权 — 尚未实现。

## 安装

```bash
make install-mcp
# 或: .venv/bin/pip install -r requirements-mcp.txt
```

依赖：`mcp` 2.x（`MCPServer`，非 1.x 的 `FastMCP`）。

## Tools

| Tool | 说明 | HTTP 等价 |
|------|------|-----------|
| `kb_health` | 健康与文档/向量状态 | `GET /api/health` |
| `kb_list_documents` | 文档列表 | `GET /api/documents` |
| `kb_search` | 仅检索，不调 LLM | `GET /api/chat/sources?question=` |
| `kb_ask` | RAG 问答（非流式） | `POST /api/chat` |

返回值为 **JSON 字符串**（字段与 API 一致，如 `conversationId` 驼峰）。

## 本地调试

Web 与 MCP 可同时运行（只读检索/问答；上传仍建议走 Web/API）：

```bash
make dev          # :8081
# MCP 需由客户端或 Inspector 连接 stdio，勿在终端裸跑期待交互
```

## Cursor 配置示例

在项目或用户 MCP 配置中增加（路径按本机修改）：

```json
{
  "mcpServers": {
    "enterprise-kb": {
      "command": "/Users/you/enterprise-kb-py/.venv/bin/python",
      "args": [
        "/Users/you/enterprise-kb-py/scripts/mcp_kb_server.py"
      ],
      "env": {
        "PYTHONPATH": "/Users/you/enterprise-kb-py"
      }
    }
  }
}
```

重启 MCP / Agent 后，对话中模型可看到上述 Tools 并按需调用。

## TEA 独立 MCP（P0 / P2）

TEA 仓库提供 **第二个** stdio Server（`tea_*` 只读工具），与内嵌在 `enterprise-kb` MCP 中的同名工具 **JSON 契约一致**。

| 部署方式 | `KB_MCP_EMBED_TEA` | Cursor / goose 配置 |
|----------|-------------------|---------------------|
| **兼容（默认）** | `true` | 只配 `enterprise-kb` 即可（`TEA_ENABLED=true` 时含 `tea_*`） |
| **双 Server（推荐内网）** | `false` | 同时配 `enterprise-kb` + `tea`；KB MCP 仅 `kb_*` |

设置 `KB_MCP_EMBED_TEA=false` 后需 **重启 MCP 子进程**（重载 Cursor MCP 或 goose extension）。Web 对话框不受影响，仍走 `app/integrations/tea/transport.py`。

| 项目 | 启动脚本 | 文档 |
|------|----------|------|
| TEA | `tea/scripts/mcp_tea_server.py` | `tea/docs/tech/MCP.md` |
| KB | `scripts/mcp_kb_server.py` | 本文 |

双 Server 配置示例（路径按本机修改）：

```json
{
  "mcpServers": {
    "enterprise-kb": {
      "command": "/Users/you/enterprise-kb-py/.venv/bin/python",
      "args": ["/Users/you/enterprise-kb-py/scripts/mcp_kb_server.py"],
      "env": { "PYTHONPATH": "/Users/you/enterprise-kb-py" }
    },
    "tea": {
      "command": "/Users/you/tea/.venv/bin/python",
      "args": ["/Users/you/tea/scripts/mcp_tea_server.py"],
      "env": {
        "TEA_HOME": "/Users/you/tea",
        "PYTHONPATH": "/Users/you/tea"
      }
    }
  }
}
```

Web 对话框与 KB 内嵌 MCP 的 `tea_*` 均经 `app/integrations/tea/transport.py`：`TEA_TRANSPORT=subprocess`（默认，子进程 CLI）或 `mcp`（短连接 stdio 调 tea 独立 Server）。`tea_eval` 在 `mcp` 模式下仍回退子进程（tea MCP P0 未暴露 eval）。

## goose

在 goose 的 MCP / extensions 配置中使用相同的 **command + args + env** 启动 `scripts/mcp_kb_server.py`（字段名以 goose 文档为准）。

## 安全说明

- stdio MCP **不经过** `AuthMiddleware`。`AUTH_ENABLED=true` 时，HTTP 有鉴权但 **直连 RAG 的 MCP 仍等同本机进程权限**。
- 生产或共享环境：优先仅在本机启用 MCP，或待 **HTTP 桥接模式** 落地后统一 Bearer 校验。
- 删库、改 RAG 参数、上传等写操作 **未** 暴露为 MCP Tool。

## 代码入口

| 路径 | 职责 |
|------|------|
| `scripts/mcp_kb_server.py` | 客户端配置的启动脚本 |
| `app/mcp/server.py` | `MCPServer` 与 `@mcp.tool` 注册 |
| `app/mcp/handlers.py` | 可单测的业务逻辑 |
| `app/mcp/bootstrap.py` | 懒加载 engine + `bootstrap_sample_docs` |

## 故障排查

| 现象 | 处理 |
|------|------|
| 首问很慢 | 首次加载 BGE + Chroma，与 Web 冷启动相同 |
| 与 Web 结果不一致 | 确认共用同一 `data/` 目录与工作目录 |
| `ModuleNotFoundError: app` | 配置里设置 `PYTHONPATH` 为仓库根目录 |
| Chroma 锁 / 损坏 | 避免两进程同时 **写入**；MVP 以读为主 |

## 测试

```bash
make test   # 含 tests/test_mcp_tools.py，无需 import mcp
```
