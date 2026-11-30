#!/usr/bin/env python3
"""Auditoría independiente del CSV y referencia comercial para Brío.

Solo usa la biblioteca estándar para no depender del motor de la aplicación.
Ejemplo (desde la carpeta de trabajo del proyecto):
    python auditoria/auditar_ventas.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any


EXPECTED_FIELDS = [
    "registro_id", "mes", "marca", "region", "canal", "punto_venta_id",
    "presentacion", "unidades", "venta_neta_cop",
]
DIMENSION_FIELDS = ["mes", "marca", "region", "canal", "punto_venta_id", "presentacion"]
REGIONS = ["Norte", "Centro", "Sur", "Oriente", "Occidente"]
PERIOD_MONTHS = {
    "T1": {"2026-01", "2026-02", "2026-03"},
    "T2": {"2026-04", "2026-05", "2026-06"},
}
VALID_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def norm(value: str) -> str:
    return value.strip()


def canonical_brand(value: str) -> str:
    value = norm(value).casefold()
    return "Brio" if value in {"brio", "brío"} else value.title()


def int_value(value: str) -> int | None:
    value = value.strip()
    if not re.fullmatch(r"[+-]?\d+", value):
        return None
    return int(value)


def fmt_cop(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def fmt_pct(value: Decimal | None) -> str:
    return "indefinida" if value is None else f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}%"


def variation(t1: int, t2: int) -> Decimal | None:
    if t1 == 0:
        return None
    return Decimal(t2 - t1) * Decimal(100) / Decimal(t1)


def read_data(path: Path) -> tuple[list[str], list[dict[str, str]], str]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames or []
        rows = []
        for line, item in enumerate(reader, start=2):
            row = {key: (item.get(key) or "") for key in fields}
            row["__source_line"] = str(line)
            rows.append(row)
    return fields, rows, digest


def id_groups(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[row.get("registro_id", "")].append(row)
    return {key: vals for key, vals in grouped.items() if len(vals) > 1}


def same_source_record(a: dict[str, str], b: dict[str, str], fields: list[str]) -> bool:
    return all(a.get(field, "") == b.get(field, "") for field in fields)


def issues_for_row(row: dict[str, str]) -> list[str]:
    issues: list[str] = []
    month = norm(row["mes"])
    if not VALID_MONTH_RE.fullmatch(month):
        issues.append("mes_fuera_de_formato_o_rango")
    if row["marca"] != norm(row["marca"]):
        issues.append("espacios_marca")
    if canonical_brand(row["marca"]) == "Brio" and norm(row["marca"]) != "Brio":
        issues.append("casing_marca_brio")
    if row["region"] != norm(row["region"]):
        issues.append("espacios_region")
    if row["canal"] != norm(row["canal"]):
        issues.append("espacios_canal")
    for field in ("unidades", "venta_neta_cop"):
        parsed = int_value(row[field])
        if not row[field].strip():
            issues.append(f"{field}_faltante")
        elif parsed is None:
            issues.append(f"{field}_no_entero")
        elif parsed < 0:
            issues.append(f"{field}_negativo")
    return issues


def deduplicated_rows(rows: list[dict[str, str]], fields: list[str]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Keep the first exact copy of an ID; quarantine all conflicting ID groups."""
    groups = id_groups(rows)
    rejected_lines: set[str] = set()
    duplicate_copy_lines: set[str] = set()
    for grouped in groups.values():
        if all(same_source_record(grouped[0], row, fields) for row in grouped[1:]):
            duplicate_copy_lines.update(row["__source_line"] for row in grouped[1:])
        else:
            rejected_lines.update(row["__source_line"] for row in grouped)
    keep = [row for row in rows if row["__source_line"] not in duplicate_copy_lines | rejected_lines]
    return keep, [r for r in rows if r["__source_line"] in duplicate_copy_lines | rejected_lines]


def normalized_row(row: dict[str, str]) -> dict[str, str]:
    result = {key: norm(value) for key, value in row.items()}
    result["marca"] = canonical_brand(row["marca"])
    return result


def period_for(month: str) -> str | None:
    month = norm(month)
    for period, months in PERIOD_MONTHS.items():
        if month in months:
            return period
    return None


