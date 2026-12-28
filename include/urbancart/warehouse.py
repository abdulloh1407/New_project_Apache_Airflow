"""T5-T7: load a business date into the warehouse, build the mart, run the quality checks.
`conn` is a DB-API connection, e.g. PostgresHook(postgres_conn_id="urbancart_dw").get_conn()."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS urbancart;
CREATE TABLE IF NOT EXISTS urbancart.sales_lines (
    business_date date          NOT NULL,
    store_id      text          NOT NULL,
    receipt_id    text          NOT NULL,
    line_no       integer       NOT NULL,
    sold_at       timestamptz   NOT NULL,
    sku           text          NOT NULL,
    qty           numeric(10,3) NOT NULL,
    unit_price    numeric(12,2) NOT NULL,
    discount      numeric(4,3)  NOT NULL,
    amount        numeric(14,2) NOT NULL,
    payment       text,
    PRIMARY KEY (store_id, receipt_id, line_no)
);
CREATE INDEX IF NOT EXISTS sales_lines_date ON urbancart.sales_lines (business_date);
CREATE TABLE IF NOT EXISTS urbancart.rejects (
    business_date date    NOT NULL,
    store_id      text    NOT NULL,
    file_name     text    NOT NULL,
    line_number   integer NOT NULL,
    reason        text    NOT NULL
);
CREATE TABLE IF NOT EXISTS urbancart.load_audit (
    business_date date    NOT NULL,
    store_id      text    NOT NULL,
    file_name     text    NOT NULL,
    rows_read     integer NOT NULL,
    rows_loaded   integer NOT NULL,
    rows_rejected integer NOT NULL,
    duplicates    integer NOT NULL,
    loaded_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (business_date, store_id)
);
CREATE TABLE IF NOT EXISTS urbancart.daily_store_sales (
    business_date  date          NOT NULL,
    store_id       text          NOT NULL,
    receipts       integer       NOT NULL,
    items          numeric(12,3) NOT NULL,
    gross_amount   numeric(16,2) NOT NULL,
    refunds_amount numeric(16,2) NOT NULL,
    net_amount     numeric(16,2) NOT NULL,
    PRIMARY KEY (business_date, store_id)
);
"""


def create_tables(conn) -> None:
    """Given."""
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


def load_sales(conn, business_date: dt.date, batches: dict) -> None:
    """T5. Write sales_lines, rejects and load_audit for this business day. Safe to re-run;
    one transaction."""
    try:
            with conn.cursor() as cur:

                # -----------------------------------------
                # 1. DELETE OLD DATA FOR THIS BUSINESS DAY
                # -----------------------------------------

                cur.execute(
                    """
                    DELETE FROM urbancart.sales_lines
                    WHERE business_date = %s
                    """,
                    (business_date,)
                )

                cur.execute(
                    """
                    DELETE FROM urbancart.rejects
                    WHERE business_date = %s
                    """,
                    (business_date,)
                )

                cur.execute(
                    """
                    DELETE FROM urbancart.load_audit
                    WHERE business_date = %s
                    """,
                    (business_date,)
                )

                # -----------------------------------------
                # 2. PREPARE INSERT QUERIES
                # -----------------------------------------

                sales_sql = """
                    INSERT INTO urbancart.sales_lines (
                        business_date,
                        store_id,
                        receipt_id,
                        line_no,
                        sold_at,
                        sku,
                        qty,
                        unit_price,
                        discount,
                        amount,
                        payment
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """

                rejects_sql = """
                    INSERT INTO urbancart.rejects (
                        business_date,
                        store_id,
                        file_name,
                        line_number,
                        reason
                    )
                    VALUES (%s, %s, %s, %s, %s)
                """

                audit_sql = """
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
                """

                # -----------------------------------------
                # 3. PROCESS EACH STORE BATCH
                # -----------------------------------------

                for raw_store_id, batch in sorted(batches.items()):

                    store_id = str(raw_store_id).strip().upper()

                    # -------------------------------------
                    # 3.1 INSERT VALID SALES LINES
                    # -------------------------------------

                    sales_values = []

                    for row in batch.rows:

                        sales_values.append((
                            business_date,
                            store_id,
                            row["receipt_id"],
                            row["line_no"],
                            row["sold_at"],
                            row["sku"],
                            row["qty"],
                            row["unit_price"],
                            row["discount"],
                            row["amount"],
                            row["payment"],
                        ))

                    if sales_values:
                        cur.executemany(
                            sales_sql,
                            sales_values
                        )

                    # -------------------------------------
                    # 3.2 INSERT REJECTED ROWS
                    # -------------------------------------

                    reject_values = []

                    for line_number, reason in batch.rejects:

                        reject_values.append((
                            business_date,
                            store_id,
                            batch.file_name,
                            line_number,
                            reason,
                        ))

                    if reject_values:
                        cur.executemany(
                            rejects_sql,
                            reject_values
                        )

                    # -------------------------------------
                    # 3.3 INSERT LOAD AUDIT
                    # -------------------------------------

                    rows_read = batch.rows_read
                    rows_loaded = len(batch.rows)
                    rows_rejected = len(batch.rejects)
                    duplicates = batch.duplicates

                    cur.execute(
                        audit_sql,
                        (
                            business_date,
                            store_id,
                            batch.file_name,
                            rows_read,
                            rows_loaded,
                            rows_rejected,
                            duplicates,
                        )
                    )

            # ---------------------------------------------
            # 4. COMMIT TRANSACTION
            # ---------------------------------------------

            conn.commit()

    except Exception:
                    # Any error: restore the previous database state.
                    conn.rollback()
                    raise


