from collections import defaultdict

import pytest
from pydantic import ValidationError

from qualachat.analytics import SalesTotalResult
from qualachat.tools.analytics import SalesQuery, query_sales
from test_multibrand_engine import sales_database
from test_multibrand_reference import _aggregate, _deduplicate_source_rows, _integer_or_missing


def test_total_for_one_month_matches_independent_csv(sales_database):
    result = query_sales(sales_database, SalesQuery(months=["2026-02"], brands=["Luma"]))
    source_rows, _, _ = _deduplicate_source_rows()
    expected = _aggregate(
        source_rows, brand="Brio", metric="venta_neta_cop", months=frozenset({"2026-02"}),
    )

    assert isinstance(result, SalesTotalResult)
    assert result.months == ("2026-02",)
    assert len(result.rows) == 1
    value = result.rows[0].value
    assert (value.total, value.valid_rows, value.observed_rows) == expected


def test_several_months_as_a_single_total_with_filters(sales_database):
    result = query_sales(sales_database, SalesQuery(
        metric="units", months=["2026-04", "2026-02"],
        filters={"region": "Sur", "channel": "Moderno", "presentation": "Familiar"},
    ))
    source_rows, _, _ = _deduplicate_source_rows()
    relevant = [
        row for row in source_rows
        if row["marca"].strip().casefold() == "brio"
        and row["mes"] in {"2026-02", "2026-04"}
        and row["region"].strip() == "Sur" and row["presentacion"].strip() == "Familiar"
    ]

    assert result.group_by == ()
    assert result.filters == {"region": "Sur", "canal": "Moderno", "presentacion": "Familiar"}
    assert result.months == ("2026-02", "2026-04")
    assert len(result.rows) == 1
    value = result.rows[0].value
    assert (value.total, value.valid_rows, value.observed_rows) == _aggregate(
        relevant, brand="Brio", metric="unidades", months=frozenset(result.months), channel="Moderno",
    )


def test_inclusive_interval_grouped_by_month_channel_and_catalog_brand(sales_database):
    result = query_sales(sales_database, SalesQuery(
        month_range={"start": "2026-02", "end": "2026-04"}, group_by=["month", "channel"],
        brands=["Brio", "Luma"], filters={"presentation": "Familiar"},
    ), brand_scope="catalog")
    source_rows, _, _ = _deduplicate_source_rows()
    totals = defaultdict(list)
    for row in source_rows:
        brand = row["marca"].strip().title()
        if brand in {"Brio", "Luma"} and row["mes"] in result.months and row["presentacion"].strip() == "Familiar":
            totals[(row["mes"], row["canal"].strip(), brand)].append(_integer_or_missing(row["venta_neta_cop"]))

    assert result.months == ("2026-02", "2026-03", "2026-04")
    assert result.group_by == ("month", "channel", "brand")
    assert result.filters == {"presentacion": "Familiar", "marca": "Brio, Luma"}
    actual = {
        (row.groups["month"], row.groups["channel"], row.groups["brand"]):
        (row.value.total, row.value.valid_rows, row.value.observed_rows)
        for row in result.rows
    }
    expected = {
        key: (sum(valid) if valid else None, len(valid), len(values))
        for key, values in totals.items()
        for valid in [[value for value in values if value is not None]]
    }
    assert actual == expected


def test_month_grouping_defaults_to_available_months(sales_database):
    result = query_sales(sales_database, SalesQuery(group_by=["month"]))
    source_rows, _, _ = _deduplicate_source_rows()
    assert result.months == tuple(f"2026-{month:02d}" for month in range(1, 7))
    assert [row.groups["month"] for row in result.rows] == list(result.months)
    may_row = next(row.value for row in result.rows if row.groups["month"] == "2026-05")
    assert may_row.coverage_complete is False
    assert (may_row.valid_rows, may_row.observed_rows) == (131, 132)
    june_row = next(row.value for row in result.rows if row.groups["month"] == "2026-06")
    assert june_row.coverage_complete is True
    for row in result.rows:
        expected = _aggregate(
            source_rows, brand="Brio", metric="venta_neta_cop", months=frozenset({row.groups["month"]}),
        )
        assert (row.value.total, row.value.valid_rows, row.value.observed_rows) == expected


@pytest.mark.parametrize("parameters", [
    {"months": ["2026-02", "2026-02"]},
    {"months": ["2026-07"]},
    {"months": ["2026-02-04"]},
    {"months": []},
    {"month_range": {"start": "2026-03", "end": "2026-02"}},
    {"month_range": {"start": "2026-02", "end": "2026-07"}},
    {"months": ["2026-02"], "month_range": {"start": "2026-01", "end": "2026-03"}},
    {"group_by": ["week"]},
    {"months": ["2026-02"], "sort_by": "variation_ascending"},
])
def test_monthly_contract_rejects_unsupported_operations(parameters):
    with pytest.raises(ValidationError):
        SalesQuery.model_validate(parameters)