def aggregate(rows: list[dict[str, str]], metric: str = "venta_neta_cop", group_by: tuple[str, ...] = ("region",), *,
              normalize: bool = True, dedup_ids: bool = True, invalid_13_as_june: bool = False,
              dedup_dimensions: bool = False, strict_brand_case: bool = False,
              preserve_region_whitespace: bool = False, missing_as_zero: bool = False) -> tuple[dict[tuple[str, ...], dict[str, Any]], dict[str, int]]:
    """Aggregate raw source rows under explicit scenario switches."""
    clean, rejected = deduplicated_rows(rows, EXPECTED_FIELDS) if dedup_ids else (rows, [])
    quality = Counter()
    if rejected:
        quality["deduplicated_or_quarantined_id_rows"] = len(rejected)

    result: dict[tuple[str, ...], dict[str, Any]] = defaultdict(
        lambda: {"T1": 0, "T2": 0, "rows_T1": 0, "rows_T2": 0, "valid_T1": 0, "valid_T2": 0}
    )
    seen_dims: set[tuple[str, ...]] = set()
    for source in clean:
        row = normalized_row(source) if normalize else dict(source)
        if strict_brand_case and source["marca"] != "Brio":
            continue
        if canonical_brand(source["marca"]) != "Brio" if normalize else row["marca"] != "Brio":
            continue

        if invalid_13_as_june and norm(source["mes"]) == "2026-13":
            row["mes"] = "2026-06"
        month = norm(row["mes"])
        period = period_for(month)
        if period is None:
            continue

        region = source["region"] if preserve_region_whitespace else row["region"]
        row["region"] = region

        if dedup_dimensions:
            dimension_key = tuple(row[key] for key in DIMENSION_FIELDS)
            if dimension_key in seen_dims:
                continue
            seen_dims.add(dimension_key)

        key = tuple(row[name] for name in group_by)
        result[key][f"rows_{period}"] += 1
        amount = int_value(source[metric])
        if amount is None:
            quality[f"{metric}_missing_or_invalid"] += 1
            if missing_as_zero:
                quality[f"{metric}_imputed_zero"] += 1
            continue
        quality[f"{metric}_rows_included"] += 1
        result[key][period] += amount
        result[key][f"valid_{period}"] += 1
    return dict(result), dict(quality)


