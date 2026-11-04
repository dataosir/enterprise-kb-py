#!/usr/bin/env bash
# 安装 systemd **用户** 单元（推荐 NAS 7×24；比 nohup 易维护）
#
# 用法:
#   cd /vol1/@team/code/enterprise-kb-py
#   ./ops/kb-app-ctl.sh setup
#   ./ops/install-systemd-kb.sh
#   systemctl --user enable --now enterprise-kb
#
# 断电重启后仍运行（一次性）:
#   loginctl enable-linger "$USER"
set -euo pipefail

case "${BASH_SOURCE[0]}" in
  */*) SELF_DIR="${BASH_SOURCE[0]%/*}" ;;
  *)   SELF_DIR="." ;;
esac
ROOT="$(cd -- "$SELF_DIR/.." && pwd)"
KB_HOME="${KB_HOME:-$ROOT}"
UNIT_NAME="enterprise-kb.service"
TEMPLATE="${SELF_DIR}/enterprise-kb.service.template"
USER_UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if [[ ! -x "${KB_HOME}/.venv/bin/uvicorn" ]]; then
  echo "[ERROR] 先执行: KB_HOME=${KB_HOME} ${SELF_DIR}/kb-app-ctl.sh setup" >&2
  exit 1
fi
if [[ ! -f "${KB_HOME}/.env" ]]; then
  echo "[ERROR] 缺少 ${KB_HOME}/.env" >&2
  exit 1
fi

mkdir -p "${USER_UNIT_DIR}" "${KB_HOME}/logs"
sed -e "s|__KB_HOME__|${KB_HOME}|g" "${TEMPLATE}" >"${USER_UNIT_DIR}/${UNIT_NAME}"

systemctl --user daemon-reload
echo "已写入 ${USER_UNIT_DIR}/${UNIT_NAME}"
echo ""
echo "下一步:"
echo "  loginctl enable-linger \"\$USER\"    # 可选，NAS 重启后自动拉起"
echo "  systemctl --user enable --now ${UNIT_NAME}"
echo "  systemctl --user status ${UNIT_NAME}"
echo ""
echo "若已用 kb-app-ctl.sh 启动过 nohup 进程，请先: ./ops/kb-app-ctl.sh stop"
