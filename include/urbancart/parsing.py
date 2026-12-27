
"""T3: parse the POS values. Every function raises ValueError for a value it can't accept."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
import re

TZ = ZoneInfo("Asia/Tashkent")


# Ruxsat etilgan son formati:
# 12500, 0.848, 0,848, -2
NUMBER_PATTERN = re.compile(r"-?[0-9]+(?:[.,][0-9]+)?")

# Tashkent local timestamp:
# 2026-12-05 14:40:47
LOCAL_TIME_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2} "
    r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
)

# European timestamp:
# 05.12.2026 14:40:47
EU_TIME_PATTERN = re.compile(
    r"[0-9]{2}\.[0-9]{2}\.[0-9]{4} "
    r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
)

# ISO timestamp:
# 2026-12-05T09:40:47Z
# 2026-12-05T14:40:47+05:00
OFFSET_TIME_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T"
    r"[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


def parse_sold_at(text: str) -> dt.datetime:
    """'2026-12-05 14:40:47', '05.12.2026 14:40:47' (Tashkent), '2026-12-05T09:40:47Z',
    '2026-12-05T14:40:47+05:00'  ->  timezone-aware datetime in Asia/Tashkent."""

    if not isinstance(text, str):
        raise ValueError("Invalid timestamp")

    try:
        # 1. Tashkent local time
        if LOCAL_TIME_PATTERN.fullmatch(text):
            result = dt.datetime.strptime(
                text, "%Y-%m-%d %H:%M:%S"
            )
            return result.replace(tzinfo=TZ)

        # 2. European date format
        if EU_TIME_PATTERN.fullmatch(text):
            result = dt.datetime.strptime(
                text, "%d.%m.%Y %H:%M:%S"
            )
            return result.replace(tzinfo=TZ)

        # 3. ISO format with UTC Z or explicit offset
        if OFFSET_TIME_PATTERN.fullmatch(text):

            # Python accepts +00:00 instead of Z
            normalized = (
                text[:-1] + "+00:00"
                if text.endswith("Z")
                else text
            )

            result = dt.datetime.fromisoformat(normalized)

            return result.astimezone(TZ)

    except (ValueError, OverflowError) as exc:
        raise ValueError("Invalid timestamp") from exc

    raise ValueError("Invalid timestamp")


def business_date_of(ts: dt.datetime) -> dt.date:
    """The business day of a timestamp: it runs from 04:00 to 03:59:59 next day, Tashkent time."""

    if not isinstance(ts, dt.datetime):
        raise ValueError("Invalid datetime")

    # Naive datetime is treated as Tashkent local time
    if ts.tzinfo is None or ts.utcoffset() is None:
        local_ts = ts.replace(tzinfo=TZ)
    else:
        local_ts = ts.astimezone(TZ)

    # Business day starts at 04:00
    return (local_ts - dt.timedelta(hours=4)).date()


def parse_decimal(text: str) -> Decimal:
    """'12500' -> 12500, '0,848' -> 0.848, '-2' -> -2. Anything else -> ValueError."""

    if not isinstance(text, str):
        raise ValueError("Invalid number")

    # Check the number format
    if not NUMBER_PATTERN.fullmatch(text):
        raise ValueError("Invalid number")

    try:
        # Replace decimal comma with decimal point
        return Decimal(text.replace(",", "."))

    except InvalidOperation as exc:
        raise ValueError("Invalid number") from exc


def parse_qty(text: str, unit: str) -> Decimal:
    """Not 0; a whole number when unit == 'pcs'. Negative = refund."""

    if unit not in {"pcs", "kg"}:
        raise ValueError("Invalid unit")

    qty = parse_decimal(text)

    # Zero quantity is not allowed
    if qty == 0:
        raise ValueError("Quantity cannot be zero")

    # Pieces must be whole numbers
    if unit == "pcs" and qty != qty.to_integral_value():
        raise ValueError("PCS quantity must be a whole number")

    # Negative values are allowed for refunds
    return qty


def parse_price(text: str) -> Decimal:
    """Greater than 0."""

    price = parse_decimal(text)

    if price <= 0:
        raise ValueError("Price must be greater than zero")

    return price


def parse_discount(text: str) -> Decimal:
    """'' -> 0, '0.15' / '0,15' / '15%' -> 0.15. Must be >= 0 and < 1."""

    if not isinstance(text, str):
        raise ValueError("Invalid discount")

    # Empty discount means zero
    if text == "":
        return Decimal("0")

    # Percentage format: 15% -> 0.15
    if text.endswith("%"):
        discount = parse_decimal(text[:-1]) / Decimal("100")
    else:
        discount = parse_decimal(text)

    # Discount must be between 0 and 1
    if discount < 0 or discount >= 1:
        raise ValueError("Discount must be >= 0 and < 1")

    return discount
