# 企业知识库 — 外部运维脚本（ops/）

与 **TEA** `ops/` 同级思路：**不在 Python 进程内**做部署，用 shell + systemd。

| 文件 | 用途 |
|------|------|
| [`sync-app-to-nas.sh`](sync-app-to-nas.sh) | Mac rsync 代码到 NAS（不覆盖 `.env` / `data/`） |
| [`kb-app-ctl.sh`](kb-app-ctl.sh) | NAS 上 venv + uvicorn 启停 |
| [`install-systemd-kb.sh`](install-systemd-kb.sh) | 安装 systemd 用户单元 |
| [`enterprise-kb.service.template`](enterprise-kb.service.template) | systemd 模板 |

SOP：[`docs/enterprise/NAS_APP_DEPLOY.md`](../docs/enterprise/NAS_APP_DEPLOY.md)

中间件 Docker：[`scripts/middleware-ctl.sh`](../scripts/middleware-ctl.sh) + [`NAS_MIDDLEWARE_RUNBOOK.md`](../docs/enterprise/NAS_MIDDLEWARE_RUNBOOK.md)

```bash
# Mac 一键
export NAS_SSH_PASS='…'
./scripts/remote-nas-app-deploy.sh
```
