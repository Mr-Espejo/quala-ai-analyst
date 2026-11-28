"""Deterministic, parameter-validated period comparisons over SQLite sales."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Iterable, Mapping

from qualachat.contracts import Dimension, Metric, QueryFilters, RankingFocus


T1_MONTHS = ("2026-01", "2026-02", "2026-03")
T2_MONTHS = ("2026-04", "2026-05", "2026-06")
ALL_VALID_MONTHS = T1_MONTHS + T2_MONTHS

_DIMENSION_COLUMNS = {
    Dimension.REGION: "region",
    Dimension.CHANNEL: "canal",
    Dimension.PRESENTATION: "presentacion",
    Dimension.BRAND: "marca",
}
_FILTER_COLUMNS = {
    "region": ("region", {"norte": "Norte", "centro": "Centro", "sur": "Sur", "oriente": "Oriente", "occidente": "Occidente"}),
    "channel": ("canal", {"tradicional": "Tradicional", "moderno": "Moderno"}),
    "presentation": ("presentacion", {"individual": "Individual", "familiar": "Familiar"}),
    "brand": ("marca", {"brio": "Brio", "brío": "Brio"}),
}
_METRIC_COLUMNS = {
    Metric.NET_SALES_COP: ("venta_neta_cop", "Venta neta (COP)"),
    Metric.UNITS: ("unidades", "Unidades"),
}

_BASE_CTES = """
WITH conflict_ids AS (
    SELECT trim(registro_id) AS registro_id
    FROM sales
    GROUP BY trim(registro_id)
    HAVING COUNT(DISTINCT raw_json) > 1
), ranked AS (
    SELECT
        s.source_row,
        trim(s.registro_id) AS registro_id,
        s.mes,
        'Brio' AS marca,
        trim(s.region) AS region,
        trim(s.canal) AS canal,
        trim(s.presentacion) AS presentacion,
        s.unidades,
        s.venta_neta_cop,
        s.raw_json,
        ROW_NUMBER() OVER (
            PARTITION BY trim(s.registro_id), s.raw_json
            ORDER BY s.source_row
        ) AS duplicate_ordinal
    FROM sales AS s
    WHERE upper(trim(s.marca)) = 'BRIO'
      AND s.mes IN ('2026-01','2026-02','2026-03','2026-04','2026-05','2026-06')
), eligible AS (
    SELECT r.*
    FROM ranked AS r
    WHERE r.duplicate_ordinal = 1
      AND NOT EXISTS (
          SELECT 1 FROM conflict_ids AS c WHERE c.registro_id = r.registro_id
      )
)
"""


class QueryValidationError(ValueError):
    """A model-proposed filter or grouping is not supported by the case."""


@dataclass(frozen=True, slots=True)
class PeriodValue:
    total: int | None
    observed_rows: int
    valid_rows: int

    @property
    def coverage_complete(self) -> bool:
        return self.observed_rows > 0 and self.observed_rows == self.valid_rows


@dataclass(frozen=True, slots=True)
class ComparisonRow:
    groups: Mapping[str, str]
    t1: PeriodValue
    t2: PeriodValue
    difference: int | None
    variation_percent: Decimal | None
    warnings: tuple[str, ...] = ()

    @property
    def comparable(self) -> bool:
        return (
            self.t1.coverage_complete
            and self.t2.coverage_complete
            and self.variation_percent is not None
        )

    @property
    def has_calculated_variation(self) -> bool:
        """Whether the available values produce a percentage, even if coverage is partial."""
        return self.variation_percent is not None


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    metric: Metric
    metric_label: str
    filters: Mapping[str, str]
    group_by: tuple[str, ...]
    rows: tuple[ComparisonRow, ...]
    formula: str
    source_sha256: str | None
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RankingResult:
    comparison: ComparisonResult
    leaders: tuple[ComparisonRow, ...]
    no_region_declined: bool
    insufficient_comparable_regions: bool
    focus: RankingFocus = RankingFocus.GREATEST_DECLINE
    excluded_regions: tuple[str, ...] = ()


def _coerce_metric(metric: Metric | str) -> Metric:
    try:
        return metric if isinstance(metric, Metric) else Metric(metric)
    except ValueError as exc:
        raise QueryValidationError("La métrica debe ser venta neta en COP o unidades.") from exc


def _coerce_grouping(group_by: Iterable[Dimension | str]) -> tuple[Dimension, ...]:
    normalized: list[Dimension] = []
    for item in group_by:
        try:
            dimension = item if isinstance(item, Dimension) else Dimension(item)
        except ValueError as exc:
            raise QueryValidationError(f"Dimensión no permitida: {item}") from exc
        if dimension not in normalized:
            normalized.append(dimension)
    return tuple(normalized)


def validate_filters(filters: QueryFilters | Mapping[str, object] | None) -> dict[str, str]:
    """Canonicalize only whitelisted case, channel, region and presentation values."""
    if filters is None:
        candidate = QueryFilters()
    elif isinstance(filters, QueryFilters):
        candidate = filters
    else:
        try:
            candidate = QueryFilters.model_validate(filters)
        except Exception as exc:
            raise QueryValidationError("Filtros con campos o tipos no admitidos.") from exc

    clean: dict[str, str] = {}
    for field, (column, values) in _FILTER_COLUMNS.items():
        value = getattr(candidate, field)
        if value is None:
            continue
        canonical = values.get(value.strip().casefold())
        if canonical is None:
            choices = ", ".join(values.values())
            raise QueryValidationError(f"Filtro {field} no válido. Valores permitidos: {choices}.")
        clean[column] = canonical
    if "marca" in clean and clean["marca"] != "Brio":
        raise QueryValidationError("El paquete solo permite analizar la marca Brío.")
    return clean


def _where(filters: Mapping[str, str]) -> tuple[str, list[str]]:
    clauses: list[str] = []
    values: list[str] = []
    for column, value in filters.items():
        if column not in {"region", "canal", "presentacion", "marca"}:
            raise QueryValidationError(f"Filtro interno no permitido: {column}")
        if column == "marca":
            clauses.append("upper(trim(marca)) = upper(?)")
        else:
            clauses.append(f"trim({column}) = ?")
        values.append(value)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), values


def _and_where(where: str) -> str:
    return " AND " + where[7:] if where else ""


def _period_value(total: int | None, observed: int, valid: int) -> PeriodValue:
    return PeriodValue(total=total, observed_rows=int(observed), valid_rows=int(valid))


def _metric_quality_rows(
    connection: sqlite3.Connection,
    metric_column: str,
    filters: Mapping[str, str],
) -> tuple[int, int, int]:
    where, params = _where(filters)
    and_where = _and_where(where)
    duplicates = connection.execute(
        f"""
        WITH id_profiles AS (
            SELECT trim(registro_id) AS registro_id, count(DISTINCT raw_json) AS versions
            FROM sales
            GROUP BY trim(registro_id)
        ), copies AS (
            SELECT trim(s.registro_id) AS registro_id, s.raw_json, count(*) AS copies
            FROM sales AS s
            WHERE upper(trim(s.marca)) = 'BRIO'
              AND s.mes IN ('2026-01','2026-02','2026-03','2026-04','2026-05','2026-06'){and_where}
            GROUP BY trim(s.registro_id), s.raw_json
            HAVING count(*) > 1
        )
        SELECT coalesce(sum(c.copies - 1), 0)
        FROM copies AS c
        JOIN id_profiles AS p ON p.registro_id = c.registro_id
        WHERE p.versions = 1
        """,
        params,
    ).fetchone()[0]
    row = connection.execute(
        _BASE_CTES
        + f"""
        SELECT count(*) FILTER (WHERE {metric_column} IS NULL) AS missing_metric_rows,
               count(*) AS eligible_rows
        FROM eligible{where}
        """,
        params,
    ).fetchone()
    missing, rows = row or (0, 0)
    return int(duplicates or 0), int(missing or 0), int(rows or 0)


def _dataset_warnings(
    connection: sqlite3.Connection,
    filters: Mapping[str, str],
) -> tuple[str, ...]:
    where, params = _where(filters)
    and_where = _and_where(where)
    warnings: list[str] = []
    invalid_months = connection.execute(
        f"""
        SELECT count(*) FROM sales
        WHERE upper(trim(marca)) = 'BRIO'
          AND mes NOT IN ('2026-01','2026-02','2026-03','2026-04','2026-05','2026-06'){and_where}
        """,
        params,
    ).fetchone()[0]
    if invalid_months:
        warnings.append(
            f"Se excluyeron {invalid_months} fila(s) Brío con mes inválido fuera de T1/T2; no se asignaron a un trimestre."
        )

    conflicts = connection.execute(
        _BASE_CTES
        + f"""
        SELECT count(*) FROM (
            SELECT c.registro_id
            FROM conflict_ids AS c
            JOIN sales AS s ON trim(s.registro_id) = c.registro_id
            WHERE upper(trim(s.marca)) = 'BRIO'{and_where}
            GROUP BY c.registro_id
        )
        """,
        params,
    ).fetchone()[0]
    if conflicts:
        warnings.append(
            f"Se pusieron en cuarentena {conflicts} ID(s) repetidos con contenido en conflicto."
        )

    duplicates, _, _ = _metric_quality_rows(connection, "venta_neta_cop", filters)
    if duplicates:
        warnings.append(
            f"Se descartó {duplicates} copia(s) exacta(s) de IDs repetidos; no se deduplicaron combinaciones por dimensiones."
        )

    normalized = connection.execute(
        f"""
        SELECT count(*) FROM sales
        WHERE upper(trim(marca)) = 'BRIO'
          AND mes IN ('2026-01','2026-02','2026-03','2026-04','2026-05','2026-06')
          AND (marca <> trim(marca) OR region <> trim(region) OR canal <> trim(canal)
               OR presentacion <> trim(presentacion)){and_where}
        """,
        params,
    ).fetchone()[0]
    if normalized:
        warnings.append(
            f"Se normalizaron espacios y mayúsculas en {normalized} fila(s) Brío para reunir categorías equivalentes."
        )
    return tuple(warnings)


def compare_periods(
    database: str | Path,
    *,
    metric: Metric | str = Metric.NET_SALES_COP,
    filters: QueryFilters | Mapping[str, object] | None = None,
    group_by: Iterable[Dimension | str] = (),
) -> ComparisonResult:
    """Compare T1 and T2 totals with row-level metric coverage and quality notes.

    Exact duplicate IDs retain the earliest source line. Conflicting ID groups
    are excluded. Category whitespace is trimmed, Brio casing is normalized,
    only the six 2026 month values in T1/T2 are included, and unknown metrics
    are never imputed. All other same-dimension records remain independent rows.
    """
    selected_metric = _coerce_metric(metric)
    selected_filters = validate_filters(filters)
    dimensions = _coerce_grouping(group_by)
    metric_column, metric_label = _METRIC_COLUMNS[selected_metric]
    where, filter_params = _where(selected_filters)
    grouping_sql = ", ".join(_DIMENSION_COLUMNS[d] for d in dimensions)
    select_groups = f"{grouping_sql}, " if grouping_sql else ""
    group_clause = f" GROUP BY {grouping_sql}" if grouping_sql else ""
    order_clause = f" ORDER BY {grouping_sql}" if grouping_sql else ""

    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        records = connection.execute(
            _BASE_CTES
            + f"""
            SELECT {select_groups}
                sum(CASE WHEN mes IN ('2026-01','2026-02','2026-03') THEN {metric_column} END) AS t1_total,
                count(CASE WHEN mes IN ('2026-01','2026-02','2026-03') THEN 1 END) AS t1_observed,
                count(CASE WHEN mes IN ('2026-01','2026-02','2026-03') AND {metric_column} IS NOT NULL THEN 1 END) AS t1_valid,
                sum(CASE WHEN mes IN ('2026-04','2026-05','2026-06') THEN {metric_column} END) AS t2_total,
                count(CASE WHEN mes IN ('2026-04','2026-05','2026-06') THEN 1 END) AS t2_observed,
                count(CASE WHEN mes IN ('2026-04','2026-05','2026-06') AND {metric_column} IS NOT NULL THEN 1 END) AS t2_valid
            FROM eligible{where}{group_clause}{order_clause}
            """,
            filter_params,
        ).fetchall()
        global_warnings = list(_dataset_warnings(connection, selected_filters))
        latest_source = connection.execute(
            "SELECT source_sha256 FROM ingest_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        source_sha256 = latest_source[0] if latest_source else None

    rows: list[ComparisonRow] = []
    for record in records:
        groups = {dimension.value: str(record[_DIMENSION_COLUMNS[dimension]]) for dimension in dimensions}
        t1 = _period_value(record["t1_total"], record["t1_observed"], record["t1_valid"])
        t2 = _period_value(record["t2_total"], record["t2_observed"], record["t2_valid"])
        row_warnings: list[str] = []
        if t1.observed_rows == 0:
            row_warnings.append("T1 no tiene observaciones para este grupo.")
        elif t1.valid_rows == 0:
            row_warnings.append(f"T1 tiene {t1.observed_rows} fila(s), pero ningún valor válido de {metric_label}.")
        elif not t1.coverage_complete:
            row_warnings.append(
                f"T1 es parcial: {t1.valid_rows} de {t1.observed_rows} valores válidos; no se imputaron faltantes."
            )
        if t2.observed_rows == 0:
            row_warnings.append("T2 no tiene observaciones para este grupo.")
        elif t2.valid_rows == 0:
            row_warnings.append(f"T2 tiene {t2.observed_rows} fila(s), pero ningún valor válido de {metric_label}.")
        elif not t2.coverage_complete:
            row_warnings.append(
                f"T2 es parcial: {t2.valid_rows} de {t2.observed_rows} valores válidos; no se imputaron faltantes."
            )

        difference = None
        variation = None
        if t1.total is not None and t2.total is not None:
            difference = t2.total - t1.total
            if t1.total == 0:
                row_warnings.append("La variación porcentual es indefinida porque la base T1 es cero.")
            elif t1.valid_rows and t2.valid_rows:
                if t1.total < 0:
                    row_warnings.append(
                        "La base T1 es negativa: interpreta el porcentaje junto con la diferencia absoluta."
                    )
                with localcontext() as context:
                    context.prec = 28
                    # Equivalent to (T2 / T1 - 1) * 100; this order matches the
                    # independent Decimal reference and avoids binary floats.
                    variation = Decimal(difference) * Decimal(100) / Decimal(t1.total)
        rows.append(
            ComparisonRow(
                groups=groups,
                t1=t1,
                t2=t2,
                difference=difference,
                variation_percent=variation,
                warnings=tuple(row_warnings),
            )
        )

    formula = "Diferencia = T2 - T1; variación (%) = (T2 / T1 - 1) × 100"
    return ComparisonResult(
        metric=selected_metric,
        metric_label=metric_label,
        filters=selected_filters,
        group_by=tuple(item.value for item in dimensions),
        rows=tuple(rows),
        formula=formula,
        source_sha256=source_sha256,
        warnings=tuple(global_warnings),
    )


def rank_regions(
    database: str | Path,
    *,
    metric: Metric | str = Metric.NET_SALES_COP,
    filters: QueryFilters | Mapping[str, object] | None = None,
    focus: RankingFocus = RankingFocus.GREATEST_DECLINE,
    excluded_regions: tuple[str, ...] = (),
) -> RankingResult:
    """Rank regions by the largest negative change among comparable groups."""
    comparison = compare_periods(
        database,
        metric=metric,
        filters=filters,
        group_by=(Dimension.REGION,),
    )
    comparable = sorted(
        (row for row in comparison.rows if row.variation_percent is not None),
        key=lambda row: row.variation_percent,
    )
    # Keep unavailable rows for coverage reporting, after all ranked regions.
    unavailable = (row for row in comparison.rows if row.variation_percent is None)
    comparison = replace(comparison, rows=(*comparable, *unavailable))
    declining = [row for row in comparable if row.variation_percent < 0]
    if not comparable:
        leaders: tuple[ComparisonRow, ...] = ()
        no_decline = False
    elif not declining:
        leaders = ()
        no_decline = True
    else:
        selected = declining[-1] if focus is RankingFocus.SMALLEST_DECLINE else declining[0]
        leaders = tuple(
            row
            for row in declining
            if row.variation_percent == selected.variation_percent
        ) if focus in {RankingFocus.GREATEST_DECLINE, RankingFocus.SMALLEST_DECLINE} else ()
        no_decline = False
    return RankingResult(
        comparison=comparison,
        leaders=leaders,
        no_region_declined=no_decline,
        insufficient_comparable_regions=not comparable,
        focus=focus,
        excluded_regions=excluded_regions,
    )
