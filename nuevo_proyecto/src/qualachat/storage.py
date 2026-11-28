"""Lossless CSV ingestion and local SQLite storage.

The loader deliberately keeps every source row. Duplicate identifiers and
negative movements are audited and handled by a separate policy layer; this
module never silently drops or imputes observations.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


REQUIRED_COLUMNS = (
    "registro_id",
    "mes",
    "marca",
    "region",
    "canal",
    "punto_venta_id",
    "presentacion",
    "unidades",
    "venta_neta_cop",
)


@dataclass(frozen=True, slots=True)
class Sale:
    source_row: int
    registro_id: str
    mes: str
    marca: str
    region: str
    canal: str
    punto_venta_id: str
    presentacion: str
    unidades: int | None
    venta_neta_cop: int | None
    raw_json: str
    quality_issues: tuple["QualityIssue", ...]


@dataclass(frozen=True, slots=True)
class QualityIssue:
    field: str
    issue_type: str
    raw_value: str


@dataclass(frozen=True, slots=True)
class IngestSummary:
    source_name: str
    source_sha256: str
    row_count: int


def project_root() -> Path:
    """Return the project root for both package and source-checkout installs."""
    return Path(__file__).resolve().parents[2]


def default_sources_dir() -> Path:
    return project_root() / "data" / "sources"


def read_sales_csv(path: str | Path) -> list[Sale]:
    """Read and type-check source rows while preserving their physical line number."""
    source = Path(path)
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = tuple(reader.fieldnames or ())
        missing = sorted(set(REQUIRED_COLUMNS) - set(columns))
        if missing:
            raise ValueError(f"Faltan columnas requeridas en el CSV: {', '.join(missing)}")
        if len(columns) != len(set(columns)):
            raise ValueError("El CSV contiene nombres de columna duplicados.")

        rows: list[Sale] = []
        for line_number, raw in enumerate(reader, start=2):
            if None in raw:
                raise ValueError(f"La fila {line_number} tiene más campos que el encabezado.")
            missing_values = [
                name
                for name in REQUIRED_COLUMNS
                if name not in ("unidades", "venta_neta_cop")
                and (raw.get(name) is None or not raw[name].strip())
            ]
            if missing_values:
                raise ValueError(
                    f"La fila {line_number} no contiene los campos: {', '.join(missing_values)}"
                )

            issues: list[QualityIssue] = []
            parsed_metrics: dict[str, int | None] = {}
            for field in ("unidades", "venta_neta_cop"):
                value = raw[field] or ""
                stripped = value.strip()
                if not stripped:
                    parsed_metrics[field] = None
                    issues.append(QualityIssue(field, "missing", value))
                    continue
                try:
                    parsed = int(stripped)
                except ValueError:
                    parsed_metrics[field] = None
                    issues.append(QualityIssue(field, "non_integer", value))
                    continue
                parsed_metrics[field] = parsed
                if parsed < 0:
                    issues.append(QualityIssue(field, "negative", value))

            rows.append(
                Sale(
                    source_row=line_number,
                    registro_id=raw["registro_id"].strip(),
                    mes=raw["mes"].strip(),
                    marca=raw["marca"].strip(),
                    region=raw["region"].strip(),
                    canal=raw["canal"].strip(),
                    punto_venta_id=raw["punto_venta_id"].strip(),
                    presentacion=raw["presentacion"].strip(),
                    unidades=parsed_metrics["unidades"],
                    venta_neta_cop=parsed_metrics["venta_neta_cop"],
                    raw_json=json.dumps(raw, ensure_ascii=False, sort_keys=True),
                    quality_issues=tuple(issues),
                )
            )
    if not rows:
        raise ValueError("El CSV no contiene observaciones; no se reemplazó la base vigente.")
    return rows


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS sales (
            source_row INTEGER PRIMARY KEY,
            registro_id TEXT NOT NULL,
            mes TEXT NOT NULL,
            marca TEXT NOT NULL,
            region TEXT NOT NULL,
            canal TEXT NOT NULL,
            punto_venta_id TEXT NOT NULL,
            presentacion TEXT NOT NULL,
            unidades INTEGER,
            venta_neta_cop INTEGER,
            raw_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sales_month_brand ON sales (mes, marca);
        CREATE INDEX IF NOT EXISTS idx_sales_region_channel ON sales (region, canal);
        CREATE TABLE IF NOT EXISTS ingest_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_name TEXT NOT NULL,
            source_sha256 TEXT NOT NULL,
            row_count INTEGER NOT NULL,
            imported_at_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quality_issues (
            source_row INTEGER NOT NULL,
            field TEXT NOT NULL,
            issue_type TEXT NOT NULL,
            raw_value TEXT NOT NULL,
            PRIMARY KEY (source_row, field),
            FOREIGN KEY (source_row) REFERENCES sales(source_row) ON DELETE CASCADE
        );
        """
    )


def ingest_sales_csv(path: str | Path, database: str | Path) -> IngestSummary:
    """Replace the current SQLite snapshot atomically after a full CSV parse."""
    source = Path(path)
    sales = read_sales_csv(source)
    database_path = Path(database)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    digest = _sha256(source)
    values: Iterable[tuple[object, ...]] = (
        (
            row.source_row,
            row.registro_id,
            row.mes,
            row.marca,
            row.region,
            row.canal,
            row.punto_venta_id,
            row.presentacion,
            row.unidades,
            row.venta_neta_cop,
            row.raw_json,
        )
        for row in sales
    )
    with closing(sqlite3.connect(database_path)) as connection:
        with connection:
            _create_schema(connection)
            connection.execute("DELETE FROM quality_issues")
            connection.execute("DELETE FROM sales")
            connection.executemany(
                """INSERT INTO sales (
                    source_row, registro_id, mes, marca, region, canal,
                    punto_venta_id, presentacion, unidades, venta_neta_cop, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                values,
            )
            connection.executemany(
                "INSERT INTO quality_issues (source_row, field, issue_type, raw_value) "
                "VALUES (?, ?, ?, ?)",
                (
                    (row.source_row, issue.field, issue.issue_type, issue.raw_value)
                    for row in sales
                    for issue in row.quality_issues
                ),
            )
            connection.execute(
                "INSERT INTO ingest_runs (source_name, source_sha256, row_count, imported_at_utc) "
                "VALUES (?, ?, ?, ?)",
                (
                    source.name,
                    digest,
                    len(sales),
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
    return IngestSummary(source.name, digest, len(sales))
