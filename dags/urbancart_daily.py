
"""
UrbanCart daily sales pipeline (Week 3).

Every day at 06:00 Tashkent time, load yesterday's POS files,
check data quality, publish the mart and write the daily report.

Tasks:
[wait_for_sales, create_tables]
    >> load_sales
    >> check_quality
    >> build_daily_summary
    >> write_report
"""

from __future__ import annotations

from datetime import timedelta

import pendulum

from airflow.sdk import DAG
from airflow.providers.standard.operators.python import PythonOperator
from airflow.providers.standard.sensors.python import PythonSensor


# =====================================================
# GENERAL SETTINGS
# =====================================================

TIMEZONE = "Asia/Tashkent"

default_args = {
    "owner": "data-team",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}


# =====================================================
# HELPER FUNCTIONS
# =====================================================

def _get_business_date(context):
    """
    Business date is one day before Airflow logical date.

    Example:
    Logical date: 2026-12-06 06:00
    Business date: 2026-12-05
    """

    logical_date = context["logical_date"]

    local_date = logical_date.in_timezone(TIMEZONE).date()

    return local_date - timedelta(days=1)


def _get_variable(key, default):
    """
    Read Airflow Variable during task execution.
    """

    from airflow.sdk import Variable

    return Variable.get(key, default=default)


def _get_postgres_connection():
    """
    Get PostgreSQL warehouse connection.
    """

    from airflow.providers.postgres.hooks.postgres import PostgresHook

    hook = PostgresHook(
        postgres_conn_id="urbancart_dw"
    )

    return hook.get_conn()


# =====================================================
# TASK 1: WAIT FOR SALES
# =====================================================

def wait_for_sales_callable(**context):
    """
    Wait until enough expected stores have uploaded files.
    """

    from urbancart.files import sales_ready

    business_date = _get_business_date(context)

    landing_dir = _get_variable(
        "urbancart_landing_dir",
        "/opt/airflow/data/landing"
    )

    min_share = float(
        _get_variable(
            "urbancart_min_store_share",
            "0.8"
        )
    )

    return sales_ready(
        landing_dir,
        business_date,
        min_share
    )


# =====================================================
# TASK 2: CREATE TABLES
# =====================================================

def create_tables_callable():
    """
    Create warehouse tables if they do not exist.
    """

    from urbancart.warehouse import create_tables

    conn = _get_postgres_connection()

    try:
        create_tables(conn)

    finally:
        conn.close()


# =====================================================
# TASK 3: LOAD SALES
# =====================================================

def load_sales_callable(**context):
    """
    Find expected store files, transform them,
    and load batches into PostgreSQL.

    Returns only a small dictionary through XCom.
    """

    from urbancart.files import (
        expected_stores,
        list_sales_files,
    )

    from urbancart.transform import (
        load_catalog,
        read_sales_file,
    )

    from urbancart.warehouse import load_sales

    business_date = _get_business_date(context)

    landing_dir = _get_variable(
        "urbancart_landing_dir",
        "/opt/airflow/data/landing"
    )

    # Expected stores
    expected = expected_stores(
        landing_dir,
        business_date
    )

    expected_set = set(expected)

    # Find all valid files
    all_files = list_sales_files(
        landing_dir,
        business_date
    )

    # Only expected stores should be loaded
    selected_files = {
        store_id: path
        for store_id, path in all_files.items()
        if store_id in expected_set
    }

    # Product catalog
    catalog = load_catalog(landing_dir)

    # Read POS files
    batches = {}

    for store_id, path in sorted(selected_files.items()):

        batches[store_id] = read_sales_file(
            path,
            business_date,
            catalog
        )

    # Calculate small summary for XCom
    rows_loaded = sum(
        len(batch.rows)
        for batch in batches.values()
    )

    rows_rejected = sum(
        len(batch.rejects)
        for batch in batches.values()
    )

    duplicates = sum(
        batch.duplicates
        for batch in batches.values()
    )

    # Load into PostgreSQL
    conn = _get_postgres_connection()

    try:
        load_sales(
            conn,
            business_date,
            batches
        )

    finally:
        conn.close()

    return {
        "business_date": business_date.isoformat(),
        "stores": len(batches),
        "rows_loaded": rows_loaded,
        "rows_rejected": rows_rejected,
        "duplicates": duplicates,
    }


# =====================================================
# TASK 4: CHECK QUALITY
# =====================================================

