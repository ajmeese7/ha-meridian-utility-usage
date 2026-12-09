"""Normalize utility history into stable Home Assistant counter statistics."""

from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

METER_TIMEZONE = ZoneInfo("America/New_York")


class UsageDataError(ValueError):
    """Portal data is missing or ambiguous."""


def _quantity(value: object) -> Decimal | None:
    if value is None or str(value).strip().lower() in {"", "nan", "n/a", "--"}:
        return None
    try:
        quantity = Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation as error:
        raise UsageDataError("The portal returned an invalid consumption value") from error
    if not quantity.is_finite() or quantity < 0:
        raise UsageDataError("The portal returned an unsupported consumption value")
    return quantity


def _date(value: str) -> date:
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    raise UsageDataError("The portal returned an invalid meter date")


def electric_usage(rows: Iterable[Mapping[str, object]]) -> dict[date, Decimal]:
    """Use daily kWh, discarding no-data days and collapsing duplicate dates."""
    daily: dict[date, tuple[tuple[int, int], Decimal]] = {}
    ambiguous: set[date] = set()
    for row in rows:
        quantity = _quantity(row["TOTALENERGY"])
        if quantity is None:
            continue
        if (grid := _quantity(row.get("USEDFROMGRID"))) is not None and grid != quantity:
            raise UsageDataError("The meter distinguishes net energy from grid import")
        day = _date(str(row["DAILYTIMESTAMPFORMAT"]))
        quality = str(row.get("EstimateAverage") or "").strip().lower()
        rank = (
            int(bool(row.get("ENDREADING") or row.get("EndReading"))),
            0 if "estimated" in quality else 1 if "average" in quality else 2,
        )
        previous = daily.get(day)
        if previous is None or rank > previous[0]:
            ambiguous.discard(day)
            daily[day] = (rank, quantity)
        elif rank == previous[0] and quantity != previous[1]:
            ambiguous.add(day)
    if ambiguous:
        raise UsageDataError("The portal returned conflicting kWh readings for a date")
    if not daily:
        raise UsageDataError("The electric portal did not return any daily kWh")
    return {day: quantity for day, (_, quantity) in daily.items()}


def gas_usage(rows: Iterable[tuple[str, object]]) -> dict[date, Decimal]:
    """Read CCF usage totals against the billing history's meter read dates."""
    daily = {}
    for meter_date, value in rows:
        quantity = _quantity(value)
        if quantity is None:
            continue
        day = _date(meter_date)
        if day in daily and daily[day] != quantity:
            raise UsageDataError("The portal returned conflicting gas bills for a meter date")
        daily[day] = quantity
    if not daily:
        raise UsageDataError("The gas portal did not return any billed CCF")
    return daily


def statistics(history: Mapping[date, Decimal], *, through: date) -> list[dict]:
    """Place each daily or billing-period increment at 23:00 on its portal date."""
    bounded = sorted((day, amount) for day, amount in history.items() if day <= through)
    if not bounded:
        return []
    if bounded[0][1] != 0:
        bounded.insert(0, (bounded[0][0] - timedelta(days=1), Decimal(0)))
    total = Decimal(0)
    points = []
    for day, value in bounded:
        total += value
        points.append({
            "start": datetime.combine(day, time(23), tzinfo=METER_TIMEZONE),
            "state": float(total),
            "sum": float(total),
        })
    return points
