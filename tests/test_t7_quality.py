
import os
import datetime as dt

import psycopg2
import pytest

from urbancart import warehouse


DSN = os.environ.get("URBANCART_TEST_DSN")

DAY = dt.date(2099, 3, 1)
EMPTY_DAY = dt.date(2099, 3, 2)

STORES = [
    "T7_TEST_A",
    "T7_TEST_B",
    "T7_TEST_C",
    "T7_TEST_D",
]


def cleanup(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM urbancart.load_audit
            WHERE business_date IN (%s, %s)
              AND store_id = ANY(%s)
            """,
            (DAY, EMPTY_DAY, STORES)
        )
    conn.commit()


@pytest.mark.skipif(
    not DSN,
    reason="Set URBANCART_TEST_DSN first"
)
def test_check_quality():

    conn = psycopg2.connect(DSN)

    try:
        warehouse.create_tables(conn)
        cleanup(conn)

        # 1. NO_DATA test
        result = warehouse.check_quality(
            conn,
            EMPTY_DAY,
            0.05
        )

        assert result == ["NO_DATA"]

        print("NO_DATA: PASSED")

        # 2. Insert test audit records
        audit_data = [
            # Store A: 6% -> FAIL
            (DAY, "T7_TEST_A", "A.csv", 100, 94, 6, 0),

            # Store B: exactly 5% -> PASS
            (DAY, "T7_TEST_B", "B.csv", 100, 95, 5, 0),

            # Store C: zero rows -> PASS
            (DAY, "T7_TEST_C", "C.csv", 0, 0, 0, 0),

            # Store D: 10% -> FAIL
            (DAY, "T7_TEST_D", "D.csv", 100, 90, 10, 0),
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

        conn.commit()

        # 3. Reject rate check
        result = warehouse.check_quality(
            conn,
            DAY,
            0.05
        )

        assert result == [
            "HIGH_REJECTS:T7_TEST_A",
            "HIGH_REJECTS:T7_TEST_D",
        ]

        print("HIGH_REJECTS: PASSED")
        print("Threshold boundary: PASSED")
        print("Zero rows: PASSED")
        print("Sorted problems: PASSED")

        # 4. Higher limit should allow every store
        result = warehouse.check_quality(
            conn,
            DAY,
            0.10
        )

        assert result == []

        print("Custom threshold: PASSED")

    finally:
        conn.rollback()
        cleanup(conn)
        conn.close()
