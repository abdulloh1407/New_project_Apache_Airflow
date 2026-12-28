
import os
import datetime as dt
from decimal import Decimal

import psycopg2
import pytest

from urbancart import warehouse


DSN = os.environ.get("URBANCART_TEST_DSN")

DAY = dt.date(2099, 2, 3)
OTHER_DAY = dt.date(2099, 2, 4)

STORE_A = "T6_TEST_A"
STORE_B = "T6_TEST_B"


def cleanup(conn):
    """Delete only records created by this test."""

    params = (DAY, OTHER_DAY, STORE_A, STORE_B)

    with conn.cursor() as cur:

        cur.execute(
            """
            DELETE FROM urbancart.daily_store_sales
            WHERE business_date IN (%s, %s)
              AND store_id IN (%s, %s)
            """,
            params
        )

        cur.execute(
            """
            DELETE FROM urbancart.sales_lines
            WHERE business_date IN (%s, %s)
              AND store_id IN (%s, %s)
            """,
            params
        )

        cur.execute(
            """
            DELETE FROM urbancart.rejects
            WHERE business_date IN (%s, %s)
              AND store_id IN (%s, %s)
            """,
            params
        )

        cur.execute(
            """
            DELETE FROM urbancart.load_audit
            WHERE business_date IN (%s, %s)
              AND store_id IN (%s, %s)
            """,
            params
        )

    conn.commit()


@pytest.mark.skipif(
    not DSN,
    reason="Set URBANCART_TEST_DSN first"
)
def test_build_daily_summary():

    conn = psycopg2.connect(DSN)

    try:
        # 1. Ensure tables exist.
        warehouse.create_tables(conn)

        # 2. Clean previous test data.
        cleanup(conn)

        sold_at = dt.datetime(
            2099, 2, 3, 10, 0, 0,
            tzinfo=dt.timezone(dt.timedelta(hours=5))
        )

        with conn.cursor() as cur:

            # ----------------------------------
            # TEST DATA: STORE A
            # ----------------------------------

            # Three sales lines:
            # R001: 2 items, 10% discount -> 180
            # R001: 1 item, no discount -> 50
            # R002: refund, -1 item -> -100

            sales = [
                (
                    DAY, STORE_A, "R001", 1, sold_at,
                    "SKU-TEST", Decimal("2"),
                    Decimal("100"), Decimal("0.100"),
                    Decimal("180.00"), "CASH"
                ),
                (
                    DAY, STORE_A, "R001", 2, sold_at,
                    "SKU-TEST", Decimal("1"),
                    Decimal("50"), Decimal("0"),
                    Decimal("50.00"), "CARD"
                ),
                (
                    DAY, STORE_A, "R002", 1, sold_at,
                    "SKU-TEST", Decimal("-1"),
                    Decimal("100"), Decimal("0"),
                    Decimal("-100.00"), "CASH"
                ),
            ]

            cur.executemany(
                """
                INSERT INTO urbancart.sales_lines (
                    business_date, store_id, receipt_id,
                    line_no, sold_at, sku, qty,
                    unit_price, discount, amount, payment
                )
                VALUES (%s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s)
                """,
                sales
            )

            # ----------------------------------
            # STORE AUDIT
            # ----------------------------------

            # Store A has 3 valid lines.
            # Store B has zero sales.

            audit_data = [
                (DAY, STORE_A, "A.csv", 3, 3, 0, 0),
                (DAY, STORE_B, "B.csv", 0, 0, 0, 0),
            ]

            cur.executemany(
                """
                INSERT INTO urbancart.load_audit (
                    business_date, store_id, file_name,
                    rows_read, rows_loaded,
                    rows_rejected, duplicates
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                audit_data
            )

            # ----------------------------------
            # OLD MART DATA
            # ----------------------------------

            # Existing incorrect summary must be replaced.

            cur.execute(
                """
                INSERT INTO urbancart.daily_store_sales (
                    business_date, store_id, receipts,
                    items, gross_amount, refunds_amount,
                    net_amount
                )
                VALUES (%s, %s, 99, 999, 999, 0, 999)
                """,
                (DAY, STORE_A)
            )

            # Another day must remain unchanged.

            cur.execute(
                """
                INSERT INTO urbancart.daily_store_sales (
                    business_date, store_id, receipts,
                    items, gross_amount, refunds_amount,
                    net_amount
                )
                VALUES (%s, %s, 7, 10, 500, 50, 450)
                """,
                (OTHER_DAY, STORE_A)
            )

        conn.commit()

        # ----------------------------------
        # TEST 1: BUILD SUMMARY
        # ----------------------------------

        warehouse.build_daily_summary(conn, DAY)

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    store_id,
                    receipts,
                    items,
                    gross_amount,
                    refunds_amount,
                    net_amount
                FROM urbancart.daily_store_sales
                WHERE business_date = %s
                ORDER BY store_id
                """,
                (DAY,)
            )

            result = cur.fetchall()

        # ----------------------------------
        # TEST 2: STORE A CALCULATIONS
        # ----------------------------------

        assert result[0] == (
            STORE_A,
            1,
            Decimal("3.000"),
            Decimal("230.00"),
            Decimal("100.00"),
            Decimal("130.00"),
        )

        print("Store A aggregation: PASSED")

        # ----------------------------------
        # TEST 3: ZERO-SALES STORE
        # ----------------------------------

        assert result[1] == (
            STORE_B,
            0,
            Decimal("0.000"),
            Decimal("0.00"),
            Decimal("0.00"),
            Decimal("0.00"),
        )

        print("Zero-sales store: PASSED")

        # ----------------------------------
        # TEST 4: OTHER DAY ISOLATION
        # ----------------------------------

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT receipts, items, gross_amount,
                       refunds_amount, net_amount
                FROM urbancart.daily_store_sales
                WHERE business_date = %s
                  AND store_id = %s
                """,
                (OTHER_DAY, STORE_A)
            )

            other_day = cur.fetchone()

        assert other_day == (
            7,
            Decimal("10.000"),
            Decimal("500.00"),
            Decimal("50.00"),
            Decimal("450.00"),
        )

        print("Other day isolation: PASSED")

        # ----------------------------------
        # TEST 5: REPEATED EXECUTION
        # ----------------------------------

        warehouse.build_daily_summary(conn, DAY)
        warehouse.build_daily_summary(conn, DAY)

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*)
                FROM urbancart.daily_store_sales
                WHERE business_date = %s
                """,
                (DAY,)
            )

            count = cur.fetchone()[0]

        assert count == 2

        print("Repeated execution: PASSED")

    finally:
        conn.rollback()
        cleanup(conn)
        conn.close()
