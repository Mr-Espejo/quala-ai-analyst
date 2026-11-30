"""Independent, standard-library-only references for the source sales CSV.

The expected figures below are a second calculation path: this module reads
the packaged CSV directly and does not import the application's SQL engine.
The policy mirrors ``docs/calidad_datos_y_referencia.md``: exact repeated IDs
count once, conflicting IDs are quarantined, only 2026-01 through 2026-06 are
included, missing metrics are omitted without imputation, and negative values
remain signed.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Iterable


PROJECT = Path(__file__).resolve().parents[1]
SOURCE_CSV = PROJECT / "data" / "sources" / "02_Ventas_2026.csv"
T1_MONTHS = frozenset(("2026-01", "2026-02", "2026-03"))
T2_MONTHS = frozenset(("2026-04", "2026-05", "2026-06"))
VALID_MONTHS = T1_MONTHS | T2_MONTHS
PERIODS = {"T1": T1_MONTHS, "T2": T2_MONTHS}
METRICS = ("venta_neta_cop", "unidades")


def _deduplicate_source_rows() -> tuple[list[dict[str, str]], int, tuple[str, ...]]:
    """Keep one copy of exact IDs and quarantine IDs with conflicting content."""
    with SOURCE_CSV.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        fieldnames = tuple(reader.fieldnames or ())
        profiles: dict[str, tuple[tuple[str, ...], dict[str, str], bool]] = {}
        exact_duplicate_copies = 0

        for row in reader:
            record_id = (row.get("registro_id") or "").strip()
            signature = tuple(row.get(field, "") or "" for field in fieldnames)
            previous = profiles.get(record_id)
            if previous is None:
                profiles[record_id] = (signature, row, False)
            elif signature == previous[0] and not previous[2]:
                exact_duplicate_copies += 1
            else:
                profiles[record_id] = (previous[0], previous[1], True)

    conflicts = tuple(sorted(record_id for record_id, profile in profiles.items() if profile[2]))
    retained = [profile[1] for profile in profiles.values() if not profile[2]]
    return retained, exact_duplicate_copies, conflicts


def _integer_or_missing(value: str | None) -> int | None:
    if value is None or not value.strip() or value.strip().casefold() == "n/d":
        return None
    return int(value.strip())


def _aggregate(
    rows: Iterable[dict[str, str]],
    *,
    brand: str,
    metric: str,
    months: frozenset[str],
    channel: str | None = None,
) -> tuple[int | None, int, int]:
    """Return signed sum, valid metric rows, and observed rows for a slice."""
    values: list[int] = []
    observed_rows = 0
    for row in rows:
        if (row.get("marca") or "").strip().casefold() != brand.casefold():
            continue
        if row.get("mes") not in months:
            continue
        if channel is not None and (row.get("canal") or "").strip().casefold() != channel.casefold():
            continue

        observed_rows += 1
        value = _integer_or_missing(row.get(metric))
        if value is not None:
            values.append(value)

    return (sum(values) if values else None, len(values), observed_rows)


def test_independent_csv_references_match_hard_coded_brand_totals() -> None:
    rows, exact_duplicates, conflicts = _deduplicate_source_rows()

    # References are exact integer sums over the original CSV after the audited
    # row rules; totals and counts are independently calculated in this module.
    expected = {
        ("Brio", "venta_neta_cop", "T1"): (1_433_250_000, 393, 393),
        ("Brio", "venta_neta_cop", "T2"): (1_282_713_700, 393, 394),
        ("Brio", "unidades", "T1"): (142_833, 393, 393),
        ("Brio", "unidades", "T2"): (127_943, 394, 394),
        ("Luma", "venta_neta_cop", "T1"): (1_413_926_400, 402, 402),
        ("Luma", "venta_neta_cop", "T2"): (1_500_572_500, 403, 403),
        ("Luma", "unidades", "T1"): (151_475, 402, 402),
        ("Luma", "unidades", "T2"): (160_576, 402, 403),
    }

    assert exact_duplicates == 1
    assert conflicts == ()
    assert len(rows) == 3_999
    for (brand, metric, period), reference in expected.items():
        assert _aggregate(rows, brand=brand, metric=metric, months=PERIODS[period]) == reference


def test_independent_csv_references_match_moderno_unit_totals() -> None:
    rows, _, _ = _deduplicate_source_rows()
    expected = {
        ("Brio", "T1"): (63_736, 198, 198),
        ("Brio", "T2"): (56_901, 198, 198),
        ("Luma", "T1"): (68_705, 198, 198),
        ("Luma", "T2"): (72_977, 199, 199),
    }

    for (brand, period), reference in expected.items():
        assert _aggregate(
            rows,
            brand=brand,
            metric="unidades",
            months=PERIODS[period],
            channel="Moderno",
        ) == reference


def test_independent_csv_reference_applies_quality_rules_per_brand() -> None:
    rows, exact_duplicates, conflicts = _deduplicate_source_rows()
    invalid_months = defaultdict(int)
    for row in rows:
        brand = (row.get("marca") or "").strip().casefold()
        if brand in {"brio", "luma"} and row.get("mes") not in VALID_MONTHS:
            invalid_months[brand] += 1

    assert exact_duplicates == 1
    assert conflicts == ()
    assert dict(invalid_months) == {"brio": 1}

    # These partial coverages prove that the missing CSV fields stay missing;
    # they are counted as observed rows but never added as zero-valued records.
    assert _aggregate(rows, brand="Brio", metric="venta_neta_cop", months=T2_MONTHS) == (
        1_282_713_700, 393, 394,
    )
    assert _aggregate(rows, brand="Luma", metric="unidades", months=T2_MONTHS) == (
        160_576, 402, 403,
    )

    # Luma's negative April posting participates with its recorded sign in both
    # metric totals. In particular, do not take absolute values or discard it.
    negative_luma = [
        row for row in rows
        if (row.get("marca") or "").strip().casefold() == "luma"
        and row.get("registro_id", "").strip() == "V03998"
    ]
    assert len(negative_luma) == 1
    assert _integer_or_missing(negative_luma[0]["venta_neta_cop"]) == -1_000_000
    assert _integer_or_missing(negative_luma[0]["unidades"]) == -90
