# NAS 中间件运维手册（局域网 `192.168.1.72`）

> 适用场景：**Redis / PostgreSQL+pgvector / Elasticsearch / MinIO** 跑在 NAS Docker 上。  
> 应用可在 Mac 或 NAS（venv，见 [NAS_APP_DEPLOY.md](./NAS_APP_DEPLOY.md)）。  
> 通用安装说明仍见 [MIDDLEWARE_SETUP.md](./MIDDLEWARE_SETUP.md)；本文是 **中间件重启清单**。

---

## 1. 拓扑与端口

| 服务 | 容器名 | NAS 端口 | Mac `.env` 自动拼接 |
|------|--------|----------|---------------------|
| Redis | `kb-redis` | **6379** | `REDIS_URL=redis://192.168.1.72:6379/0` |
| PostgreSQL + pgvector | `kb-postgres` | **5433** → 容器 5432 | `DATABASE_URL=postgresql://kb:…@192.168.1.72:5433/enterprise_kb` |
| Elasticsearch | `kb-elasticsearch` | **9200** | `ES_URL=http://192.168.1.72:9200` |
| MinIO | `kb-minio` | **9000** API / **9001** 控制台 | `S3_ENDPOINT=http://192.168.1.72:9000` |

**Mac 应用侧（与本机 `.env` 一致）：**

```bash
MIDDLEWARE_HOST=192.168.1.72
# 密码与 NAS 上 docker compose 使用的 .env 必须相同（POSTGRES_*、MINIO_*）
```

可选企业能力（中间件就绪后再开）：

```bash
VECTOR_STORE=pgvector
STORAGE_BACKEND=s3
CONVERSATION_STORE=auto
RAG_RETRIEVAL_MODE=hybrid   # 需 ES + IK 插件
```

---

## 2. SSH 登录 NAS

与 **tea** 项目 `ops/nas-deploy-private.md` 相同（**密码勿写入 Git**，见该私有手册）：

| 项 | 值 |
|----|-----|
| 主机 | `192.168.1.72` |
| SSH 端口 | **97** |
| 用户 | `sir`（或 `archer`） |

```bash
ssh -p 97 sir@192.168.1.72
```

若 22 端口不通、97 可通，属于正常现象（飞牛等 NAS 常改 SSH 端口）。

**Mac 一键同步 + 启动（与 tea `NAS_SSH_PASS` 用法相同）：**

```bash
cd ~/Downloads/code/enterprise-kb-py
export NAS_SSH_PASS='…'   # 未配 SSH 公钥时；需 brew install sshpass
chmod +x scripts/remote-nas-middleware-up.sh
./scripts/remote-nas-middleware-up.sh
```

---

## 2.1 NAS 上的 compose 目录（重要）

当前 **已在运行的** `kb-*` 容器来自：

```text
/vol1/1000/enterprise-kb-middleware/
```

`scripts/sync-middleware-to-nas.sh` 与 `remote-nas-middleware-up.sh` **默认同步到此目录**（可通过 `NAS_DIR=…` 覆盖）。

另可保留副本目录 `/vol1/@team/code/enterprise-kb-py/`（与 tea 并列），但 **不要** 在未停旧容器的情况下在新目录再 `compose up`，否则会报容器名冲突。

---

## 2.2 NAS 重启后先启 Docker 引擎

飞牛 NAS 断电后 `docker.service` 可能处于 **failed**，需先：

```bash
ssh -p 97 sir@192.168.1.72
echo '你的sudo密码' | sudo -S systemctl start docker
sudo systemctl status docker   # 应为 active (running)
```

` sir` 已加入 `docker` 组时，**重新 SSH 登录一次** 后可不用 sudo 执行 `docker`；否则在 NAS 上：

```bash
export DOCKER_SUDO=1
./scripts/middleware-ctl.sh up
```

（`middleware-ctl.sh` 会在无 docker 权限时自动尝试 `sudo docker`。）

---

## 3. 首次部署（NAS 上只需做一次）

### 3.1 在 NAS 上准备目录

**生产目录（当前容器所在）：**

```text
/vol1/1000/enterprise-kb-middleware/
```

可选归档路径（与 tea 并列，需自行迁移后再用）：

```text
/vol1/@team/code/enterprise-kb-py/
```

### 3.2 从 Mac 同步文件（推荐）

在 **Mac 项目根目录**：

```bash
chmod +x scripts/sync-middleware-to-nas.sh scripts/middleware-ctl.sh
export NAS_USER=sir          # 改成你的 NAS 用户
export NAS_PORT=97
./scripts/sync-middleware-to-nas.sh
```

脚本会同步：`docker-compose.enterprise.yml`、`.env`、`scripts/init-pgvector.sql`、`middleware-ctl.sh` 等。

### 3.3 在 NAS 上启动

```bash
ssh -p 97 sir@192.168.1.72
cd /vol1/1000/enterprise-kb-middleware
chmod +x scripts/middleware-ctl.sh

# NAS 上 .env 必须含 ES_JAVA_OPTS（低内存 NAS），并与 Mac 密码一致
grep ES_JAVA_OPTS .env   # 应为 -Xms256m -Xmx256m

export DOCKER_SUDO=1     # 若 docker 仍 permission denied
./scripts/middleware-ctl.sh up
./scripts/middleware-ctl.sh ps
./scripts/middleware-ctl.sh verify
```

**Elasticsearch 首次启动约 1～2 分钟**（256MB 堆），`verify` 里 ES 失败时可等一会再试。

