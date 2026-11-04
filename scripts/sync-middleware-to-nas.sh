#!/usr/bin/env bash
# 将中间件所需文件同步到 NAS，随后在 NAS 上执行 middleware-ctl.sh up
#
# 用法（在本机 Mac 项目根目录）:
#   export NAS_USER=sir          # 或 archer，与你在 NAS 上的账号一致
#   export NAS_PORT=97           # 飞牛等 NAS 常见非 22 端口
#   ./scripts/sync-middleware-to-nas.sh
#   ssh -p "$NAS_PORT" "$NAS_USER@$NAS_HOST" 'cd /vol1/1000/enterprise-kb-middleware && ./scripts/middleware-ctl.sh up'
#
# 认证：SSH 公钥；或 export NAS_SSH_PASS=... 且安装 sshpass
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAS_HOST="${NAS_HOST:-192.168.1.72}"
NAS_PORT="${NAS_PORT:-97}"
NAS_USER="${NAS_USER:-sir}"
NAS_DIR="${NAS_DIR:-/vol1/1000/enterprise-kb-middleware}"
DEST="${NAS_USER}@${NAS_HOST}:${NAS_DIR}"

RSYNC_SSH="ssh -p ${NAS_PORT} -o StrictHostKeyChecking=accept-new"
RSYNC=(rsync -avz --itemize-changes)

run_rsync() {
  if [[ -n "${NAS_SSH_PASS:-}" ]] && command -v sshpass >/dev/null 2>&1; then
    SSHPASS="$NAS_SSH_PASS" sshpass -e "${RSYNC[@]}" -e "$RSYNC_SSH" "$@"
  else
    "${RSYNC[@]}" -e "$RSYNC_SSH" "$@"
  fi
}

echo "→ 同步中间件文件到 ${DEST}"
ssh_mkdir() {
  if [[ -n "${NAS_SSH_PASS:-}" ]] && command -v sshpass >/dev/null 2>&1; then
    SSHPASS="$NAS_SSH_PASS" sshpass -e ssh -p "${NAS_PORT}" -o StrictHostKeyChecking=accept-new \
      "${NAS_USER}@${NAS_HOST}" "$1"
  else
    ssh -p "${NAS_PORT}" -o StrictHostKeyChecking=accept-new "${NAS_USER}@${NAS_HOST}" "$1"
  fi
}

ssh_mkdir "mkdir -p '${NAS_DIR}/scripts' '${NAS_DIR}/docs/enterprise'"

run_rsync "${ROOT}/docker-compose.enterprise.yml" "${DEST}/"
run_rsync \
  "${ROOT}/scripts/init-pgvector.sql" \
  "${ROOT}/scripts/middleware-ctl.sh" \
  "${ROOT}/scripts/reset-pg-password.sh" \
  "${DEST}/scripts/"

if [[ -f "${ROOT}/.env" ]]; then
  echo "→ 同步 .env（含数据库/MinIO 密码，勿提交 Git）"
  run_rsync "${ROOT}/.env" "${DEST}/.env"
else
  echo "[WARN] 本机无 .env，请在 NAS 上 cp .env.example .env 并填写密码"
fi

run_rsync "${ROOT}/docs/enterprise/NAS_MIDDLEWARE_RUNBOOK.md" "${DEST}/docs/enterprise/"

echo ""
echo "完成。下一步（SSH 到 NAS）:"
echo "  ssh -p ${NAS_PORT} ${NAS_USER}@${NAS_HOST}"
echo "  cd ${NAS_DIR} && chmod +x scripts/middleware-ctl.sh && ./scripts/middleware-ctl.sh up"
echo "  ./scripts/middleware-ctl.sh verify"
