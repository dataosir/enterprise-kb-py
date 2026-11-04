#!/usr/bin/env bash
# NAS / Linux 上运行 FastAPI（venv + uvicorn，无 Docker）
#
# 用法（在 KB_HOME 根目录）:
#   export KB_HOME=/vol1/@team/code/enterprise-kb-py   # 可选，默认仓库根
#   ./ops/kb-app-ctl.sh setup    # 首次：venv + pip
#   ./ops/kb-app-ctl.sh start    # 后台启动
#   ./ops/kb-app-ctl.sh stop
#   ./ops/kb-app-ctl.sh restart
#   ./ops/kb-app-ctl.sh status
#   ./ops/kb-app-ctl.sh logs     # tail -f logs/kb-app.log
set -euo pipefail

case "${BASH_SOURCE[0]}" in
  */*) SELF_DIR="${BASH_SOURCE[0]%/*}" ;;
  *)   SELF_DIR="." ;;
esac
ROOT="$(cd -- "$SELF_DIR/.." && pwd)"
export KB_HOME="${KB_HOME:-$ROOT}"
cd -- "$KB_HOME"

PID_FILE="${KB_HOME}/logs/kb-app.pid"
LOG_FILE="${KB_HOME}/logs/kb-app.log"
PORT="${PORT:-8081}"

# shellcheck source=scripts/common.sh
source "${KB_HOME}/scripts/common.sh"

load_env() {
  if [[ ! -f "${KB_HOME}/.env" ]]; then
    error "缺少 ${KB_HOME}/.env — 请 cp .env.example .env 并配置"
    exit 1
  fi
}

is_running() {
  [[ -f "${PID_FILE}" ]] || return 1
  local pid
  pid="$(cat "${PID_FILE}")"
  kill -0 "${pid}" 2>/dev/null
}

cmd="${1:-}"
shift || true

case "${cmd}" in
  setup)
    load_env
    ensure_venv
    info "安装 Python 依赖..."
    rm -f "${VENV_DIR}/.deps-installed"
    ensure_dependencies
    ensure_data_dirs
    mkdir -p "${KB_HOME}/logs"
    info "setup 完成"
    ;;
  start)
    load_env
    ensure_venv
    ensure_dependencies
    ensure_data_dirs
    mkdir -p "${KB_HOME}/logs"
    if is_running; then
      warn "已在运行 pid=$(cat "${PID_FILE}")"
      exit 0
    fi
    export UVICORN_RELOAD=false
    info "启动 uvicorn → 0.0.0.0:${PORT}（日志 ${LOG_FILE}）"
    nohup "${VENV_DIR}/bin/uvicorn" app.main:app \
      --host 0.0.0.0 --port "${PORT}" >>"${LOG_FILE}" 2>&1 &
    echo $! >"${PID_FILE}"
    sleep 1
    if is_running; then
      info "已启动 pid=$(cat "${PID_FILE}")"
    else
      error "启动失败，查看 ${LOG_FILE}"
      exit 1
    fi
    ;;
  stop)
    if ! is_running; then
      warn "未运行"
      rm -f "${PID_FILE}"
      exit 0
    fi
    pid="$(cat "${PID_FILE}")"
    kill "${pid}" 2>/dev/null || true
    for _ in 1 2 3 4 5; do
      is_running || break
      sleep 1
    done
    if is_running; then
      kill -9 "${pid}" 2>/dev/null || true
    fi
    rm -f "${PID_FILE}"
    info "已停止"
    ;;
  restart)
    "${SELF_DIR}/kb-app-ctl.sh" stop || true
    "${SELF_DIR}/kb-app-ctl.sh" start
    ;;
  status)
    if is_running; then
      echo "running pid=$(cat "${PID_FILE}") port=${PORT} KB_HOME=${KB_HOME}"
      curl -sf "http://127.0.0.1:${PORT}/api/health" >/dev/null && echo "health: ok" || echo "health: fail"
    else
      echo "stopped KB_HOME=${KB_HOME}"
      exit 1
    fi
    ;;
  logs)
    tail -f "${LOG_FILE}"
    ;;
  *)
    echo "用法: $0 {setup|start|stop|restart|status|logs}" >&2
    exit 1
    ;;
esac
