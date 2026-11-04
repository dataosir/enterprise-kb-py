#!/usr/bin/env bash
# 从 Mac 同步中间件到 NAS 并启动 Docker 栈（SSH 方式与 tea/ops/sync-docs-to-nas.sh 一致）
#
# 用法:
#   cd /Users/renwentao/Downloads/code/enterprise-kb-py
#   export NAS_SSH_PASS='…'   # 未配公钥时；密码勿提交 Git（可参考 tea/ops/nas-deploy-private.md）
#   ./scripts/remote-nas-middleware-up.sh
#
# 可选:
#   NAS_USER=sir NAS_PORT=97 NAS_DIR=/vol1/1000/enterprise-kb-middleware
#   SKIP_SYNC=1               # 仅远程 up + verify
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAS_HOST="${NAS_HOST:-192.168.1.72}"
NAS_PORT="${NAS_PORT:-97}"
NAS_USER="${NAS_USER:-sir}"
NAS_DIR="${NAS_DIR:-/vol1/1000/enterprise-kb-middleware}"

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
  chmod +x "${ROOT}/scripts/sync-middleware-to-nas.sh" "${ROOT}/scripts/middleware-ctl.sh"
  "${ROOT}/scripts/sync-middleware-to-nas.sh"
fi

echo "→ NAS 启动中间件 (${NAS_USER}@${NAS_HOST}:${NAS_DIR})"

# 远程：先启 docker 引擎，再 compose up（sudo 密码与 SSH 相同时传 NAS_SSH_PASS）
REMOTE=$(cat <<EOF
set -e
cd '${NAS_DIR}'
chmod +x scripts/middleware-ctl.sh
PW='${NAS_SSH_PASS:-}'
if ! docker info >/dev/null 2>&1; then
  if [[ -n "\$PW" ]]; then
    echo "\$PW" | sudo -S systemctl start docker 2>/dev/null || true
  else
    sudo systemctl start docker 2>/dev/null || true
  fi
fi
run_ctl() {
  if docker info >/dev/null 2>&1; then
    ./scripts/middleware-ctl.sh "\$@"
  elif [[ -n "\$PW" ]]; then
    echo "\$PW" | sudo -S env DOCKER_SUDO=1 ./scripts/middleware-ctl.sh "\$@"
  else
    export DOCKER_SUDO=1
    ./scripts/middleware-ctl.sh "\$@"
  fi
}
run_ctl up
sleep 8
run_ctl verify
EOF
)

ssh_nas "$REMOTE"

echo ""
echo "Mac 侧快速探测:"
echo "  nc -zv ${NAS_HOST} 6379 5433 9200 9000"
echo "  curl -s \"http://${NAS_HOST}:9200/_cluster/health?pretty\""
