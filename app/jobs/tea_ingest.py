"""TEA 报告入库 CLI：python -m app.jobs.tea_ingest [--glob 'SEED_*.md'] [--docs]"""

from __future__ import annotations

import argparse
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest TEA Markdown reports into knowledge base")
    parser.add_argument("--glob", dest="glob_pattern", default="", help="Only match files under reports/")
    parser.add_argument("--docs", action="store_true", help="Also ingest TEA_HOME/docs/**/*.md")
    parser.add_argument("--tenant", default="", help="Override TEA_KB_TENANT")
    args = parser.parse_args()

    from app.services.document_import import ingest_tea_reports

    only = args.glob_pattern.strip() or None
    tenant = args.tenant.strip() or None
    try:
        summary = ingest_tea_reports(
            only_glob=only,
            include_docs=args.docs,
            tenant_id=tenant,
        )
    except ValueError as exc:
        logging.error("%s", exc)
        return 1

    logging.info(
        "Done: imported=%s failed=%s skipped=%s",
        summary.imported,
        summary.failed,
        summary.skipped,
    )
    for item in summary.items:
        logging.info("  %s %s %s", item.status, item.filename, item.message)
    return 0 if summary.failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
