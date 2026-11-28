from decimal import Decimal
from hashlib import sha256

import pytest

from qualachat.analytics import compare_periods, rank_regions
from qualachat.contracts import Metric
from qualachat.storage import default_sources_dir, ingest_sales_csv, read_sales_csv


SOURCE_SHA256 = "05a505ecdee72a7e7ad810f81a45d1438856d8c68224f6d8862edb533cf7719a"

# Fixed expectations from the independently audited step 5 reference.
# Each tuple contains T1, T2, absolute change, and displayed percent.
REFERENCE = {
    Metric.NET_SALES_COP: {
        "Sur": (363_431_600, 253_404_600, -110_027_000, "-30.27"),
        "Centro": (314_314_900, 285_924_400, -28_390_500, "-9.03"),
        "Occidente": (253_170_900, 239_821_500, -13_349_400, "-5.27"),
        "Norte": (272_236_000, 262_773_400, -9_462_600, "-3.48"),
        "Oriente": (230_096_600, 240_789_800, 10_693_200, "4.65"),
        "Total": (1_433_250_000, 1_282_713_700, -150_536_300, "-10.50"),
    },
    Metric.UNITS: {
        "Sur": (36_440, 25_609, -10_831, "-29.72"),
        "Centro": (31_583, 28_744, -2_839, "-8.99"),
        "Occidente": (25_182, 23_840, -1_342, "-5.33"),
        "Norte": (26_884, 25_956, -928, "-3.45"),
        "Oriente": (22_744, 23_794, 1_050, "4.62"),
        "Total": (142_833, 127_943, -14_890, "-10.42"),
    },
}


@pytest.fixture(scope="module")
def audited_database(tmp_path_factory):
    source = default_sources_dir() / "02_Ventas_2026.csv"
    assert sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256
    database = tmp_path_factory.mktemp("brio_reference") / "sales.sqlite3"
    ingest_sales_csv(source, database)
    assert sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256
    return database


@pytest.mark.parametrize("metric", REFERENCE, ids=["cop", "unidades"])
def test_quarter_totals_and_regional_ranking(audited_database, metric):
    ranking = rank_regions(audited_database, metric=metric)
    total = compare_periods(audited_database, metric=metric).rows[0]
    ordered_rows = ranking.comparison.rows
    assert [row.groups["region"] for row in ordered_rows] == [
        "Sur", "Centro", "Occidente", "Norte", "Oriente"
    ]
    assert [row.groups["region"] for row in ranking.leaders] == ["Sur"]
    assert ranking.comparison.source_sha256 == SOURCE_SHA256

    regional_rows = {row.groups["region"]: row for row in ordered_rows}
    for label, (t1, t2, difference, percent) in REFERENCE[metric].items():
        row = total if label == "Total" else regional_rows[label]
        assert (row.t1.total, row.t2.total, row.difference) == (t1, t2, difference), label
        assert row.variation_percent.quantize(Decimal("0.01")) == Decimal(percent), label

    assert (total.t1.valid_rows, total.t1.observed_rows) == (393, 393)
    sur = regional_rows["Sur"]
    if metric is Metric.NET_SALES_COP:
        assert (total.t2.valid_rows, total.t2.observed_rows) == (393, 394)
        assert (sur.t2.valid_rows, sur.t2.observed_rows) == (78, 79)
        assert any("T2 es parcial" in warning for warning in sur.warnings)
    else:
        assert (total.t2.valid_rows, total.t2.observed_rows) == (394, 394)
        assert (sur.t2.valid_rows, sur.t2.observed_rows) == (79, 79)
        assert not any("T2 es parcial" in warning for warning in sur.warnings)


def test_audited_incidents_keep_source_traceability(audited_database):
    rows = read_sales_csv(default_sources_dir() / "02_Ventas_2026.csv")
    incidents = {row.registro_id: row for row in rows}
    assert len(rows) == 4000
    assert [row.source_row for row in rows if row.registro_id == "V01999"] == [2000, 3998]
    assert incidents["V03999"].mes == "2026-13"
    assert incidents["V02929"].region == "Sur"
    assert incidents["V02612"].canal == "Moderno"
    assert (incidents["V03997"].venta_neta_cop, incidents["V03997"].unidades) == (None, 205)
    assert (incidents["V03358"].venta_neta_cop, incidents["V03358"].unidades) == (935_000, None)
    negative = incidents["V03998"]
    assert (negative.venta_neta_cop, negative.unidades) == (-1_000_000, -90)
    assert {(issue.field, issue.issue_type) for issue in negative.quality_issues} == {
        ("venta_neta_cop", "negative"), ("unidades", "negative")
    }
