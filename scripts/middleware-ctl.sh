#!/usr/bin/env bash
# 企业中间件栈：启动 / 停止 / 健康检查（在 NAS 或本机项目根目录执行）
#
# 用法:
#   ./scripts/middleware-ctl.sh up          # 拉镜像并后台启动
#   ./scripts/middleware-ctl.sh down        # 停止（保留数据卷）
#   ./scripts/middleware-ctl.sh restart     # 重启全部
#   ./scripts/middleware-ctl.sh ps          # 容器状态
#   ./scripts/middleware-ctl.sh verify      # 从宿主机探测各端口
#   ./scripts/middleware-ctl.sh logs [svc]  # 日志（默认 elasticsearch）
#   ./scripts/middleware-ctl.sh ik          # 安装 ES IK 中文分词（首次混合检索前）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${ROOT_DIR}/docker-compose.enterprise.yml"

# 飞牛 NAS：普通用户默认无 docker.sock 权限，可 export DOCKER_SUDO=1 或加入 docker 组后重新登录
docker_cmd() {
  if [[ "${DOCKER_SUDO:-}" == "1" ]]; then
    sudo docker "$@"
  elif docker info >/dev/null 2>&1; then
    docker "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo docker "$@"
  else
    docker "$@"
  fi
}

COMPOSE=(docker_cmd compose -f "${COMPOSE_FILE}")

cd "${ROOT_DIR}"

if [[ ! -f "${ROOT_DIR}/.env" ]]; then
  echo "[ERROR] 缺少 ${ROOT_DIR}/.env，请先 cp .env.example .env 并配置密码" >&2
  exit 1
fi

# shellcheck disable=SC1091
set -a
source "${ROOT_DIR}/.env"
set +a

HOST="${MIDDLEWARE_HOST:-127.0.0.1}"
HOST="${HOST#http://}"
HOST="${HOST#https://}"
HOST="${HOST%%/*}"

cmd="${1:-}"
shift || true

case "${cmd}" in
  up)
    "${COMPOSE[@]}" pull
    "${COMPOSE[@]}" up -d
    echo ""
    echo "中间件已启动。等待 ES 就绪后执行: ./scripts/middleware-ctl.sh verify"
    ;;
  down)
    "${COMPOSE[@]}" down
    ;;
  restart)
    "${COMPOSE[@]}" restart "$@"
    ;;
  ps)
    "${COMPOSE[@]}" ps
    ;;
  logs)
    svc="${1:-elasticsearch}"
    docker_cmd logs -f "kb-${svc}" --tail 100
    ;;
  ik)
    docker_cmd exec kb-elasticsearch bin/elasticsearch-plugin install -b \
      https://get.infini.cloud/elasticsearch/analysis-ik/8.15.0
    "${COMPOSE[@]}" restart elasticsearch
    echo "IK 已安装，约 30s 后: curl http://${HOST}:9200/_cluster/health?pretty"
    ;;
  verify)
    echo "探测主机: ${HOST}（来自 .env MIDDLEWARE_HOST 或默认 127.0.0.1）"
    echo ""
    if docker_cmd exec kb-redis redis-cli ping 2>/dev/null | grep -q PONG; then
      echo "[OK] Redis (容器内)"
    else
      echo "[??] Redis — 容器未运行或 exec 失败"
    fi
    if docker_cmd exec kb-postgres pg_isready -U "${POSTGRES_USER:-kb}" -d "${POSTGRES_DB:-enterprise_kb}" >/dev/null 2>&1; then
      echo "[OK] PostgreSQL (容器内)"
    else
      echo "[??] PostgreSQL"
    fi
    for port_path in "6379 Redis" "5433 PostgreSQL(host)" "9200 Elasticsearch" "9000 MinIO API" "9001 MinIO Console"; do
      set -- $port_path
      port=$1
      name=$2
      if curl -sf --connect-timeout 3 "http://${HOST}:${port}/" >/dev/null 2>&1 \
        || curl -sf --connect-timeout 3 "http://${HOST}:${port}/minio/health/live" >/dev/null 2>&1 \
        || curl -sf --connect-timeout 3 "http://${HOST}:${port}/_cluster/health" >/dev/null 2>&1; then
        echo "[OK] ${name} http://${HOST}:${port}"
      elif nc -z "${HOST}" "${port}" 2>/dev/null; then
        echo "[OK] ${name} tcp://${HOST}:${port} (端口开放)"
      else
        echo "[FAIL] ${name} ${HOST}:${port}"
      fi
    done
    echo ""
    echo "Mac 应用 .env 应设置: MIDDLEWARE_HOST=${HOST}（仅 IP，无 http://）"
    ;;
  *)
    cat <<EOF
用法: $(basename "$0") <command>

  up       启动全部中间件
  down     停止（保留数据）
  restart  重启（可跟服务名 redis postgres elasticsearch minio）
  ps       查看状态
  verify   健康检查
  logs     跟踪日志，默认 elasticsearch
  ik       安装 Elasticsearch IK 插件

详细说明: docs/enterprise/NAS_MIDDLEWARE_RUNBOOK.md
EOF
    exit 1
    ;;
esac
