
"""T7: the daily report that operations reads every morning."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from decimal import Decimal


def build_report(
    conn,
    business_date: dt.date,
    expected: list[str],
    files: dict
) -> dict:

    try:
        with conn.cursor() as cur:

            # --------------------------------------
            # 1. Get loaded stores and audit totals
            # --------------------------------------

            cur.execute(
                """
                SELECT
                    store_id,
                    COALESCE(SUM(rows_loaded), 0),
                    COALESCE(SUM(rows_rejected), 0),
                    COALESCE(SUM(duplicates), 0)
                FROM urbancart.load_audit
                WHERE business_date = %s
                GROUP BY store_id
                ORDER BY store_id
                """,
                (business_date,)
            )

            audit_rows = cur.fetchall()

            loaded_stores = sorted({
                str(row[0]).strip().upper()
                for row in audit_rows
            })

            rows_loaded = sum(int(row[1]) for row in audit_rows)
            rows_rejected = sum(int(row[2]) for row in audit_rows)
            duplicates = sum(int(row[3]) for row in audit_rows)

            # --------------------------------------
            # 2. Get rejects grouped by reason
            # --------------------------------------

            cur.execute(
                """
                SELECT
                    reason,
                    COUNT(*)
                FROM urbancart.rejects
                WHERE business_date = %s
                GROUP BY reason
                ORDER BY reason
                """,
                (business_date,)
            )

            reject_rows = cur.fetchall()

            rejects_by_reason = {
                str(reason): int(count)
                for reason, count in reject_rows
            }

            # --------------------------------------
            # 3. Get total net amount from the mart
            # --------------------------------------

            cur.execute(
                """
                SELECT COALESCE(
                    SUM(net_amount),
                    0::numeric
                )
                FROM urbancart.daily_store_sales
                WHERE business_date = %s
                """,
                (business_date,)
            )

            net_amount = cur.fetchone()[0]

            if net_amount is None:
                net_amount = Decimal("0.00")

        # --------------------------------------
        # 4. Normalize expected stores
        # --------------------------------------

        expected_stores = sorted({
            str(store_id).strip().upper()
            for store_id in expected
        })

        expected_set = set(expected_stores)
        loaded_set = set(loaded_stores)

        # --------------------------------------
        # 5. Find missing stores
        # --------------------------------------

        missing_stores = sorted(
            expected_set - loaded_set
        )

        # --------------------------------------
        # 6. Find ignored files
        # --------------------------------------

        # Files returned by T1 are counted files.
        # Those belonging to unexpected stores
        # must be listed in the report.

        ignored_files = sorted(
            Path(path).name
            for store_id, path in files.items()
            if str(store_id).strip().upper() not in expected_set
        )

        # --------------------------------------
        # 7. Build final report
        # --------------------------------------

        report = {
            "business_date": business_date.isoformat(),

            "expected_stores": expected_stores,

            "loaded_stores": loaded_stores,

            "missing_stores": missing_stores,

            "ignored_files": ignored_files,

            "rows_loaded": rows_loaded,

            "rows_rejected": rows_rejected,

            "duplicates": duplicates,

            "rejects_by_reason": rejects_by_reason,

            "net_amount": format(net_amount, ".2f"),
        }

        conn.commit()

        return report

    except Exception:
        conn.rollback()
        raise
