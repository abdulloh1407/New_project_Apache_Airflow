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
from pathlib import Path


# POS filename pattern:
# S01.csv
# S01_v2.csv
# s03.CSV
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

    # store_id -> (version, file_path)
    selected: dict[str, tuple[int, Path]] = {}

    # 3. Read directory entries in deterministic order
    for path in sorted(
        day_dir.iterdir(),
        key=lambda p: (p.name.casefold(), p.name),
    ):

        # 4. Ignore directories and other non-files
        if not path.is_file():
            continue

        # 5. Check filename format
        match = SALES_FILE_PATTERN.fullmatch(path.name)

        if match is None:
            continue

        # 6. Ignore empty files
        if path.stat().st_size == 0:
            continue

        # 7. Normalize store ID
        store_id = match.group("store_id").upper()

        # 8. Determine version
        # S01.csv = version 1
        # S01_v2.csv = version 2
        # S01_v3.csv = version 3
        version_text = match.group("version")
        version = int(version_text) if version_text else 1

        # 9. Select the highest version
        current = selected.get(store_id)

        if current is None or version > current[0]:
            selected[store_id] = (version, path)

    # 10. Return {store_id: Path}, sorted by store ID
    return {
        store_id: selected[store_id][1]
        for store_id in sorted(selected)
    }


def expected_stores(landing_dir, business_date: dt.date) -> list[str]:
    """T2. Sorted ids of the stores that are open on this business day."""
    raise NotImplementedError


def sales_ready(landing_dir, business_date: dt.date, min_share: float) -> bool:
    """T2. True when files from at least `min_share` of the expected stores have arrived."""
    raise NotImplementedError