### 3.4 混合检索：安装 IK 分词（可选，做一次）

```bash
./scripts/middleware-ctl.sh ik
# 验证
curl -s "http://192.168.1.72:9200/_cluster/health?pretty"
docker exec kb-elasticsearch bin/elasticsearch-plugin list
# 应包含 analysis-ik
```

---

## 4. 日常重启（NAS 关机 / 断电 / 更新后）

在 NAS 上执行：

```bash
cd /vol1/1000/enterprise-kb-middleware
export DOCKER_SUDO=1
./scripts/middleware-ctl.sh up
./scripts/middleware-ctl.sh verify
```

仅重启某一服务：

```bash
./scripts/middleware-ctl.sh restart redis
./scripts/middleware-ctl.sh restart elasticsearch
```

停止（**不删数据卷**）：

```bash
./scripts/middleware-ctl.sh down
```

查看日志：

```bash
./scripts/middleware-ctl.sh logs elasticsearch
docker logs -f kb-postgres --tail 50
```

---

## 5. 从 Mac 验证（应用启动前）

```bash
# Redis
nc -zv 192.168.1.72 6379

# PostgreSQL
nc -zv 192.168.1.72 5433

# Elasticsearch
curl -s --connect-timeout 5 "http://192.168.1.72:9200/_cluster/health?pretty"

# MinIO
curl -s --connect-timeout 5 "http://192.168.1.72:9000/minio/health/live"
```

全部 OK 后，Mac 上：

```bash
cd /Users/renwentao/Downloads/code/enterprise-kb-py
./start.sh
```

日志中 **不应再出现** `Connection refused` 连 `192.168.1.72`；若仍降级，检查 `.env` 中 `MIDDLEWARE_HOST` 与 NAS 防火墙是否放行上述端口。

---

## 6. MinIO 控制台

浏览器打开：`http://192.168.1.72:9001`  
登录用户/密码 = `.env` 中 `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`。  
应用会自动使用 bucket `enterprise-kb`（不存在时 S3 客户端会尝试创建）。

---

## 7. 常见问题

| 现象 | 处理 |
|------|------|
| Mac 日志 `Redis unavailable … 192.168.1.72:6379` | NAS 上 `sudo systemctl start docker` 后 `./scripts/middleware-ctl.sh up` |
| `docker: permission denied` | `sudo usermod -aG docker sir` 后重新 SSH；或 `export DOCKER_SUDO=1` |
| `docker.service` failed（断电后） | `sudo systemctl start docker` |
| ES 容器反复重启 / JVM crash | `.env` 增加 `ES_JAVA_OPTS=-Xms256m -Xmx256m`，`compose up -d --force-recreate elasticsearch` |
| ES `verify` 慢或 unhealthy | 5GB 内存 NAS 首次启动 ES 可 **3～5 分钟**；多等一会再 `curl :9200` |
| `PostgreSQL/pgvector 不可用，已回退 Chroma` | 检查 5433、`.env` 密码与 NAS 容器一致；改密码后运行 `./scripts/reset-pg-password.sh` |
| ES 每次问答卡 3～4 秒 | NAS 未启动 ES 时应用仍会探测；启动 ES 或 Mac 上暂时 `RAG_RETRIEVAL_MODE=vector` |
| 6GB 内存 NAS OOM | 保持 `ES_JAVA_OPTS=-Xms256m -Xmx256m`；关闭 rerank |

---

## 8. 危险操作（慎用）

```bash
# 删除所有中间件数据卷（Redis/PG/ES/MinIO 清空）
docker compose -f docker-compose.enterprise.yml down -v
```

删卷后需在 Mac 应用侧 **重建索引 / 重新上传文档**。

---

## 9. 应用也上 NAS（可选）

中间件仍用本文 Docker 栈；应用按 TEA 方式 **rsync + venv**，见 **[NAS_APP_DEPLOY.md](./NAS_APP_DEPLOY.md)**。  
Mac 一键：`./scripts/remote-nas-app-deploy.sh`（代码目录默认 `/vol1/@team/code/enterprise-kb-py`）。

---

## 10. 一键命令速查

```bash
# Mac → 同步 + 远程启动（SSH 同 tea：公钥 或 NAS_SSH_PASS + sshpass）
export NAS_USER=sir NAS_PORT=97
export NAS_SSH_PASS='…'   # 可选
./scripts/remote-nas-middleware-up.sh

# 或分步
./scripts/sync-middleware-to-nas.sh
ssh -p 97 sir@192.168.1.72 'cd /vol1/1000/enterprise-kb-middleware && export DOCKER_SUDO=1 && ./scripts/middleware-ctl.sh up && ./scripts/middleware-ctl.sh verify'
```

### 运维记录（2026-11-04）

- 已从 Mac SSH 启动 `docker.service`（此前自 10-28 起为 failed）。
- 中间件栈已在 `/vol1/1000/enterprise-kb-middleware` **force-recreate**，Redis / PostgreSQL / MinIO 正常；ES 需 `ES_JAVA_OPTS` 且启动较慢。
- `sir` 已加入 `docker` 组；**新开 SSH 会话** 后可无 sudo 跑 `docker`。
- Mac `.env` 已补 `ES_JAVA_OPTS=-Xms256m -Xmx256m` 并 rsync 到 NAS。

---

**文档维护：** NAS IP / SSH 端口 / 目录若变更，改本文 §1～§2 与 `scripts/sync-middleware-to-nas.sh` 中的默认值即可。
