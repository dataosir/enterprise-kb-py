#!/usr/bin/env bash
# 本机代码 → NAS（不覆盖 NAS 上的 .env / data / logs / .venv）
# 用法与 tea ops/nas-deploy-private.md §6 相同：
#   cd ~/Downloads/code/enterprise-kb-py
#   chmod +x ops/sync-app-to-nas.sh
#   ./ops/sync-app-to-nas.sh
# 认证：SSH 公钥；或 export NAS_SSH_PASS=... 且 brew install sshpass
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAS_HOST="${NAS_HOST:-192.168.1.72}"
NAS_PORT="${NAS_PORT:-97}"
NAS_USER="${NAS_USER:-sir}"
NAS_KB="${NAS_KB:-/vol1/@team/code/enterprise-kb-py}"
DEST="${NAS_USER}@${NAS_HOST}:${NAS_KB}/"

RSYNC_SSH="ssh -p ${NAS_PORT} -o StrictHostKeyChecking=accept-new"
RSYNC=(rsync -avz --itemize-changes
  --exclude .git
  --exclude .DS_Store
  --exclude __pycache__
  --exclude '*.pyc'
  --exclude .pytest_cache
  --exclude .venv
  --exclude .env
  --exclude data
  --exclude logs
)

run_rsync() {
  if [[ -n "${NAS_SSH_PASS:-}" ]] && command -v sshpass >/dev/null 2>&1; then
    SSHPASS="$NAS_SSH_PASS" sshpass -e "${RSYNC[@]}" -e "$RSYNC_SSH" "$@"
  else
    "${RSYNC[@]}" -e "$RSYNC_SSH" "$@"
  fi
}

ssh_mkdir() {
  if [[ -n "${NAS_SSH_PASS:-}" ]] && command -v sshpass >/dev/null 2>&1; then
    SSHPASS="$NAS_SSH_PASS" sshpass -e ssh -p "${NAS_PORT}" -o StrictHostKeyChecking=accept-new \
      "${NAS_USER}@${NAS_HOST}" "$1"
  else
    ssh -p "${NAS_PORT}" -o StrictHostKeyChecking=accept-new "${NAS_USER}@${NAS_HOST}" "$1"
  fi
}

echo "→ 同步应用到 ${NAS_USER}@${NAS_HOST}:${NAS_KB}"
ssh_mkdir "mkdir -p '${NAS_KB}/logs' '${NAS_KB}/data'"

run_rsync "${ROOT}/" "${DEST}"

echo ""
echo "完成。NAS 上首次还需："
echo "  cd ${NAS_KB} && cp -n .env.example .env   # 编辑 DEEPSEEK_API_KEY、MIDDLEWARE_HOST=127.0.0.1"
echo "  ./ops/kb-app-ctl.sh setup && ./ops/kb-app-ctl.sh restart"
echo "详见 docs/enterprise/NAS_APP_DEPLOY.md"
