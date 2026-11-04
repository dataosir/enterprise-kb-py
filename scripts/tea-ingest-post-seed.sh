#!/usr/bin/env bash
# seed-plan 完成后挂钩：只入库当日 SEED（文件名含 YYYYMMDD）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

TRADE_DATE="${1:-$(date +%Y%m%d)}"
PATTERN="SEED_${TRADE_DATE}*.md"
exec python -m app.jobs.tea_ingest --glob "$PATTERN"
