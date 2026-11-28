from __future__ import annotations

import csv
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from qualachat.analytics import (
    QueryValidationError,
    compare_periods,
    rank_regions,
)
from qualachat.contracts import Dimension, Metric
from qualachat.storage import default_sources_dir, ingest_sales_csv


PROJECT = Path(__file__).resolve().parents[1]
HEADER = (
    "registro_id,mes,marca,region,canal,punto_venta_id,presentacion,"
    "unidades,venta_neta_cop\n"
)


def create_database(tmp_path: Path, lines: list[str]) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "sales.csv"
    source.write_text(HEADER + "".join(line + "\n" for line in lines), encoding="utf-8", newline="")
    database = tmp_path / "sales.sqlite3"
    ingest_sales_csv(source, database)
    return database


def test_regional_ranking_matches_independent_reference():
    database = PROJECT / "data" / "sales_test.sqlite3"
    try:
        ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
        ranking = rank_regions(database)
    finally:
        database.unlink(missing_ok=True)

    reference = json.loads((PROJECT / "auditoria" / "referencia_brio.json").read_text(encoding="utf-8"))
    expected = {item["region"]: item for item in reference["regional_sales"]}
    actual = {row.groups["region"]: row for row in ranking.comparison.rows}

    assert [row.groups["region"] for row in ranking.leaders] == ["Sur"]
    assert actual.keys() == expected.keys()
    for region, row in actual.items():
        target = expected[region]
        assert row.t1.total == target["T1"]
        assert row.t2.total == target["T2"]
        assert row.difference == target["difference"]
        assert row.variation_percent == Decimal(target["percent"])
    sur = actual["Sur"]
    assert (sur.t2.valid_rows, sur.t2.observed_rows) == (78, 79)
    assert any("T2 es parcial" in warning for warning in sur.warnings)
    assert any("copia(s) exacta(s)" in warning for warning in ranking.comparison.warnings)
    assert any("mes inválido" in warning for warning in ranking.comparison.warnings)


def test_breakdown_filters_and_uses_units_when_requested(tmp_path):
    database = create_database(
        tmp_path,
        [
            "A1,2026-01,Brio,Sur,Tradicional,SU-T-1,Familiar,10,1000",
            "A2,2026-04,Brio,Sur,Tradicional,SU-T-1,Familiar,8,800",
            "A3,2026-01,Brio,Sur,Moderno,SU-M-1,Familiar,12,1200",
            "A4,2026-04,Brio,Sur,Moderno,SU-M-1,Familiar,6,600",
            "A5,2026-01,Brio,Sur,Moderno,SU-M-1,Individual,3,300",
            "A6,2026-04,Brio,Sur,Moderno,SU-M-1,Individual,2,200",
        ],
    )

    result = compare_periods(
        database,
        metric=Metric.UNITS,
        filters={"region": "sur", "presentation": "Familiar"},
        group_by=[Dimension.CHANNEL],
    )

    channels = {row.groups["channel"]: row for row in result.rows}
    assert result.metric is Metric.UNITS
    assert result.filters == {"region": "Sur", "presentacion": "Familiar"}
    assert channels["Tradicional"].t1.total == 10
    assert channels["Tradicional"].t2.total == 8
    assert channels["Moderno"].t1.total == 12
    assert channels["Moderno"].t2.total == 6


def test_identical_duplicate_id_counts_once_and_reports_warning(tmp_path):
    row = "A1,2026-04,Brio,Norte,Tradicional,NO-T-1,Familiar,2,500"
    database = create_database(
        tmp_path,
        [
            "A0,2026-01,Brio,Norte,Tradicional,NO-T-1,Familiar,4,1000",
            row,
            row,
        ],
    )

    result = compare_periods(database, filters={"region": "Norte"})

    assert result.rows[0].t2.total == 500
    assert any("1 copia(s) exacta(s)" in warning for warning in result.warnings)


def test_conflicting_duplicate_id_is_quarantined(tmp_path):
    database = create_database(
        tmp_path,
        [
            "A1,2026-01,Brio,Sur,Tradicional,SU-T-1,Familiar,10,1000",
            "A1,2026-04,Brio,Sur,Tradicional,SU-T-1,Familiar,5,500",
        ],
    )

    result = compare_periods(database, filters={"region": "Sur"})

    assert result.rows[0].t1.observed_rows == 0
    assert result.rows[0].t2.observed_rows == 0
    assert any("en cuarentena 1 ID" in warning for warning in result.warnings)


