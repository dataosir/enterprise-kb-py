#!/usr/bin/env bash
# Mac 一键：rsync 应用 → NAS → setup（如需）→ restart
#
# 用法:
#   cd ~/Downloads/code/enterprise-kb-py
#   export NAS_SSH_PASS='…'    # 与 tea 相同，勿提交 Git
#   ./scripts/remote-nas-app-deploy.sh
#
# 可选:
#   NAS_KB=/vol1/@team/code/enterprise-kb-py
#   SKIP_SYNC=1
#   SETUP=1                      # 强制 NAS 上 pip install
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAS_HOST="${NAS_HOST:-192.168.1.72}"
NAS_PORT="${NAS_PORT:-97}"
NAS_USER="${NAS_USER:-sir}"
NAS_KB="${NAS_KB:-/vol1/@team/code/enterprise-kb-py}"

ssh_nas() {
  local cmd="$1"
  if [[ -n "${NAS_SSH_PASS:-}" ]] && command -v sshpass >/dev/null 2>&1; then
    SSHPASS="$NAS_SSH_PASS" sshpass -e ssh -p "${NAS_PORT}" -o StrictHostKeyChecking=accept-new \
      "${NAS_USER}@${NAS_HOST}" "$cmd"
  else
    ssh -p "${NAS_PORT}" -o StrictHostKeyChecking=accept-new "${NAS_USER}@${NAS_HOST}" "$cmd"
  fi
}

if [[ "${SKIP_SYNC:-}" != "1" ]]; then
  chmod +x "${ROOT}/ops/sync-app-to-nas.sh" "${ROOT}/ops/kb-app-ctl.sh"
  NAS_KB="${NAS_KB}" "${ROOT}/ops/sync-app-to-nas.sh"
fi

REMOTE=$(cat <<EOF
set -e
cd '${NAS_KB}'
chmod +x ops/kb-app-ctl.sh ops/install-systemd-kb.sh start.sh scripts/common.sh
export KB_HOME='${NAS_KB}'
if [[ ! -f .env ]]; then
  echo '[WARN] NAS 上无 .env，请 cp .env.example .env 并编辑后重跑'
  exit 1
fi
if [[ ! -x .venv/bin/uvicorn ]] || [[ '${SETUP:-}' == '1' ]]; then
  ./ops/kb-app-ctl.sh setup
fi
./ops/kb-app-ctl.sh restart
./ops/kb-app-ctl.sh status || true
EOF
)

echo "→ NAS 部署应用 (${NAS_USER}@${NAS_HOST}:${NAS_KB})"
ssh_nas "$REMOTE"

echo ""
echo "局域网访问: http://${NAS_HOST}:8081"
echo "中间件未启时: ./scripts/remote-nas-middleware-up.sh"
