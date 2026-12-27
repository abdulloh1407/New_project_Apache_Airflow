
"""T4: read one POS file into valid rows and rejects."""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import parsing


@dataclass
class Batch:
    """The result of reading one POS file (given: don't change it)."""

    file_name: str
    rows: list[dict] = field(default_factory=list)
    rejects: list[tuple[int, str]] = field(default_factory=list)
    rows_read: int = 0
    duplicates: int = 0


def load_catalog(landing_dir) -> dict[str, str]:
    """sku -> unit ('pcs' or 'kg'). Given."""

    with open(
        Path(landing_dir) / "catalog" / "products.csv",
        newline="",
        encoding="utf-8"
    ) as f:
        return {
            r["sku"].strip().upper(): r["unit"].strip()
            for r in csv.DictReader(f)
        }


def read_sales_file(
    path,
    business_date: dt.date,
    catalog: dict[str, str]
) -> Batch:
    """
    T4. Read one POS file.

    Returns a Batch containing:
    - Valid and de-duplicated sales rows.
    - Rejected rows with line numbers and reasons.
    - Total data rows read.
    - Number of duplicates.
    """

    path = Path(path)

    batch = Batch(file_name=path.name)

    # Normalize catalog SKUs and units.
    normalized_catalog = {
        "".join(str(sku).split()).upper(): str(unit).strip().lower()
        for sku, unit in catalog.items()
    }

    # Store valid receipt/line combinations to detect duplicates.
    seen_lines = set()

    # Open the POS CSV file.
    with path.open(
        mode="r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        # Read the header to detect the delimiter.
        header_line = file.readline()

        # Empty file: return an empty Batch.
        if not header_line:
            return batch

        # European POS files use semicolon.
        # Other POS files use comma.
        delimiter = ";" if ";" in header_line else ","

        # Return to the beginning of the file.
        file.seek(0)

        reader = csv.DictReader(
            file,
            delimiter=delimiter
        )

        if not reader.fieldnames:
            return batch

        # Normalize column names.
        reader.fieldnames = [
            name.strip() if name else name
            for name in reader.fieldnames
        ]

        # Process every data row.
        for row in reader:

            batch.rows_read += 1

            # Physical CSV line number.
            # Header = line 1, first data row = line 2.
            line_number = reader.line_num

            # ------------------------------------------
            # 1. BAD_TIMESTAMP
            # ------------------------------------------

            try:
                sold_at = parsing.parse_sold_at(
                    row.get("sold_at") or ""
                )

            except ValueError:
                batch.rejects.append(
                    (line_number, "BAD_TIMESTAMP")
                )
                continue

            # ------------------------------------------
            # 2. WRONG_DATE
            # ------------------------------------------

            row_business_date = parsing.business_date_of(
                sold_at
            )

            if row_business_date != business_date:
                batch.rejects.append(
                    (line_number, "WRONG_DATE")
                )
                continue

            # ------------------------------------------
            # 3. UNKNOWN_SKU
            # ------------------------------------------

            raw_sku = row.get("sku") or ""

            # Remove spaces and convert SKU to uppercase.
            sku = "".join(raw_sku.split()).upper()

            if sku not in normalized_catalog:
                batch.rejects.append(
                    (line_number, "UNKNOWN_SKU")
                )
                continue

            unit = normalized_catalog[sku]

            # ------------------------------------------
            # 4. BAD_QTY
            # ------------------------------------------

            try:
                qty = parsing.parse_qty(
                    row.get("qty") or "",
                    unit
                )

            except ValueError:
                batch.rejects.append(
                    (line_number, "BAD_QTY")
                )
                continue

            # ------------------------------------------
            # 5. BAD_PRICE
            # ------------------------------------------

            try:
                unit_price = parsing.parse_price(
                    row.get("unit_price") or ""
                )

            except ValueError:
                batch.rejects.append(
                    (line_number, "BAD_PRICE")
                )
                continue

            # ------------------------------------------
            # 6. BAD_DISCOUNT
            # ------------------------------------------

            try:
                discount = parsing.parse_discount(
                    row.get("discount") or ""
                )

            except ValueError:
                batch.rejects.append(
                    (line_number, "BAD_DISCOUNT")
                )
                continue

            # ------------------------------------------
            # All validations passed.
            # ------------------------------------------

            receipt_id = row.get("receipt_id") or ""

            line_no = int(
                (row.get("line_no") or "").strip()
            )

            # ------------------------------------------
            # DUPLICATE CHECK
            # ------------------------------------------

            duplicate_key = (receipt_id, line_no)

            if duplicate_key in seen_lines:
                batch.duplicates += 1
                continue

            # Save this key to prevent future duplicates.
            seen_lines.add(duplicate_key)

            # ------------------------------------------
            # AMOUNT CALCULATION
            # ------------------------------------------

            amount = (
                qty
                * unit_price
                * (Decimal("1") - discount)
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

            # ------------------------------------------
            # SAVE VALID ROW
            # ------------------------------------------

            batch.rows.append({
                "receipt_id": receipt_id,
                "line_no": line_no,
                "sold_at": sold_at,
                "sku": sku,
                "qty": qty,
                "unit_price": unit_price,
                "discount": discount,
                "amount": amount,
                "payment": (
                    row.get("payment") or ""
                ).upper(),
            })

    return batch
