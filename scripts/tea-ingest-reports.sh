#!/usr/bin/env bash
# 将 TEA 日更报告入库到知识库（NAS cron / launchd 后挂钩）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

GLOB_PATTERN="${1:-SEED_*.md}"
DOCS="${TEA_INGEST_DOCS:-false}"

ARGS=(--glob "$GLOB_PATTERN")
if [[ "$DOCS" == "true" || "$DOCS" == "1" ]]; then
  ARGS+=(--docs)
fi

exec python -m app.jobs.tea_ingest "${ARGS[@]}"
