
import os
import datetime as dt
from pathlib import Path

import psycopg2
import pytest

from urbancart import warehouse
from urbancart.report import build_report


DSN = os.environ.get("URBANCART_TEST_DSN")

DAY = dt.date(2099, 4, 1)

STORE_A = "T7_REPORT_A"
STORE_B = "T7_REPORT_B"
STORE_C = "T7_REPORT_C"
STORE_X = "T7_REPORT_X"

TEST_STORES = [
    STORE_A,
    STORE_B,
    STORE_C,
    STORE_X,
]


def cleanup(conn):
    with conn.cursor() as cur:

        cur.execute(
            """
            DELETE FROM urbancart.daily_store_sales
            WHERE business_date = %s
              AND store_id = ANY(%s)
            """,
            (DAY, TEST_STORES)
        )

        cur.execute(
            """
            DELETE FROM urbancart.rejects
            WHERE business_date = %s
              AND store_id = ANY(%s)
            """,
            (DAY, TEST_STORES)
        )

        cur.execute(
            """
            DELETE FROM urbancart.load_audit
            WHERE business_date = %s
              AND store_id = ANY(%s)
            """,
            (DAY, TEST_STORES)
        )

    conn.commit()


@pytest.mark.skipif(
    not DSN,
    reason="Set URBANCART_TEST_DSN first"
)
def test_build_report():

    conn = psycopg2.connect(DSN)

    try:
        warehouse.create_tables(conn)
        cleanup(conn)

        # --------------------------------
        # 1. Insert load audit data
        # --------------------------------

        audit_data = [
            (
                DAY, STORE_A, "A.csv",
                10, 7, 2, 1
            ),
            (
                DAY, STORE_B, "B.csv",
                0, 0, 0, 0
            ),
        ]

        with conn.cursor() as cur:

            cur.executemany(
                """
                INSERT INTO urbancart.load_audit (
                    business_date,
                    store_id,
                    file_name,
                    rows_read,
                    rows_loaded,
                    rows_rejected,
                    duplicates
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                audit_data
            )

            # --------------------------------
            # 2. Insert reject records
            # --------------------------------

            rejects = [
                (DAY, STORE_A, "A.csv", 3, "BAD_QTY"),
                (DAY, STORE_A, "A.csv", 4, "BAD_PRICE"),
            ]

            cur.executemany(
                """
                INSERT INTO urbancart.rejects (
                    business_date,
                    store_id,
                    file_name,
                    line_number,
                    reason
                )
                VALUES (%s, %s, %s, %s, %s)
                """,
                rejects
            )

            # --------------------------------
            # 3. Insert mart records
            # --------------------------------

            mart_data = [
                (DAY, STORE_A, 1, 2, 150, 50, 100),
                (DAY, STORE_B, 0, 0, 0, 0, 0),
            ]

            cur.executemany(
                """
                INSERT INTO urbancart.daily_store_sales (
                    business_date,
                    store_id,
                    receipts,
                    items,
                    gross_amount,
                    refunds_amount,
                    net_amount
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                mart_data
            )

        conn.commit()

        # --------------------------------
        # 4. Prepare expected stores/files
        # --------------------------------

        expected = [
            STORE_C,
            STORE_B,
            STORE_A,
        ]

        files = {
            STORE_A: Path("A.csv"),
            STORE_B: Path("B.csv"),
            STORE_X: Path("X.csv"),
        }

        # --------------------------------
        # 5. Build report
        # --------------------------------

        report = build_report(
            conn,
            DAY,
            expected,
            files
        )

        # --------------------------------
        # 6. Check report values
        # --------------------------------

        assert report["business_date"] == "2099-04-01"

        assert report["expected_stores"] == [
            STORE_A,
            STORE_B,
            STORE_C,
        ]

        assert report["loaded_stores"] == [
            STORE_A,
            STORE_B,
        ]

        assert report["missing_stores"] == [
            STORE_C,
        ]

        assert report["ignored_files"] == [
            "X.csv",
        ]

        assert report["rows_loaded"] == 7
        assert report["rows_rejected"] == 2
        assert report["duplicates"] == 1

        assert report["rejects_by_reason"] == {
            "BAD_PRICE": 1,
            "BAD_QTY": 1,
        }

        assert report["net_amount"] == "100.00"

        print("Business date: PASSED")
        print("Expected stores: PASSED")
        print("Loaded stores: PASSED")
        print("Missing stores: PASSED")
        print("Ignored files: PASSED")
        print("Audit totals: PASSED")
        print("Reject reasons: PASSED")
        print("Net amount: PASSED")

        print("\nGenerated report:")
        print(report)

    finally:
        conn.rollback()
        cleanup(conn)
        conn.close()