def build_daily_summary(conn, business_date: dt.date) -> None:
    """T6. (Re)build daily_store_sales for this business day."""

    try:
        with conn.cursor() as cur:

            # 1. Shu kunning eski mart ma'lumotlarini o'chiramiz
            cur.execute(
                """
                DELETE FROM urbancart.daily_store_sales
                WHERE business_date = %s
                """,
                (business_date,)
            )

            # 2. Yangi kunlik statistikani hisoblaymiz
            cur.execute(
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
                SELECT
                    a.business_date,
                    a.store_id,

                    -- Faqat sotuv mavjud cheklarni hisoblash
                    COUNT(DISTINCT CASE
                        WHEN s.qty > 0 THEN s.receipt_id
                    END)::integer,

                    -- Sotilgan mahsulotlar miqdori
                    COALESCE(
                        SUM(
                            CASE
                                WHEN s.qty > 0 THEN s.qty
                                ELSE 0
                            END
                        ), 0
                    ),

                    -- Umumiy sotuv summasi
                    COALESCE(
                        SUM(
                            CASE
                                WHEN s.qty > 0 THEN s.amount
                                ELSE 0
                            END
                        ), 0
                    ),

                    -- Refund summasi musbat ko'rinishda
                    COALESCE(
                        -SUM(
                            CASE
                                WHEN s.qty < 0 THEN s.amount
                                ELSE 0
                            END
                        ), 0
                    ),

                    -- Sof savdo summasi
                    COALESCE(SUM(s.amount), 0)

                FROM urbancart.load_audit AS a

                LEFT JOIN urbancart.sales_lines AS s
                    ON s.business_date = a.business_date
                    AND s.store_id = a.store_id

                WHERE a.business_date = %s

                GROUP BY
                    a.business_date,
                    a.store_id
                """,
                (business_date,)
            )

        # 3. O'zgarishlarni saqlash
        conn.commit()

    except Exception:
        # Xatolik yuz bersa, eski mart holatini tiklash
        conn.rollback()
        raise



def check_quality(
    conn,
    business_date: dt.date,
    max_reject_rate: float
) -> list[str]:
   

    try:
        with conn.cursor() as cur:

            # 1. Get loading statistics for this business day.
            cur.execute(
                """
                SELECT
                    store_id,
                    rows_read,
                    rows_rejected
                FROM urbancart.load_audit
                WHERE business_date = %s
                ORDER BY store_id
                """,
                (business_date,)
            )

            audit_rows = cur.fetchall()

        # 2. No store was loaded.
        if not audit_rows:
            conn.commit()
            return ["NO_DATA"]

        # 3. Convert the threshold to Decimal
        # to avoid floating-point comparison problems.
        max_rate = Decimal(str(max_reject_rate))

        problems = []

        # 4. Check every store.
        for store_id, rows_read, rows_rejected in audit_rows:

            # Stores with zero rows are considered fine.
            if rows_read == 0:
                continue

            # Calculate reject rate.
            reject_rate = (
                Decimal(rows_rejected) / Decimal(rows_read)
            )

            # Only rates strictly greater than the limit fail.
            if reject_rate > max_rate:
                problems.append(
                    f"HIGH_REJECTS:{store_id}"
                )

        # 5. Finish the database transaction.
        conn.commit()

        # The results are already sorted by store_id.
        return problems

    except Exception:
        # Database errors must not leave an open transaction.
        conn.rollback()
        raise