def reference_table(agg: dict[tuple[str, ...], dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for key, vals in agg.items():
        t1, t2 = vals["T1"], vals["T2"]
        pct = variation(t1, t2)
        out.append({
            "region": key[0], "T1": t1, "T2": t2, "difference": t2 - t1,
            "percent": None if pct is None else str(pct), "rank_value": pct,
            "rows_T1": vals["rows_T1"], "rows_T2": vals["rows_T2"],
            "valid_T1": vals["valid_T1"], "valid_T2": vals["valid_T2"],
        })
    return out


def rank_description(rows: list[dict[str, Any]]) -> str:
    valid = [r for r in rows if r["rank_value"] is not None]
    falling = [r for r in valid if r["rank_value"] < 0]
    if not falling:
        return "Sin regiones con caída porcentual."
    minimum = min(r["rank_value"] for r in falling)
    winners = [r["region"] for r in falling if r["rank_value"] == minimum]
    return ", ".join(winners) + f" ({fmt_pct(minimum)})"


def run_audit(input_path: Path, output_dir: Path) -> dict[str, Any]:
    fields, rows, digest = read_data(input_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    missing_fields = [field for field in EXPECTED_FIELDS if field not in fields]

    duplicates = id_groups(rows)
    exact_duplicate_ids = []
    conflict_ids = []
    for identifier, grouped in duplicates.items():
        exact = all(same_source_record(grouped[0], row, fields) for row in grouped[1:])
        (exact_duplicate_ids if exact else conflict_ids).append({
            "registro_id": identifier,
            "source_lines": [int(row["__source_line"]) for row in grouped],
            "exact_copy": exact,
            "records": [{k: v for k, v in r.items() if not k.startswith("__")} for r in grouped],
        })

    column_profile = {}
    for field in fields:
        values = [row.get(field, "") for row in rows]
        column_profile[field] = {
            "empty": sum(not value.strip() for value in values),
            "distinct_raw": len(set(values)),
        }
        if field in {"mes", "marca", "region", "canal", "presentacion"}:
            column_profile[field]["values"] = dict(sorted(Counter(values).items()))

    malformed_months = [row for row in rows if not VALID_MONTH_RE.fullmatch(norm(row["mes"]))]
    numeric_anomalies = []
    flagged_rows = []
    id_issue_by_line: dict[str, str] = {}
    for grouped in duplicates.values():
        exact = all(same_source_record(grouped[0], row, fields) for row in grouped[1:])
        code = "registro_id_repetido_copia_exacta" if exact else "registro_id_repetido_conflicto"
        for row in grouped:
            id_issue_by_line[row["__source_line"]] = code
    for row in rows:
        flags = issues_for_row(row)
        if row["__source_line"] in id_issue_by_line:
            flags.append(id_issue_by_line[row["__source_line"]])
        for metric in ("unidades", "venta_neta_cop"):
            parsed = int_value(row[metric])
            if not row[metric].strip() or parsed is None or parsed < 0:
                numeric_anomalies.append({
                    "source_line": int(row["__source_line"]), "registro_id": row["registro_id"],
                    "marca_raw": row["marca"], "region_raw": row["region"], "mes_raw": row["mes"],
                    "field": metric, "value": row[metric],
                    "kind": "missing" if not row[metric].strip() else "non_integer" if parsed is None else "negative",
                })
        if flags:
            flagged_rows.append((row, flags))

    # Distinct IDs sharing the declared observational dimensions are not
    # discarded: the context explicitly allows repeated observations here.
    unique_id_rows, _ = deduplicated_rows(rows, fields)
    dim_groups: dict[tuple[str, ...], list[dict[str, str]]] = defaultdict(list)
    for row in unique_id_rows:
        normalized = normalized_row(row)
        key = tuple(normalized[field] for field in DIMENSION_FIELDS)
        dim_groups[key].append(row)
    repeated_dimension_groups = [group for group in dim_groups.values() if len(group) > 1]
    repeated_dimension_extras = sum(len(group) - 1 for group in repeated_dimension_groups)

    baseline_agg, baseline_quality = aggregate(rows)
    regional = reference_table(baseline_agg)
    regional.sort(key=lambda row: (row["rank_value"] is None, row["rank_value"] if row["rank_value"] is not None else Decimal(0)))

    channel_agg, _ = aggregate(rows, group_by=("region", "canal"))
    channel_rows = []
    for (region, channel), vals in sorted(channel_agg.items()):
        pct = variation(vals["T1"], vals["T2"])
        channel_rows.append({"region": region, "canal": channel, "T1": vals["T1"], "T2": vals["T2"],
                             "difference": vals["T2"] - vals["T1"], "percent": None if pct is None else str(pct),
                             "rows_T1": vals["rows_T1"], "rows_T2": vals["rows_T2"],
                             "valid_T1": vals["valid_T1"], "valid_T2": vals["valid_T2"]})
    presentation_agg, _ = aggregate(rows, group_by=("presentacion",))
    presentation_rows = []
    for (presentation,), vals in sorted(presentation_agg.items()):
        pct = variation(vals["T1"], vals["T2"])
        presentation_rows.append({"presentacion": presentation, "T1": vals["T1"], "T2": vals["T2"],
                                  "difference": vals["T2"] - vals["T1"], "percent": None if pct is None else str(pct),
                                  "rows_T1": vals["rows_T1"], "rows_T2": vals["rows_T2"],
                                  "valid_T1": vals["valid_T1"], "valid_T2": vals["valid_T2"]})

    scenarios = {}
    scenario_configs = {
        "baseline_normalized_dedup_exact_id": {},
        "keep_repeated_id_copy": {"dedup_ids": False},
        "do_not_normalize_case_or_space": {"normalize": False},
        "force_invalid_2026_13_to_june": {"invalid_13_as_june": True},
        "incorrectly_deduplicate_on_business_dimensions": {"dedup_dimensions": True},
        "strict_brand_case_and_untrimmed_region": {"strict_brand_case": True, "preserve_region_whitespace": True},
        "impute_missing_cop_as_zero": {"missing_as_zero": True},
    }
    for name, config in scenario_configs.items():
        scenario_agg, quality = aggregate(rows, **config)
        table = reference_table(scenario_agg)
        scenarios[name] = {"ranking": rank_description(table), "regions": table, "quality": quality}

    anomaly_output = output_dir / "filas_con_alertas.csv"
    with anomaly_output.open("w", encoding="utf-8-sig", newline="") as dest:
        writer = csv.DictWriter(dest, fieldnames=["source_line", "issue_codes", *fields])
        writer.writeheader()
        for row, flags in flagged_rows:
            writer.writerow({"source_line": row["__source_line"], "issue_codes": "|".join(flags),
                             **{k: row[k] for k in fields}})

    # Human-readable, version-controlled reference data for later acceptance tests.
    reference = {
        "source_file": input_path.name,
        "source_sha256": digest,
        "generated_by": Path(__file__).name,
        "rules": {
            "brand": "Trim whitespace and compare case-insensitively; Brio/BRIO normalize to Brio.",
            "periods": {"T1": sorted(PERIOD_MONTHS["T1"]), "T2": sorted(PERIOD_MONTHS["T2"])},
            "duplicate_ids": "Keep one copy of an exactly repeated registro_id; quarantine a conflicting ID group.",
            "dimensions": "Do not deduplicate repeated (month, brand, region, channel, store, presentation) combinations when IDs differ.",
            "invalid_month": "Exclude rows outside a valid 2026-01..2026-06 month from T1/T2.",
            "invalid_metric": "Exclude only that value from the metric sum and report incomplete metric coverage; do not impute.",
            "negative_metric": "Preserve numeric negative postings as recorded and flag them pending business clarification.",
            "currency": "COP integer; percentage uses totals: (T2/T1 - 1) * 100.",
        },
        "regional_sales": regional,
        "ranking": rank_description(regional),
        "quality": baseline_quality,
        "channel_breakdown": channel_rows,
        "presentation_breakdown": presentation_rows,
        "sensitivity_scenarios": scenarios,
    }
    (output_dir / "referencia_brio.json").write_text(json.dumps(reference, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    data = {
        "input": input_path,
        "rows": rows,
        "fields": fields,
        "missing_fields": missing_fields,
        "digest": digest,
        "duplicates": duplicates,
        "exact_duplicate_ids": exact_duplicate_ids,
        "conflict_ids": conflict_ids,
        "column_profile": column_profile,
        "malformed_months": malformed_months,
        "numeric_anomalies": numeric_anomalies,
        "flagged_rows": flagged_rows,
        "repeated_dimension_groups": repeated_dimension_groups,
        "repeated_dimension_extras": repeated_dimension_extras,
        "regional": regional,
        "channel_rows": channel_rows,
        "presentation_rows": presentation_rows,
        "baseline_quality": baseline_quality,
        "scenarios": scenarios,
        "reference": reference,
        "anomaly_output": anomaly_output,
    }
    (output_dir / "perfil_completo.json").write_text(
        json.dumps({
            "source_file": input_path.name, "sha256": digest, "row_count": len(rows), "fields": fields,
            "missing_fields": missing_fields, "column_profile": column_profile,
            "duplicate_ids": exact_duplicate_ids, "conflicting_ids": conflict_ids,
            "malformed_months": [{k: r[k] for k in fields} | {"source_line": int(r["__source_line"])} for r in malformed_months],
            "numeric_anomalies": numeric_anomalies,
            "repeated_dimension_groups": len(repeated_dimension_groups),
            "repeated_dimension_extra_rows": repeated_dimension_extras,
            "reference": reference,
        }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    write_report(data, output_dir / "informe_auditoria.md")
    return data


def write_report(data: dict[str, Any], report_path: Path) -> None:
    fields = data["fields"]
    rows = data["rows"]
    profile = data["column_profile"]
    project_dir = Path(__file__).resolve().parents[1]
    try:
        displayed_source = data["input"].relative_to(project_dir).as_posix()
    except ValueError:
        displayed_source = str(data["input"])
    lines = [
        "# Auditoría independiente de ventas y referencia de Brío", "",
        "## Alcance y reproducción", "",
        f"Fuente: `{displayed_source}`; filas de datos: **{len(rows):,}**; SHA-256: `{data['digest']}`.",
        "La referencia se calcula con Python estándar (`csv`, `decimal`), sin llamar al futuro motor. "
        "Cada fila conserva su número físico de origen; el detalle de anomalías está en `filas_con_alertas.csv`.", "",
        "Comando desde la raíz del repositorio: `python auditoria/auditar_ventas.py` (usa por defecto `data/sources/02_Ventas_2026.csv`; acepta `--csv RUTA`).", "",
        "## Esquema y cobertura", "",
        f"Campos recibidos: `{', '.join(fields)}`. Esquema esperado coincide: **{not data['missing_fields'] and fields == EXPECTED_FIELDS}**.",
        "", "| Campo | Faltantes | Valores únicos | Observaciones |", "|---|---:|---:|---|"
    ]
    for field in fields:
        p = profile[field]
        extra = ""
        if "values" in p:
            extra = "; ".join(f"`{key or '(vacío)'}`={value}" for key, value in p["values"].items())
        lines.append(f"| `{field}` | {p['empty']} | {p['distinct_raw']} | {extra} |")

    lines += [
        "", "Períodos observados (`mes`): 2026-01 a 2026-06, más `2026-13` (fuera de calendario). "
        "El conteo por mes aparece en la tabla de valores de `mes`.",
        f"Hay **{len(data['repeated_dimension_groups'])}** grupos de registros que comparten mes, marca, región, canal, punto de venta y presentación "
        f"con IDs distintos (**{data['repeated_dimension_extras']}** filas por encima de una fila por grupo). "
        "El contexto permite varias observaciones en la misma combinación; no se deduplican por dimensiones.",
        "", "## IDs, duplicados y calidad", "",
        f"- `registro_id` repetidos: **{len(data['duplicates'])}** ID; copia exacta: **{len(data['exact_duplicate_ids'])}**; conflicto entre filas: **{len(data['conflict_ids'])}**.",
        f"- Filas con algún indicador de calidad: **{len(data['flagged_rows'])}**. Números faltantes/no enteros/negativos: **{len(data['numeric_anomalies'])}** campo-fila.",
        f"- Mes fuera de formato/rango: **{len(data['malformed_months'])}**.",
    ]
    for item in data["exact_duplicate_ids"] + data["conflict_ids"]:
        lines.append(f"- ID `{item['registro_id']}` en líneas {item['source_lines']}: " +
                     ("la repetición es idéntica campo por campo; se conserva una copia." if item["exact_copy"] else "conflicto; requiere cuarentena y conciliación."))
    for anomaly in data["numeric_anomalies"]:
        lines.append(f"- Línea {anomaly['source_line']}, `{anomaly['registro_id']}` ({anomaly['marca_raw']}, {anomaly['region_raw']}, {anomaly['mes_raw']}): "
                     f"`{anomaly['field']}={anomaly['value'] or '(vacío)'}` ({anomaly['kind']}).")
    for row, flags in data["flagged_rows"]:
        if any(flag in {"espacios_region", "espacios_canal", "casing_marca_brio", "mes_fuera_de_formato_o_rango"} for flag in flags):
            lines.append(f"- Línea {row['__source_line']}, `{row['registro_id']}`: `{row['marca']}` / `{row['region']}` / `{row['canal']}` / `{row['mes']}`; {', '.join(flags)}.")

    lines += [
        "", "### Filas anómalas con efecto en Brío", "",
        "| Línea / ID | Dato | Regla propuesta | Consecuencia |", "|---|---|---|---|",
        "| 668 / `V00667` | marca `BRIO`, T1 Norte, 1.229.300 COP | Normalizar marca sin distinguir mayúsculas. | Si se exige coincidencia literal `Brio`, se pierde una venta válida de T1. |",
        "| 2000 y 3998 / `V01999` | mismo ID y mismos 9 campos; 2026-04 Norte Tradicional Familiar, 1.142.900 COP | Contar una sola vez como copia repetida. | Contarlo dos veces infla T2; no cambia la región ganadora en esta muestra, sí el total de Norte. |",
        "| 2930 / `V02929` | región `Sur ` con espacio final; 1.046.800 COP | Recortar espacios de categorías. | La coincidencia literal divide Sur y omite el registro. |",
        "| 3999 / `V03997` | mayo Sur, `venta_neta_cop=N/D`, unidades 205 | No imputar; excluir de COP y marcar cobertura incompleta; mantener unidades válidas. | La suma COP no puede incluir un importe desconocido. |",
        "| 4001 / `V03999` | `mes=2026-13`, Centro, 1.470.000 COP | Excluir de T1/T2 hasta confirmar la fecha. | No hay base para asignarlo a junio u otro mes. |",
        "| 4000 / `V03998` | Luma, Centro, -90 unidades y -1.000.000 COP | Mantener el valor numérico con alerta mientras no haya regla de notas crédito/devoluciones. | No afecta el agregado filtrado a Brío; su semántica de negocio está sin confirmar. |",
        "| 3359 / `V03358` | Luma, junio, unidades vacías; COP=935.000 | COP sigue disponible; unidades quedan sin valor y con cobertura incompleta. | No afecta venta neta de Brío. |",
    ]

    lines += ["", "## Referencia independiente: Brío, venta neta COP", "",
              "Filtros: marca Brío (normalización de casing y espacios), meses válidos enero–junio 2026, T1 y T2; se retiene una sola copia del ID idéntico; combinaciones de dimensiones con IDs distintos se conservan. `N/D` no se imputa.",
              "Variación = `(T2 / T1 - 1) × 100`; diferencia = `T2 - T1`. COP es entero. La suma es parcial en los segmentos que contienen el `N/D`; las columnas de filas muestran valores válidos / filas observadas.",
              "", "| Región | T1 COP | T2 COP | Diferencia COP | Variación | COP T1 válidas/filas | COP T2 válidas/filas |", "|---|---:|---:|---:|---:|---:|---:|"]
    for region in data["regional"]:
        lines.append(f"| {region['region']} | {fmt_cop(region['T1'])} | {fmt_cop(region['T2'])} | {fmt_cop(region['difference'])} | {fmt_pct(region['rank_value'])} | {region['valid_T1']}/{region['rows_T1']} | {region['valid_T2']}/{region['rows_T2']} |")
    lines.append("")
    lines.append(f"**Mayor caída porcentual:** {rank_description(data['regional'])}.")
    lines.append(f"Cobertura de importes válidos Brío en T1/T2 (con reglas de referencia): {data['baseline_quality'].get('venta_neta_cop_rows_included', 0)} filas incluidas; {data['baseline_quality'].get('venta_neta_cop_missing_or_invalid', 0)} valores de venta neta inválidos/excluidos.")

    lines += ["", "## Desglose por región y canal", "",
              "| Región | Canal | T1 COP | T2 COP | Diferencia | Variación | COP T2 válidas/filas |", "|---|---|---:|---:|---:|---:|---:|"]
    for record in data["channel_rows"]:
        pct = None if record["percent"] is None else Decimal(record["percent"])
        lines.append(f"| {record['region']} | {record['canal']} | {fmt_cop(record['T1'])} | {fmt_cop(record['T2'])} | {fmt_cop(record['difference'])} | {fmt_pct(pct)} | {record['valid_T2']}/{record['rows_T2']} |")
    lines += ["", "## Desglose por presentación", "",
              "| Presentación | T1 COP | T2 COP | Diferencia | Variación | COP T2 válidas/filas |", "|---|---:|---:|---:|---:|---:|"]
    for record in data["presentation_rows"]:
        pct = None if record["percent"] is None else Decimal(record["percent"])
        lines.append(f"| {record['presentacion']} | {fmt_cop(record['T1'])} | {fmt_cop(record['T2'])} | {fmt_cop(record['difference'])} | {fmt_pct(pct)} | {record['valid_T2']}/{record['rows_T2']} |")

    baseline_regions = {r["region"]: r for r in data["scenarios"]["baseline_normalized_dedup_exact_id"]["regions"]}
    baseline_t1 = sum(r["T1"] for r in baseline_regions.values())
    baseline_t2 = sum(r["T2"] for r in baseline_regions.values())

    def signed_cop(amount: int) -> str:
        prefix = "+" if amount > 0 else ""
        return prefix + fmt_cop(amount)

    lines += ["", "## Sensibilidad de decisiones de tratamiento", "",
              "Escenarios alternativos sirven para mostrar materialidad; no son reglas aprobadas. El de deduplicación dimensional está expresamente marcado como incorrecto por el diccionario. El cambio regional compara cada escenario con la referencia propuesta.",
              "", "| Escenario | Región con mayor caída | Cambio de totales vs. referencia |", "|---|---|---|"]
    explanations = {
        "baseline_normalized_dedup_exact_id": "Referencia propuesta.",
        "keep_repeated_id_copy": "Cuenta ambas copias idénticas de V01999.",
        "do_not_normalize_case_or_space": "Pierde BRIO y Sur con espacio; categorías quedarían fragmentadas.",
        "force_invalid_2026_13_to_june": "Asigna sin evidencia el registro de mes inválido a T2.",
        "incorrectly_deduplicate_on_business_dimensions": "Descarta observaciones distintas de la misma combinación.",
        "strict_brand_case_and_untrimmed_region": "Filtro literal de marca y espacio de región.",
        "impute_missing_cop_as_zero": "Convierte N/D a COP 0; la suma no cambia porque 0 no aporta importe, pero el valor imputado no está respaldado.",
    }
    for name, scenario in data["scenarios"].items():
        current = {r["region"]: r for r in scenario["regions"]}
        current_t1 = sum(r["T1"] for r in current.values())
        current_t2 = sum(r["T2"] for r in current.values())
        changes = []
        for region in sorted(set(baseline_regions) | set(current)):
            before = baseline_regions.get(region, {"T1": 0, "T2": 0})
            after = current.get(region, {"T1": 0, "T2": 0})
            delta1, delta2 = after["T1"] - before["T1"], after["T2"] - before["T2"]
            if delta1 or delta2:
                changes.append(f"{region}: T1 {signed_cop(delta1)}, T2 {signed_cop(delta2)}")
        changes.append(f"Total: T1 {signed_cop(current_t1 - baseline_t1)}, T2 {signed_cop(current_t2 - baseline_t2)}")
        lines.append(f"| `{name}` | {scenario['ranking']} | {explanations[name]} {'; '.join(changes)} |")

    lines += ["", "## Decisión de calidad recomendada", "",
              "1. Normalizar espacios periféricos de categorías y canonizar Brio/BRIO a Brio; conservar en el reporte los valores fuente y filas de origen.",
              "2. Tratar el ID como clave de fila: eliminar una repetición solo cuando `registro_id` y todos los campos fuente sean idénticos. Si el mismo ID difiere en algún campo, poner ese grupo en cuarentena y exigir conciliación.",
              "3. No deduplicar por dimensiones comerciales: el contexto admite múltiples observaciones en una misma combinación.",
              "4. Aceptar solo meses válidos en el período solicitado; `2026-13` queda fuera hasta confirmar el dato.",
              "5. No imputar `N/D` o vacíos. Excluir únicamente el valor faltante de la métrica y reportar cobertura incompleta; conservar otros campos válidos de la fila.",
              "6. Preservar números negativos como están y marcarlos hasta aclarar si representan devoluciones o ajustes. No afectan la referencia de Brío porque el negativo observado pertenece a Luma.",
              "", "## Limitaciones", "",
              "No hay metadatos sobre devoluciones, notas crédito ni una política de imputación; el CSV por sí solo no permite inferirlos. La referencia es descriptiva y no prueba causalidad. La fila `N/D` está en Sur, canal Tradicional y presentación Individual: cada total T2 excluye ese importe y muestra cobertura COP de 78/79 en Sur, 39/40 en Sur-Tradicional y 77/78 en Individual.",
              ""]
    report_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    default_input = Path(__file__).resolve().parents[1] / "data" / "sources" / "02_Ventas_2026.csv"
    default_output = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", "--input", dest="input", type=Path, default=default_input)
    parser.add_argument("--output-dir", type=Path, default=default_output)
    args = parser.parse_args()
    result = run_audit(args.input.resolve(), args.output_dir.resolve())
    print(f"Fuente: {args.input.resolve()} ({len(result['rows'])} filas; SHA-256 {result['digest']})")
    print(f"IDs duplicados exactos: {len(result['exact_duplicate_ids'])}; conflictos: {len(result['conflict_ids'])}; alertas métricas: {len(result['numeric_anomalies'])}")
    print("Referencia regional Brío (COP):")
    for row in result["regional"]:
        print(f"  {row['region']}: T1={fmt_cop(row['T1'])}; T2={fmt_cop(row['T2'])}; diff={fmt_cop(row['difference'])}; %={fmt_pct(row['rank_value'])}")
    print(f"Mayor caída: {rank_description(result['regional'])}")
    print(f"Archivos generados: {args.output_dir.resolve() / 'informe_auditoria.md'}, {args.output_dir.resolve() / 'referencia_brio.json'}, {result['anomaly_output']}")


if __name__ == "__main__":
    main()
