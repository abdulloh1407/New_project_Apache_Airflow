# """T1-T2: find the POS files of a business day and decide whether enough stores have arrived."""
# from __future__ import annotations

# import datetime as dt
# from pathlib import Path


# def list_sales_files(landing_dir, business_date: dt.date) -> dict[str, Path]:
#     """T1. {store_id: path} of the files that count for this business day (DATASET.md §2)."""
#     raise NotImplementedError


# def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
#     """T2. Sorted ids of the stores that are open on this business day (landing/stores.csv)."""
#     raise NotImplementedError


# def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
#     """T2. True when files from at least `min_share` of the expected stores have arrived."""
#     raise NotImplementedError


"""T1-T2: find the POS files of a business day and decide whether enough stores have arrived."""

from __future__ import annotations

import datetime as dt
import re
import csv
from pathlib import Path


SALES_FILE_PATTERN = re.compile(
    r"(?P<store_id>.+?)(?:_v(?P<version>\d+))?\.csv",
    re.IGNORECASE,
)


def list_sales_files(landing_dir, business_date: dt.date) -> dict[str, Path]:
    """
    T1.

    Returns:
        {
            "S01": Path(".../S01_v3.csv"),
            "S02": Path(".../S02.csv")
        }

    Rules:
    - Only CSV files.
    - Ignore .part files.
    - Ignore empty files.
    - Select highest version for each store.
    - Match filenames case-insensitively.
    - Return uppercase store IDs.
    """

    # 1. Locate the business day folder
    day_dir = (
        Path(landing_dir)
        / "sales"
        / business_date.isoformat()
    )

    # 2. Missing folder means no files
    if not day_dir.is_dir():
        return {}

    selected: dict[str, tuple[int, Path]] = {}

    for path in sorted(
        day_dir.iterdir(),
        key=lambda p: (p.name.casefold(), p.name),
    ):

        if not path.is_file():
            continue

        match = SALES_FILE_PATTERN.fullmatch(path.name)

        if match is None:
            continue

        if path.stat().st_size == 0:
            continue

        store_id = match.group("store_id").upper()

        version_text = match.group("version")
        version = int(version_text) if version_text else 1

        current = selected.get(store_id)

        if current is None or version > current[0]:
            selected[store_id] = (version, path)

    return {
        store_id: selected[store_id][1]
        for store_id in sorted(selected)
    }


def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
    """T2. Sorted ids of the stores that are open on this business day."""

    stores_file = Path(landing_dir) / "stores.csv"

    expected = []

    with stores_file.open(
        mode="r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(file)

        for row in reader:

            store_id = (row["store_id"] or "").strip().upper()

            opened_on = dt.date.fromisoformat(
                row["opened_on"].strip()
            )

            closed_raw = (row.get("closed_on") or "").strip()

            closed_on = (
                dt.date.fromisoformat(closed_raw)
                if closed_raw
                else None
            )

            if (
                opened_on <= business_date
                and (
                    closed_on is None
                    or business_date < closed_on
                )
            ):
                expected.append(store_id)

    return sorted(set(expected))


def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
    """T2. True when files from at least min_share of the expected stores have arrived."""

    # Kutilayotgan do'konlarni olamiz
    expected = expected_stores(landing_dir, business_date)

    # Agar expected store bo'lmasa, tayyor
    if not expected:
        return True

    # T1 funksiyasidan foydalanib kelgan fayllarni olamiz
    available_files = list_sales_files(landing_dir, business_date)

    # Faqat expected do'konlardan kelgan fayllarni sanaymiz
    arrived = set(expected).intersection(available_files.keys())

    # Kelgan fayllar ulushini hisoblaymiz
    share = len(arrived) / len(expected)

    return share >= min_share
