#!/usr/bin/env bash
# 入库 TEA 周报（周五 weekly 后 cron）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec python -m app.jobs.tea_ingest --glob 'WEEKLY_*.md'