def test_missing_value_is_excluded_without_imputation_and_coverage_is_partial(tmp_path):
    database = create_database(
        tmp_path,
        [
            "A1,2026-01,Brio,Sur,Tradicional,SU-T-1,Individual,10,1000",
            "A2,2026-04,Brio,Sur,Tradicional,SU-T-1,Individual,5,500",
            "A3,2026-05,Brio,Sur,Tradicional,SU-T-2,Individual,4,N/D",
        ],
    )

    result = compare_periods(database, filters={"region": "Sur"})
    row = result.rows[0]
    assert row.t2.total == 500
    assert (row.t2.valid_rows, row.t2.observed_rows) == (1, 2)
    assert row.difference == -500
    assert row.variation_percent == Decimal("-50.0")
    assert any("T2 es parcial" in warning for warning in row.warnings)


def test_zero_base_is_not_reported_as_percentage(tmp_path):
    database = create_database(
        tmp_path,
        [
            "A1,2026-01,Brio,Centro,Moderno,CE-M-1,Familiar,0,0",
            "A2,2026-04,Brio,Centro,Moderno,CE-M-1,Familiar,5,500",
        ],
    )

    row = compare_periods(database).rows[0]
    assert row.t1.total == 0
    assert row.t2.total == 500
    assert row.difference == 500
    assert row.variation_percent is None
    assert any("indefinida" in warning for warning in row.warnings)


def test_missing_period_differs_from_observed_zero(tmp_path):
    database = create_database(
        tmp_path,
        ["A1,2026-04,Brio,Centro,Moderno,CE-M-1,Familiar,5,500"],
    )
    result = compare_periods(database)
    row = result.rows[0]
    assert row.t1.observed_rows == 0
    assert row.t1.total is None
    assert row.t2.observed_rows == 1
    assert row.t2.total == 500
    assert row.variation_percent is None
    assert any("T1 no tiene observaciones" in warning for warning in row.warnings)


def test_signed_nonzero_base_and_unavailable_rows_in_ranking(tmp_path):
    database = create_database(
        tmp_path,
        [
            "A1,2026-01,Brio,Centro,Moderno,CE-M-1,Familiar,0,0",
            "A2,2026-04,Brio,Centro,Moderno,CE-M-1,Familiar,5,500",
            "B1,2026-01,Brio,Sur,Moderno,SU-M-1,Familiar,-10,-1000",
            "B2,2026-04,Brio,Sur,Moderno,SU-M-1,Familiar,-5,-500",
        ],
    )

    ranking = rank_regions(database)
    sur, centro = ranking.comparison.rows
    assert (sur.groups["region"], sur.difference, sur.variation_percent) == (
        "Sur", 500, Decimal("-50"),
    )
    assert centro.groups["region"] == "Centro"
    assert centro.variation_percent is None
    assert ranking.leaders == (sur,)


def test_no_decline_and_ties_are_handled(tmp_path):
    rising = create_database(
        tmp_path / "rising",
        [
            "A1,2026-01,Brio,Norte,Tradicional,NO-T-1,Familiar,10,100",
            "A2,2026-04,Brio,Norte,Tradicional,NO-T-1,Familiar,20,200",
        ],
    )
    result = rank_regions(rising)
    assert result.no_region_declined is True
    assert result.leaders == ()

    tied = create_database(
        tmp_path / "tied",
        [
            "A1,2026-01,Brio,Norte,Tradicional,NO-T-1,Familiar,10,100",
            "A2,2026-04,Brio,Norte,Tradicional,NO-T-1,Familiar,5,50",
            "B1,2026-01,Brio,Sur,Tradicional,SU-T-1,Familiar,20,200",
            "B2,2026-04,Brio,Sur,Tradicional,SU-T-1,Familiar,10,100",
        ],
    )
    result = rank_regions(tied)
    assert {row.groups["region"] for row in result.leaders} == {"Norte", "Sur"}


def test_unknown_filter_and_dimension_are_rejected(tmp_path):
    database = create_database(
        tmp_path,
        ["A1,2026-01,Brio,Norte,Tradicional,NO-T-1,Familiar,1,1"],
    )
    with pytest.raises(QueryValidationError, match="Valores permitidos"):
        compare_periods(database, filters={"region": "Bogotá"})
    with pytest.raises(QueryValidationError, match="Dimensión no permitida"):
        compare_periods(database, group_by=["punto_venta_id"])

