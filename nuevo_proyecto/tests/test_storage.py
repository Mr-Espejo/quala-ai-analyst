from __future__ import annotations

import csv
import sqlite3

import pytest

from qualachat.storage import ingest_sales_csv, read_sales_csv


HEADER = (
    "registro_id,mes,marca,region,canal,punto_venta_id,presentacion,"
    "unidades,venta_neta_cop\n"
)


def write_csv(path, body: str) -> None:
    path.write_text(HEADER + body, encoding="utf-8", newline="")


def test_reader_preserves_duplicate_ids_and_source_line_numbers(tmp_path):
    source = tmp_path / "sales.csv"
    write_csv(
        source,
        "V1,2026-01,Brio,Norte,Tradicional,NO-T-001,Familiar,2,100\n"
        "V1,2026-01,Brio,Norte,Tradicional,NO-T-001,Familiar,3,200\n",
    )

    rows = read_sales_csv(source)

    assert [row.source_row for row in rows] == [2, 3]
    assert [row.registro_id for row in rows] == ["V1", "V1"]
    assert [row.venta_neta_cop for row in rows] == [100, 200]
    assert all(row.raw_json for row in rows)


def test_ingest_is_repeatable_and_keeps_all_rows(tmp_path):
    source = tmp_path / "sales.csv"
    database = tmp_path / "db" / "sales.sqlite3"
    write_csv(
        source,
        "V1,2026-01,Brio,Norte,Tradicional,NO-T-001,Familiar,2,100\n"
        "V1,2026-01,Brio,Norte,Tradicional,NO-T-001,Familiar,3,200\n"
        "V2,2026-05,Brio,Sur,Tradicional,SU-T-001,Individual,1,N/D\n",
    )

    summary = ingest_sales_csv(source, database)
    ingest_sales_csv(source, database)

    with sqlite3.connect(database) as connection:
        count, total = connection.execute(
            "SELECT count(*), sum(venta_neta_cop) FROM sales"
        ).fetchone()
        runs = connection.execute("SELECT count(*) FROM ingest_runs").fetchone()[0]
    assert summary.row_count == 3
    assert count == 3
    assert total == 300
    assert runs == 2
    with sqlite3.connect(database) as connection:
        issues = connection.execute("SELECT count(*) FROM quality_issues").fetchone()[0]
    assert issues == 1


def test_failed_reimport_leaves_last_good_snapshot(tmp_path):
    source = tmp_path / "sales.csv"
    database = tmp_path / "sales.sqlite3"
    write_csv(
        source,
        "V1,2026-01,Brio,Norte,Tradicional,NO-T-001,Familiar,2,100\n",
    )
    ingest_sales_csv(source, database)
    source.write_text("registro_id,mes,marca\nV2,2026-01,Brio\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Faltan columnas"):
        ingest_sales_csv(source, database)

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT registro_id, venta_neta_cop FROM sales ORDER BY source_row"
        ).fetchall()
    assert rows == [("V1", 100)]


def test_invalid_metric_is_preserved_as_null_and_flagged(tmp_path):
    source = tmp_path / "sales.csv"
    database = tmp_path / "sales.sqlite3"
    write_csv(
        source,
        "V1,2026-05,Brio,Sur,Tradicional,SU-T-001,Individual,205,N/D\n"
        "V2,2026-06,Luma,Norte,Moderno,NO-M-001,Familiar,,935000\n",
    )

    ingest_sales_csv(source, database)

    with sqlite3.connect(database) as connection:
        values = connection.execute(
            "SELECT unidades, venta_neta_cop FROM sales ORDER BY source_row"
        ).fetchall()
        issues = connection.execute(
            "SELECT source_row, field, issue_type, raw_value FROM quality_issues "
            "ORDER BY source_row, field"
        ).fetchall()
    assert values == [(205, None), (None, 935000)]
    assert issues == [
        (2, "venta_neta_cop", "non_integer", "N/D"),
        (3, "unidades", "missing", ""),
    ]


def test_reader_rejects_missing_column(tmp_path):
    source = tmp_path / "bad.csv"
    source.write_text(
        "registro_id,mes,marca\nV1,2026-01,Brio\n", encoding="utf-8", newline=""
    )
    with pytest.raises(ValueError, match="Faltan columnas"):
        read_sales_csv(source)
