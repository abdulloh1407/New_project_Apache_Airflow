
"""Additional integration tests for T5: replacement, isolation and rollback."""

import os
import datetime as dt
from decimal import Decimal

import psycopg2
import pytest

from urbancart import warehouse
from urbancart.transform import Batch


DSN = os.environ.get("URBANCART_TEST_DSN")

STORE = "T5_TEST_STORE"
DAY = dt.date(2099, 1, 1)
OTHER_DAY = dt.date(2099, 1, 2)


def make_row(receipt_id, sku="SKU-TEST"):
    return {
        "receipt_id": receipt_id,
        "line_no": 1,
        "sold_at": dt.datetime(
            2099, 1, 1, 10, 0, 0,
            tzinfo=dt.timezone(dt.timedelta(hours=5))
        ),
        "sku": sku,
        "qty": Decimal("1"),
        "unit_price": Decimal("100"),
        "discount": Decimal("0"),
        "amount": Decimal("100.00"),
        "payment": "CARD",
    }


def cleanup(conn):
    with conn.cursor() as cur:
        params = (DAY, OTHER_DAY, STORE)

        cur.execute(
            """DELETE FROM urbancart.sales_lines
               WHERE business_date IN (%s, %s) AND store_id = %s""",
            params
        )

        cur.execute(
            """DELETE FROM urbancart.rejects
               WHERE business_date IN (%s, %s) AND store_id = %s""",
            params
        )

        cur.execute(
            """DELETE FROM urbancart.load_audit
               WHERE business_date IN (%s, %s) AND store_id = %s""",
            params
        )

    conn.commit()
@pytest.mark.skipif(
    not DSN,
    reason="Set URBANCART_TEST_DSN first"
)
def test_t5_replacement_other_day_and_rollback():

    conn = psycopg2.connect(DSN)

    try:
        warehouse.create_tables(conn)

        # Clean previous runs of this test only.
        cleanup(conn)

        # ---------------------------------------
        # TEST 1: Initial load
        # ---------------------------------------

        initial_batch = Batch(
            file_name="initial.csv",
            rows=[
                make_row("INITIAL-001")
            ],
            rejects=[
                (3, "BAD_QTY")
            ],
            rows_read=2,
            duplicates=0,
        )

        warehouse.load_sales(
            conn,
            DAY,
            {STORE: initial_batch}
        )

        # ---------------------------------------
        # TEST 2: Load another business day
        # ---------------------------------------

        other_batch = Batch(
            file_name="other_day.csv",
            rows=[
                make_row("OTHER-001")
            ],
            rows_read=1,
        )

        warehouse.load_sales(
            conn,
            OTHER_DAY,
            {STORE: other_batch}
        )

        # ---------------------------------------
        # TEST 3: Replace old data with new data
        # ---------------------------------------

        replacement_batch = Batch(
            file_name="replacement.csv",
            rows=[
                make_row("NEW-001")
            ],
            rows_read=1,
        )

        warehouse.load_sales(
            conn,
            DAY,
            {STORE: replacement_batch}
        )

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT receipt_id
                FROM urbancart.sales_lines
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (DAY, STORE)
            )

            target_rows = cur.fetchall()

            assert target_rows == [("NEW-001",)]

            # Old reject must be deleted.
            cur.execute(
                """
                SELECT COUNT(*)
                FROM urbancart.rejects
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (DAY, STORE)
            )

            assert cur.fetchone()[0] == 0

            # Audit must represent the replacement batch.
            cur.execute(
                """
                SELECT file_name, rows_read,
                       rows_loaded, rows_rejected, duplicates
                FROM urbancart.load_audit
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (DAY, STORE)
            )

            assert cur.fetchone() == (
                "replacement.csv", 1, 1, 0, 0
            )

            print("TEST 1: Replacement PASSED")

            # -----------------------------------
            # TEST 4: Other day must remain unchanged
            # -----------------------------------

            cur.execute(
                """
                SELECT receipt_id
                FROM urbancart.sales_lines
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (OTHER_DAY, STORE)
            )

            assert cur.fetchall() == [("OTHER-001",)]

            print("TEST 2: Other day isolation PASSED")

        # ---------------------------------------
        # TEST 5: Force a database error
        # ---------------------------------------

        bad_batch = Batch(
            file_name="broken.csv",
            rows=[
                make_row("TEMP-001"),
                make_row("TEMP-002", sku=None),
            ],
            rows_read=2,
        )

        with pytest.raises(psycopg2.Error):
            warehouse.load_sales(
                conn,
                DAY,
                {STORE: bad_batch}
            )

        # ---------------------------------------
        # TEST 6: Verify rollback
        # ---------------------------------------

        with conn.cursor() as cur:

            # Previous valid data must still exist.
            cur.execute(
                """
                SELECT receipt_id
                FROM urbancart.sales_lines
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (DAY, STORE)
            )

            assert cur.fetchall() == [("NEW-001",)]

            # Previous audit must also be restored.
            cur.execute(
                """
                SELECT file_name, rows_read, rows_loaded
                FROM urbancart.load_audit
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (DAY, STORE)
            )

            assert cur.fetchone() == (
                "replacement.csv", 1, 1
            )

            print("TEST 3: Rollback PASSED")

    finally:
        # Clean only our test records.
        if not conn.closed:
            conn.rollback()
            cleanup(conn)
            conn.close()