def check_quality_callable(**context):
    """
    Validate loaded data.
    Fail immediately if quality requirements are not met.
    """

    from airflow.exceptions import AirflowFailException

    from urbancart.warehouse import check_quality

    business_date = _get_business_date(context)

    max_reject_rate = float(
        _get_variable(
            "urbancart_max_reject_rate",
            "0.05"
        )
    )

    conn = _get_postgres_connection()

    try:
        problems = check_quality(
            conn,
            business_date,
            max_reject_rate
        )

    finally:
        conn.close()

    if problems:
        raise AirflowFailException(
            "Data quality failed: " + ", ".join(problems)
        )

    return {
        "business_date": business_date.isoformat(),
        "status": "passed",
        "problems": [],
    }


# =====================================================
# TASK 5: BUILD DAILY SUMMARY
# =====================================================

def build_daily_summary_callable(**context):
    """
    Build daily_store_sales mart.
    """

    from urbancart.warehouse import build_daily_summary

    business_date = _get_business_date(context)

    conn = _get_postgres_connection()

    try:
        build_daily_summary(
            conn,
            business_date
        )

    finally:
        conn.close()


# =====================================================
# TASK 6: WRITE REPORT
# =====================================================

def write_report_callable(**context):
    """
    Build the daily report and save it as a JSON file.
    """

    import json
    from pathlib import Path

    from urbancart.files import (
        expected_stores,
        list_sales_files,
    )

    from urbancart.report import build_report

    business_date = _get_business_date(context)

    landing_dir = _get_variable(
        "urbancart_landing_dir",
        "/opt/airflow/data/landing"
    )

    reports_dir = Path(
        _get_variable(
            "urbancart_reports_dir",
            "/opt/airflow/reports"
        )
    )

    # Expected stores
    expected = expected_stores(
        landing_dir,
        business_date
    )

    # All counted files, including unexpected stores
    files = list_sales_files(
        landing_dir,
        business_date
    )

    # Build report from warehouse
    conn = _get_postgres_connection()

    try:
        report = build_report(
            conn,
            business_date,
            expected,
            files
        )

    finally:
        conn.close()

    # Create report directory
    reports_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # Report file path
    report_path = (
        reports_dir / f"{business_date.isoformat()}.json"
    )

    # Write JSON
    with report_path.open(
        mode="w",
        encoding="utf-8"
    ) as file:

        json.dump(
            report,
            file,
            indent=2,
            ensure_ascii=False
        )

    return {
        "business_date": business_date.isoformat(),
        "report_path": str(report_path),
    }


# =====================================================
# DAG DEFINITION
# =====================================================

with DAG(
    dag_id="urbancart_daily",

    schedule="0 6 * * *",

    start_date=pendulum.datetime(
        2026, 12, 2, 0, 0,
        tz=TIMEZONE
    ),

    end_date=pendulum.datetime(
        2026, 12, 15, 6, 0,
        tz=TIMEZONE
    ),

    catchup=True,

    max_active_runs=1,

    default_args=default_args,

    tags=["urbancart"],

    description="UrbanCart daily POS sales pipeline",

) as dag:

    # 1. Wait for sales files
    wait_for_sales = PythonSensor(
        task_id="wait_for_sales",
        python_callable=wait_for_sales_callable,
        mode="reschedule",
        poke_interval=600,
        timeout=10800,
    )

    # 2. Create PostgreSQL tables
    create_tables_task = PythonOperator(
        task_id="create_tables",
        python_callable=create_tables_callable,
    )

    # 3. Load sales
    load_sales_task = PythonOperator(
        task_id="load_sales",
        python_callable=load_sales_callable,
    )

    # 4. Check data quality
    check_quality_task = PythonOperator(
        task_id="check_quality",
        python_callable=check_quality_callable,
        retries=0,
    )

    # 5. Build daily mart
    build_daily_summary_task = PythonOperator(
        task_id="build_daily_summary",
        python_callable=build_daily_summary_callable,
    )

    # 6. Write JSON report
    write_report_task = PythonOperator(
        task_id="write_report",
        python_callable=write_report_callable,
    )

    # =================================================
    # DEPENDENCIES
    # =================================================

    wait_for_sales >> load_sales_task

    create_tables_task >> load_sales_task

    load_sales_task >> check_quality_task

    check_quality_task >> build_daily_summary_task

    build_daily_summary_task >> write_report_task
