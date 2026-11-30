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
    Dimension.BRAND: "marca_key",
    Dimension.MONTH: "mes",
}
_FILTER_COLUMNS = {
    "region": ("region", {"norte": "Norte", "centro": "Centro", "sur": "Sur", "oriente": "Oriente", "occidente": "Occidente"}),
    "channel": ("canal", {"tradicional": "Tradicional", "moderno": "Moderno"}),
    "presentation": ("presentacion", {"individual": "Individual", "familiar": "Familiar"}),
}
_METRIC_COLUMNS = {
    Metric.NET_SALES_COP: ("venta_neta_cop", "Venta neta (COP)"),
    Metric.UNITS: ("unidades", "Unidades"),
}

_BRAND_KEY_SQL = "CASE WHEN lower(trim({alias}.marca)) IN ('brio','brío') THEN 'brio' ELSE lower(trim({alias}.marca)) END"

_BASE_CTES = f"""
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
        {_BRAND_KEY_SQL.format(alias='s')} AS marca_key,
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
    WHERE s.mes IN ('2026-01','2026-02','2026-03','2026-04','2026-05','2026-06')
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
class SalesTotalRow:
    groups: Mapping[str, str]
    value: PeriodValue
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SalesTotalResult:
    metric: Metric
    metric_label: str
    filters: Mapping[str, str]
    group_by: tuple[str, ...]
    rows: tuple[SalesTotalRow, ...]
    months: tuple[str, ...]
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


def _canonical_brand(value: str) -> str:
    trimmed = value.strip()
    return "Brio" if trimmed.casefold() in {"brio", "brío"} else trimmed.title()


def _brand_key(value: str) -> str:
    return "brio" if value.strip().casefold() in {"brio", "brío"} else value.strip().casefold()


def brand_catalog(database: str | Path) -> tuple[str, ...]:
    """Return normalized brand names present in the ingested source data."""
    with closing(sqlite3.connect(database)) as connection:
        sales_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sales'"
        ).fetchone()
        if sales_table is None:
            return ()
        rows = connection.execute(
            "SELECT DISTINCT trim(marca) FROM sales WHERE trim(marca) <> '' ORDER BY lower(trim(marca))"
        ).fetchall()
    return tuple(sorted({_canonical_brand(str(row[0])) for row in rows}, key=str.casefold))


def _brand_lookup(brands: Iterable[str]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for name in brands:
        canonical = _canonical_brand(str(name))
        lookup[canonical.casefold()] = canonical
        lookup[canonical.strip().casefold()] = canonical
        if canonical == "Brio":
            lookup["brío"] = canonical
    return lookup


def _validate_brands(brands: Iterable[str], catalog: Iterable[str]) -> tuple[str, ...]:
    choices = tuple(catalog)
    lookup = _brand_lookup(choices)
    selected: list[str] = []
    for item in brands:
        if not isinstance(item, str) or not item.strip():
            raise QueryValidationError("Cada marca debe ser un nombre no vacío del catálogo.")
        canonical = lookup.get(item.strip().casefold())
        if canonical is None:
            allowed = ", ".join(choices)
            raise QueryValidationError(f"Marca no válida. Valores permitidos del catálogo: {allowed}.")
        if canonical in selected:
            raise QueryValidationError(f"La marca {canonical} está repetida en la selección.")
        selected.append(canonical)
    if not selected:
        raise QueryValidationError("Selecciona al menos una marca del catálogo.")
    return tuple(selected)


def sales_filter_options() -> dict[str, list[str]]:
    """Return the categorical values the sales engine accepts."""
    return {field: list(values.values()) for field, (_, values) in _FILTER_COLUMNS.items()}


def validate_filters(
    filters: QueryFilters | Mapping[str, object] | None,
    *,
    brand_catalog: Iterable[str] = ("Brio",),
) -> dict[str, str]:
    """Canonicalize only catalog brands and whitelisted case, channel, region and presentation values."""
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
    catalog = tuple(brand_catalog)
    brand = candidate.brand
    if brand is not None:
        canonical = _brand_lookup(catalog).get(brand.strip().casefold())
        if canonical is None:
            choices = ", ".join(catalog)
            raise QueryValidationError(f"Filtro brand no válido. Valores permitidos del catálogo: {choices}.")
        clean["marca"] = canonical
    return clean


def _where(filters: Mapping[str, str]) -> tuple[str, list[str]]:
    clauses: list[str] = []
    values: list[str] = []
    for column, value in filters.items():
        if column not in {"region", "canal", "presentacion"}:
            raise QueryValidationError(f"Filtro interno no permitido: {column}")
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
    brands: Iterable[str],
    months: tuple[str, ...] = ALL_VALID_MONTHS,
) -> tuple[int, int, int]:
    brand_keys = tuple(_brand_key(brand) for brand in brands)
    if not brand_keys:
        return 0, 0, 0
    placeholders = ", ".join("?" for _ in brand_keys)
    where, params = _where(filters)
    and_where = _and_where(where)
    month_filter = "mes IN (" + ", ".join("?" for _ in months) + ")"
    brand_where = where + (f" AND marca_key IN ({placeholders})" if where else f" WHERE marca_key IN ({placeholders})")
    duplicates = connection.execute(
        f"""
        WITH id_profiles AS (
            SELECT trim(registro_id) AS registro_id, count(DISTINCT raw_json) AS versions
            FROM sales
            GROUP BY trim(registro_id)
        ), copies AS (
            SELECT trim(s.registro_id) AS registro_id, s.raw_json, count(*) AS copies
            FROM sales AS s
            WHERE {_BRAND_KEY_SQL.format(alias='s')} IN ({placeholders})
              AND s.{month_filter}{and_where}
            GROUP BY trim(s.registro_id), s.raw_json
            HAVING count(*) > 1
        )
        SELECT coalesce(sum(c.copies - 1), 0)
        FROM copies AS c
        JOIN id_profiles AS p ON p.registro_id = c.registro_id
        WHERE p.versions = 1
        """,
        (*brand_keys, *months, *params),
    ).fetchone()[0]
    row = connection.execute(
        _BASE_CTES
        + f"""
        SELECT count(*) FILTER (WHERE {metric_column} IS NULL) AS missing_metric_rows,
               count(*) AS eligible_rows
        FROM eligible{brand_where} AND {month_filter}
        """,
        (*params, *brand_keys, *months),
    ).fetchone()
    missing, rows = row or (0, 0)
    return int(duplicates or 0), int(missing or 0), int(rows or 0)


def _dataset_warnings(
    connection: sqlite3.Connection,
    filters: Mapping[str, str],
    brands: Iterable[str],
    months: tuple[str, ...] = ALL_VALID_MONTHS,
) -> tuple[str, ...]:
    where, params = _where(filters)
    and_where = _and_where(where)
    month_filter = "mes IN (" + ", ".join("?" for _ in months) + ")"
    warnings: list[str] = []
    for brand in brands:
        brand_key = _brand_key(brand)
        brand_label = "Brío" if brand == "Brio" else brand
        brand_predicate = f"{_BRAND_KEY_SQL.format(alias='s')} = ?"
        brand_params = (brand_key,)

        invalid_months = connection.execute(
            f"""
            SELECT count(*) FROM sales AS s
            WHERE {brand_predicate}
              AND s.mes NOT IN ('2026-01','2026-02','2026-03','2026-04','2026-05','2026-06'){and_where}
            """,
            (*brand_params, *params),
        ).fetchone()[0]
        if invalid_months:
            warnings.append(
                f"{brand_label}: se excluyeron {invalid_months} fila(s) con mes inválido fuera de T1/T2; no se asignaron a un trimestre."
            )

        conflicts = connection.execute(
            _BASE_CTES
            + f"""
            SELECT count(*) FROM (
                SELECT c.registro_id
                FROM conflict_ids AS c
                JOIN sales AS s ON trim(s.registro_id) = c.registro_id
                WHERE {brand_predicate} AND s.{month_filter}{and_where}
                GROUP BY c.registro_id
            )
            """,
            (*brand_params, *months, *params),
        ).fetchone()[0]
        if conflicts:
            warnings.append(
                f"{brand_label}: se pusieron en cuarentena {conflicts} ID(s) repetidos con contenido en conflicto."
            )

        duplicates, _, _ = _metric_quality_rows(connection, "venta_neta_cop", filters, (brand,), months)
        if duplicates:
            warnings.append(
                f"{brand_label}: se descartó/descartaron {duplicates} copia(s) exacta(s) de IDs repetidos; no se deduplicaron combinaciones por dimensiones."
            )

        normalized = connection.execute(
            f"""
            SELECT count(*) FROM sales AS s
            WHERE {brand_predicate}
              AND s.{month_filter}
              AND (s.marca <> trim(s.marca) OR ({_BRAND_KEY_SQL.format(alias='s')} = 'brio' AND s.marca <> 'Brio')
                   OR s.region <> trim(s.region) OR s.canal <> trim(s.canal)
                   OR s.presentacion <> trim(s.presentacion)){and_where}
            """,
            (*brand_params, *months, *params),
        ).fetchone()[0]
        if normalized:
            warnings.append(
                f"{brand_label}: se normalizaron espacios o mayúsculas en {normalized} fila(s) para reunir categorías equivalentes."
            )
    return tuple(warnings)


def _sales_scope(connection, filters, brands):
    raw_catalog = tuple(
        _canonical_brand(str(row[0]))
        for row in connection.execute(
            "SELECT DISTINCT trim(marca) FROM sales WHERE trim(marca) <> '' ORDER BY lower(trim(marca))"
        )
    )
    catalog = tuple(sorted(set(raw_catalog), key=str.casefold))
    validated_filters = validate_filters(filters, brand_catalog=catalog or ("Brio",))
    requested_brand = validated_filters.pop("marca", None)
    if brands is None:
        selected_brands = (requested_brand,) if requested_brand is not None else ("Brio",)
    else:
        candidates = (brands,) if isinstance(brands, str) else tuple(brands)
        selected_brands = _validate_brands(candidates, catalog)
        if requested_brand is not None and requested_brand not in selected_brands:
            raise QueryValidationError("El filtro brand debe coincidir con la lista de marcas seleccionada.")
        if requested_brand is not None and len(selected_brands) > 1:
            raise QueryValidationError("Usa el filtro brand o la lista brands, no ambos a la vez.")

    result_filters = dict(validated_filters)
    if brands is not None or requested_brand is not None:
        result_filters["marca"] = ", ".join(selected_brands)
    return catalog, validated_filters, selected_brands, result_filters


def _grouped_sales_scope(validated_filters, selected_brands, dimensions):
    if len(selected_brands) > 1 and Dimension.BRAND not in dimensions:
        dimensions = (*dimensions, Dimension.BRAND)
    where, filter_params = _where(validated_filters)
    brand_keys = tuple(_brand_key(brand) for brand in selected_brands)
    brand_placeholders = ", ".join("?" for _ in brand_keys)
    brand_condition = f"marca_key IN ({brand_placeholders})"
    query_where = where + (f" AND {brand_condition}" if where else f" WHERE {brand_condition}")
    query_params = (*filter_params, *brand_keys)
    grouping_sql = ", ".join(_DIMENSION_COLUMNS[d] for d in dimensions)
    select_groups = f"{grouping_sql}, " if grouping_sql else ""
    group_clause = f" GROUP BY {grouping_sql}" if grouping_sql else ""
    order_clause = f" ORDER BY {grouping_sql}" if grouping_sql else ""
    return dimensions, query_where, query_params, select_groups, group_clause, order_clause


def aggregate_sales(
    database: str | Path,
    *,
    months: Iterable[str],
    metric: Metric | str = Metric.NET_SALES_COP,
    filters: QueryFilters | Mapping[str, object] | None = None,
    group_by: Iterable[Dimension | str] = (),
    brands: Iterable[str] | None = None,
) -> SalesTotalResult:
    """Sum the selected months using the same audited rows as T1/T2."""
    requested_months = tuple(months)
    if (not requested_months or not set(requested_months) <= set(ALL_VALID_MONTHS)
            or len(requested_months) != len(set(requested_months))):
        raise QueryValidationError("Selecciona meses disponibles y sin repeticiones.")
    selected_months = tuple(sorted(requested_months))
    selected_metric = _coerce_metric(metric)
    dimensions = _coerce_grouping(group_by)
    metric_column, metric_label = _METRIC_COLUMNS[selected_metric]

    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        catalog, validated_filters, selected_brands, result_filters = _sales_scope(connection, filters, brands)
        dimensions, query_where, query_params, select_groups, group_clause, order_clause = (
            _grouped_sales_scope(validated_filters, selected_brands, dimensions)
        )
        month_placeholders = ", ".join("?" for _ in selected_months)
        records = connection.execute(
            _BASE_CTES
            + f"""
            SELECT {select_groups}
                   sum({metric_column}) AS total,
                   count(*) AS observed,
                   count({metric_column}) AS valid,
                   count(*) FILTER (WHERE {metric_column} < 0) AS negative
            FROM eligible{query_where} AND mes IN ({month_placeholders}){group_clause}{order_clause}
            """,
            (*query_params, *selected_months),
        ).fetchall()
        warnings = _dataset_warnings(connection, validated_filters, selected_brands, months=selected_months)
        source = connection.execute(
            "SELECT source_sha256 FROM ingest_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()

    rows = []
    for record in records:
        groups = _record_groups(record, dimensions, catalog)
        value = _period_value(record["total"], record["observed"], record["valid"])
        warning_brand = groups.get(Dimension.BRAND.value)
        if warning_brand is None and len(selected_brands) == 1:
            warning_brand = "Brío" if selected_brands[0] == "Brio" else selected_brands[0]
        warning_prefix = f"{warning_brand}: " if warning_brand else ""
        row_warnings = _period_warnings("La selección", value, record["negative"], metric_label, prefix=warning_prefix)
        rows.append(SalesTotalRow(groups=groups, value=value, warnings=tuple(row_warnings)))
    if not any(row.value.observed_rows for row in rows):
        warnings += ("No hay registros para los meses y filtros seleccionados.",)

    return SalesTotalResult(
        metric=selected_metric,
        metric_label=metric_label,
        filters=result_filters,
        group_by=tuple(item.value for item in dimensions),
        rows=tuple(rows),
        months=selected_months,
        formula="Suma de valores válidos en los meses seleccionados",
        source_sha256=source[0] if source else None,
        warnings=warnings,
    )


def _record_groups(record, dimensions, catalog):
    canonical_by_key = {_brand_key(brand): brand for brand in catalog}
    canonical_by_key.setdefault("brio", "Brio")
    groups = {}
    for dimension in dimensions:
        value = str(record[_DIMENSION_COLUMNS[dimension]])
        groups[dimension.value] = canonical_by_key.get(value, value) if dimension is Dimension.BRAND else value
    return groups


def _period_warnings(label, value, negatives, metric_label, *, prefix=""):
    warnings = []
    if value.observed_rows == 0:
        warnings.append(f"{label} no tiene observaciones para este grupo.")
    elif value.valid_rows == 0:
        warnings.append(f"{label} tiene {value.observed_rows} fila(s), pero ningún valor válido de {metric_label}.")
    elif not value.coverage_complete:
        warnings.append(
            f"{label} es parcial: {value.valid_rows} de {value.observed_rows} valores válidos; no se imputaron faltantes."
        )
    if negatives:
        warnings.append(
            f"{prefix}{label} conserva {negatives} movimiento(s) negativo(s) de {metric_label} con su signo original."
        )
    return warnings


def compare_periods(
    database: str | Path,
    *,
    metric: Metric | str = Metric.NET_SALES_COP,
    filters: QueryFilters | Mapping[str, object] | None = None,
    group_by: Iterable[Dimension | str] = (),
    brands: Iterable[str] | None = None,
) -> ComparisonResult:
    """Compare T1 and T2 totals with row-level metric coverage and quality notes.

    Exact duplicate IDs retain the earliest source line. Conflicting ID groups
    are excluded. Category whitespace is trimmed, Brio casing is normalized,
    only the six 2026 month values in T1/T2 are included, and unknown metrics
    are never imputed. All other same-dimension records remain independent rows.
    """
    selected_metric = _coerce_metric(metric)
    dimensions = _coerce_grouping(group_by)
    if Dimension.MONTH in dimensions:
        raise QueryValidationError("La agrupación mensual requiere una agregación por meses.")
    metric_column, metric_label = _METRIC_COLUMNS[selected_metric]

    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        scope = _sales_scope(connection, filters, brands)
        catalog, validated_filters, selected_brands, result_filters = scope
        dimensions, query_where, query_params, select_groups, group_clause, order_clause = (
            _grouped_sales_scope(validated_filters, selected_brands, dimensions)
        )
        records = connection.execute(
            _BASE_CTES
            + f"""
            SELECT {select_groups}
                sum(CASE WHEN mes IN ('2026-01','2026-02','2026-03') THEN {metric_column} END) AS t1_total,
                count(CASE WHEN mes IN ('2026-01','2026-02','2026-03') THEN 1 END) AS t1_observed,
                count(CASE WHEN mes IN ('2026-01','2026-02','2026-03') AND {metric_column} IS NOT NULL THEN 1 END) AS t1_valid,
                count(CASE WHEN mes IN ('2026-01','2026-02','2026-03') AND {metric_column} < 0 THEN 1 END) AS t1_negative,
                sum(CASE WHEN mes IN ('2026-04','2026-05','2026-06') THEN {metric_column} END) AS t2_total,
                count(CASE WHEN mes IN ('2026-04','2026-05','2026-06') THEN 1 END) AS t2_observed,
                count(CASE WHEN mes IN ('2026-04','2026-05','2026-06') AND {metric_column} IS NOT NULL THEN 1 END) AS t2_valid,
                count(CASE WHEN mes IN ('2026-04','2026-05','2026-06') AND {metric_column} < 0 THEN 1 END) AS t2_negative
            FROM eligible{query_where}{group_clause}{order_clause}
            """,
            query_params,
        ).fetchall()
        global_warnings = list(_dataset_warnings(connection, validated_filters, selected_brands))
        latest_source = connection.execute(
            "SELECT source_sha256 FROM ingest_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        source_sha256 = latest_source[0] if latest_source else None

    rows: list[ComparisonRow] = []
    for record in records:
        groups = _record_groups(record, dimensions, catalog)
        t1 = _period_value(record["t1_total"], record["t1_observed"], record["t1_valid"])
        t2 = _period_value(record["t2_total"], record["t2_observed"], record["t2_valid"])
        row_warnings: list[str] = []
        warning_brand = groups.get(Dimension.BRAND.value)
        if warning_brand is None and len(selected_brands) == 1:
            warning_brand = "Brío" if selected_brands[0] == "Brio" else selected_brands[0]
        warning_prefix = f"{warning_brand}: " if warning_brand else ""
        row_warnings.extend(_period_warnings("T1", t1, record["t1_negative"], metric_label, prefix=warning_prefix))
        row_warnings.extend(_period_warnings("T2", t2, record["t2_negative"], metric_label, prefix=warning_prefix))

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
        filters=result_filters,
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
