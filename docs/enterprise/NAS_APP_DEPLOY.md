# NAS 应用部署（参考 TEA 运维方式）

> **中间件**（Redis / PG / ES / MinIO）仍用 Docker，见 [NAS_MIDDLEWARE_RUNBOOK.md](./NAS_MIDDLEWARE_RUNBOOK.md)。  
> **应用**（FastAPI + 本地 Embedding）按 **TEA 同款**：`rsync` 推代码 → NAS 上 **Python venv + 脚本/systemd**，**不**为应用再套一层 Docker。

---

## 1. 与 TEA 的对照

| 项 | TEA（`/vol1/@team/code/tea`） | 企业知识库 |
|----|-------------------------------|------------|
| 同步 | `rsync` 排除 `data/`、`reports/`、`.venv` | `ops/sync-app-to-nas.sh` 排除 `data/`、`.env`、`.venv` |
| 运行 | `python3 -m tea …` + **cron** | **uvicorn** 常驻 + **systemd 用户单元**（或 `kb-app-ctl.sh`） |
| 本机开发 | Mac `~/Downloads/code/…` | 同左 |
| SSH | `ssh -p 97 sir@192.168.1.72` | 同左（账号见 tea `ops/nas-deploy-private.md`，勿提交 Git） |
| 中间件 | 无 | `/vol1/1000/enterprise-kb-middleware/` Docker compose |

推荐分工：

- **NAS**：中间件 Docker + 应用 venv（7×24 内网访问 `http://192.168.1.72:8081`）
- **Mac**：改代码 → `./ops/sync-app-to-nas.sh` 或 `./scripts/remote-nas-app-deploy.sh`

---

## 2. 目录

| 内容 | NAS 路径 |
|------|----------|
| 应用代码 | `/vol1/@team/code/enterprise-kb-py/`（与 tea 并列） |
| 应用 `.env` | 同上（**不同步** Mac 的 `.env`，各自维护） |
| 应用数据 | `…/data/`（Chroma 回退、SQLite 元数据、模型缓存） |
| 应用日志 | `…/logs/kb-app.log` |
| 中间件 compose | `/vol1/1000/enterprise-kb-middleware/` |

---

## 3. 首次部署（NAS）

### 3.1 启动中间件

```bash
# Mac
cd ~/Downloads/code/enterprise-kb-py
export NAS_SSH_PASS='…'
./scripts/remote-nas-middleware-up.sh
```

### 3.2 在 NAS 上准备 `.env`

SSH 到 NAS 后：

```bash
cd /vol1/@team/code/enterprise-kb-py
cp .env.example .env
```

**同机部署**（应用与 Docker 中间件都在 NAS）建议至少：

```bash
# 走本机回环，不要用 192.168.1.72 绕一圈
MIDDLEWARE_HOST=127.0.0.1

DEEPSEEK_API_KEY=sk-…          # 必填
POSTGRES_PASSWORD=…            # 与 middleware 目录 .env 一致
MINIO_ROOT_PASSWORD=…

VECTOR_STORE=pgvector          # 可选；PG 未就绪会自动回退 Chroma
STORAGE_BACKEND=s3             # 可选；MinIO 未就绪回退 local
CONVERSATION_STORE=auto

# 低内存 NAS：先纯向量，ES 就绪后再 hybrid
RAG_RETRIEVAL_MODE=vector
RAG_USE_RERANK=false
ES_JAVA_OPTS=-Xms256m -Xmx256m

PORT=8081
AUTH_ENABLED=false             # 内网 Demo；生产改 true + JWT_SECRET
```

### 3.3 从 Mac 同步代码并启动

```bash
cd ~/Downloads/code/enterprise-kb-py
export NAS_SSH_PASS='…'
chmod +x ops/*.sh scripts/remote-nas-app-deploy.sh
./scripts/remote-nas-app-deploy.sh
```

或分步：

```bash
./ops/sync-app-to-nas.sh
ssh -p 97 sir@192.168.1.72
cd /vol1/@team/code/enterprise-kb-py
./ops/kb-app-ctl.sh setup
./ops/kb-app-ctl.sh start
./ops/kb-app-ctl.sh status
```

浏览器：`http://192.168.1.72:8081`

---

## 4. 推荐：systemd 用户服务（比 nohup 好维护）

```bash
ssh -p 97 sir@192.168.1.72
cd /vol1/@team/code/enterprise-kb-py
./ops/kb-app-ctl.sh stop          # 若已用 nohup 跑过
./ops/kb-app-ctl.sh setup
./ops/install-systemd-kb.sh
loginctl enable-linger "$USER"    # NAS 重启后仍拉起用户服务
systemctl --user enable --now enterprise-kb
systemctl --user status enterprise-kb
journalctl --user -u enterprise-kb -f   # 或 tail -f logs/kb-app.log
```

---

## 5. 日常更新（与 TEA §6 相同节奏）

**只同步代码，不覆盖 NAS 的 `.env` / `data/`：**

```bash
cd ~/Downloads/code/enterprise-kb-py
./ops/sync-app-to-nas.sh
ssh -p 97 sir@192.168.1.72 \
  'cd /vol1/@team/code/enterprise-kb-py && ./ops/kb-app-ctl.sh restart'
```

一键：

```bash
export NAS_SSH_PASS='…'
./scripts/remote-nas-app-deploy.sh
```

依赖变更（`requirements.txt`）时：

```bash
SETUP=1 ./scripts/remote-nas-app-deploy.sh
```

---

## 6. NAS 重启清单

```bash
ssh -p 97 sir@192.168.1.72

# 1) Docker 引擎 + 中间件
sudo systemctl start docker
cd /vol1/1000/enterprise-kb-middleware
export DOCKER_SUDO=1   # 若需要
./scripts/middleware-ctl.sh up && ./scripts/middleware-ctl.sh verify

# 2) 应用
systemctl --user start enterprise-kb
# 或未装 systemd 时：
# cd /vol1/@team/code/enterprise-kb-py && ./ops/kb-app-ctl.sh start
```

Mac 侧也可：`./scripts/remote-nas-middleware-up.sh` 再 `remote-nas-app-deploy.sh`。

---

## 7. 资源与降级

| 风险 | 建议 |
|------|------|
| NAS 内存 5～6GB | `RAG_RETRIEVAL_MODE=vector`，关 rerank；ES heap 256m |
| 首次 Embedding 下载慢 | 在 NAS 上 `./start.sh` 试跑一次或预置 `data/models/` |
| 仍想用 Mac 跑应用 | 保持现状：`MIDDLEWARE_HOST=192.168.1.72`，**不要**在 NAS 启应用 |

---

## 8. 脚本索引

| 脚本 | 位置 | 作用 |
|------|------|------|
| `sync-app-to-nas.sh` | `ops/` | Mac → NAS rsync |
| `kb-app-ctl.sh` | `ops/` | setup / start / stop / status / logs |
| `install-systemd-kb.sh` | `ops/` | 安装 `~/.config/systemd/user/enterprise-kb.service` |
| `remote-nas-app-deploy.sh` | `scripts/` | sync + NAS restart |
| `remote-nas-middleware-up.sh` | `scripts/` | 中间件 Docker |

私有账号密码：继续写在 **tea** 的 `ops/nas-deploy-private.md`（gitignore），本仓库文档不写密码。
