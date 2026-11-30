from __future__ import annotations

from pathlib import Path

import pytest

from qualachat.analytics import QueryValidationError, brand_catalog
from qualachat.contracts import Dimension, Metric, QueryFilters
from qualachat.storage import default_sources_dir, ingest_sales_csv
from qualachat.tools.analytics import SalesQuery, query_sales
from test_multibrand_reference import (
    PERIODS,
    T1_MONTHS,
    T2_MONTHS,
    _aggregate,
    _deduplicate_source_rows,
)


PROJECT = Path(__file__).resolve().parents[1]
SOURCE_CSV = default_sources_dir() / "02_Ventas_2026.csv"


@pytest.fixture
def sales_database(tmp_path: Path) -> Path:
    database = tmp_path / "multi_brand.sqlite3"
    ingest_sales_csv(SOURCE_CSV, database)
    return database


def _rows_by_brand(result):
    return {row.groups["brand"]: row for row in result.rows}


def test_catalog_scope_matches_independent_brand_and_moderno_references(sales_database: Path) -> None:
    independent_rows, _, _ = _deduplicate_source_rows()
    catalog = brand_catalog(sales_database)
    assert catalog == ("Brio", "Luma", "Nativa", "Rizo", "Senda")

    cop_result = query_sales(
        sales_database,
        SalesQuery(
            metric=Metric.NET_SALES_COP,
            brands=["Brio", "Luma"],
            group_by=[Dimension.BRAND],
        ),
        brand_scope="catalog",
    )
    cop_rows = _rows_by_brand(cop_result)
    for brand in ("Brio", "Luma"):
        assert cop_rows[brand].t1.total == _aggregate(
            independent_rows, brand=brand, metric="venta_neta_cop", months=T1_MONTHS
        )[0]
        assert cop_rows[brand].t2.total == _aggregate(
            independent_rows, brand=brand, metric="venta_neta_cop", months=T2_MONTHS
        )[0]

    modern_units_result = query_sales(
        sales_database,
        SalesQuery(
            metric=Metric.UNITS,
            filters=QueryFilters(channel="Moderno"),
            brands=["Brio", "Luma"],
            group_by=[Dimension.BRAND],
        ),
        brand_scope="catalog",
    )
    modern_units_rows = _rows_by_brand(modern_units_result)
    for brand in ("Brio", "Luma"):
        for period, months in PERIODS.items():
            period_value = modern_units_rows[brand].t1 if period == "T1" else modern_units_rows[brand].t2
            expected = _aggregate(
                independent_rows,
                brand=brand,
                metric="unidades",
                months=months,
                channel="Moderno",
            )
            assert (period_value.total, period_value.valid_rows, period_value.observed_rows) == expected


def test_catalog_grouping_returns_only_the_five_validated_brands(sales_database: Path) -> None:
    catalog = brand_catalog(sales_database)
    result = query_sales(
        sales_database,
        SalesQuery(group_by=[Dimension.BRAND]),
        brand_scope="catalog",
    )

    assert len(catalog) == 5
    assert {row.groups["brand"] for row in result.rows} == set(catalog)
    assert len(result.rows) == 5


def test_catalog_rejects_unknown_brands(sales_database: Path) -> None:
    with pytest.raises(QueryValidationError, match="catálogo"):
        query_sales(
            sales_database,
            SalesQuery(brands=["Marca inventada"]),
            brand_scope="catalog",
        )


def test_brio_scope_ignores_model_proposed_luma_brand_selection(sales_database: Path) -> None:
    result = query_sales(
        sales_database,
        SalesQuery(
            filters=QueryFilters(brand="Luma"),
            brands=["Luma"],
            group_by=[Dimension.BRAND],
        ),
        brand_scope="brio",
    )

    assert [row.groups["brand"] for row in result.rows] == ["Brio"]
    assert result.rows[0].t1.total == 1_433_250_000
    assert result.rows[0].t2.total == 1_282_713_700


def test_partial_coverage_and_signed_luma_postings_are_reported_per_brand(sales_database: Path) -> None:
    cop_result = query_sales(
        sales_database,
        SalesQuery(
            metric=Metric.NET_SALES_COP,
            brands=["Brio", "Luma"],
            group_by=[Dimension.BRAND],
        ),
        brand_scope="catalog",
    )
    cop_rows = _rows_by_brand(cop_result)

    assert (cop_rows["Brio"].t2.valid_rows, cop_rows["Brio"].t2.observed_rows) == (393, 394)
    assert any("T2 es parcial" in warning for warning in cop_rows["Brio"].warnings)
    assert all("Luma" not in warning for warning in cop_rows["Brio"].warnings)
    assert cop_rows["Luma"].t2.total == 1_500_572_500
    assert any("Luma" in warning and "negativo(s)" in warning for warning in cop_rows["Luma"].warnings)

    units_result = query_sales(
        sales_database,
        SalesQuery(
            metric=Metric.UNITS,
            brands=["Brio", "Luma"],
            group_by=[Dimension.BRAND],
        ),
        brand_scope="catalog",
    )
    units_rows = _rows_by_brand(units_result)
    assert (units_rows["Luma"].t2.valid_rows, units_rows["Luma"].t2.observed_rows) == (402, 403)
    assert any("T2 es parcial" in warning for warning in units_rows["Luma"].warnings)
    assert any("Luma" in warning and "negativo(s)" in warning for warning in units_rows["Luma"].warnings)
