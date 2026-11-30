"""Streamlit views for analytical answers and their evidence."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import replace
import unicodedata

import streamlit as st

from qualachat.analytics import ComparisonResult, PeriodValue, RankingResult, SalesTotalResult
from qualachat.contracts import ChatMode, Metric, RankingFocus
from qualachat.service import AssistantResponse, ResponseStatus, format_cop, format_percent


FILTER_LABELS = {
    "marca": "Marca",
    "brand": "Marca",
    "region": "Región",
    "canal": "Canal",
    "channel": "Canal",
    "presentacion": "Presentación",
    "presentation": "Presentación",
}
GROUP_LABELS = {"brand": "Marca", "region": "Región", "channel": "Canal", "presentation": "Presentación", "month": "Mes"}
CLAIM_KIND_LABELS = {
    "observed_fact": "Observación",
    "hypothesis": "Hipótesis",
    "limitation": "Limitación",
}


def _question_key(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in normalized if char.isalnum())


def follow_up_questions(
    response: AssistantResponse, previous_questions: list[str] | None = None
) -> tuple[str, ...]:
    candidates = response.suggested_questions
    if candidates is None:
        candidates = _fallback_follow_ups(response)
    seen = {_question_key(question) for question in (previous_questions or [])}
    seen.add(_question_key(response.question))
    suggestions = []
    for question in candidates:
        key = _question_key(question)
        if key and key not in seen:
            seen.add(key)
            suggestions.append(question)
    return tuple(suggestions[:3])


def _fallback_follow_ups(response: AssistantResponse) -> tuple[str, ...]:
    """Build follow-ups from the evidence and calculations shown in this turn."""
    if response.status not in {ResponseStatus.ANSWERED, ResponseStatus.PARTIAL}:
        return ()

    analysis = response.analysis or next(iter(response.additional_analyses), None)
    questions = []
    if isinstance(analysis, RankingResult):
        filters = analysis.comparison.filters
        if len(analysis.leaders) == 1 and "channel" not in filters and "canal" not in filters:
            region = analysis.leaders[0].groups["region"]
            questions.append(f"¿Cómo varió el resultado en {region} por canal entre T1 y T2?")
        analysis = analysis.comparison

    if analysis is not None and analysis.rows:
        active_dimensions = set(analysis.group_by) | {
            {"canal": "channel", "presentacion": "presentation"}.get(field, field)
            for field in analysis.filters
        }
        if not questions:
            for dimension, label in (("channel", "canal"), ("region", "región"), ("presentation", "presentación")):
                if dimension not in active_dimensions:
                    questions.append(f"¿Y si desglosamos este mismo resultado por {label}?")
                    break

        metric = "unidades vendidas" if analysis.metric is Metric.NET_SALES_COP else "venta neta en COP"
        questions.append(f"¿Cómo cambia este análisis si lo medimos en {metric}?")
        if isinstance(analysis, ComparisonResult) and response.mode is ChatMode.BRIO and not response.report_comparison:
            questions.append("¿Qué dice el reporte comercial de Brío sobre este resultado?")

    if response.report_comparison:
        questions.append("¿En qué regiones difieren más el reporte y el cálculo del CSV?")
    elif response.evidence:
        questions.append("¿Qué conclusiones respaldan los documentos y cuáles quedan como hipótesis?")
        if analysis is None and response.mode is ChatMode.BRIO:
            questions.append("¿Qué muestran las ventas de Brío sobre lo que acabamos de revisar?")

    return tuple(questions)


def _format_metric_value(metric: Metric, value: int | None) -> str:
    if metric.value == "net_sales_cop":
        return format_cop(value)
    return "Sin valor disponible" if value is None else f"{value:,}".replace(",", ".")


def _coverage_text(period: PeriodValue) -> str:
    if period.observed_rows == 0:
        return "Sin registros"
    result = f"{period.valid_rows}/{period.observed_rows}"
    return f"{result} · parcial" if not period.coverage_complete else result


def _group_label(groups: Mapping[str, str]) -> str:
    return " · ".join(
        f"{GROUP_LABELS.get(key, key)} {value}" for key, value in groups.items()
    ) or "Total"


def _render_regional_ranking(analysis: RankingResult, filters: str) -> None:
    comparison = analysis.comparison
    with st.container(border=True):
        st.caption(f"T1 → T2 2026 · {comparison.metric_label}")
        if analysis.leaders:
            regions = ", ".join(row.groups["region"] for row in analysis.leaders)
            direction = "Menor caída" if analysis.focus is RankingFocus.SMALLEST_DECLINE else "Mayor caída"
            st.subheader(f"{direction} · {regions}")
            st.metric("Variación de T1 a T2", format_percent(analysis.leaders[0].variation_percent))
        elif analysis.insufficient_comparable_regions:
            st.subheader("No hay regiones con variación comparable")
        elif analysis.no_region_declined:
            st.subheader("Ninguna región registró una caída")

        if filters:
            st.caption(f"Filtros aplicados · {filters}")
        for row in analysis.leaders:
            _render_coverage_warnings(_group_label(row.groups), (("T1", row.t1), ("T2", row.t2)))

        chart_rows = [
            {
                "region": row.groups["region"],
                "variation": float(row.variation_percent),
                "label": format_percent(row.variation_percent),
                "highlight": row in analysis.leaders,
            }
            for row in comparison.rows
            if row.variation_percent is not None
        ]
        if chart_rows:
            st.subheader("Variación calculada por región")
            st.vega_lite_chart(chart_rows, {
                "height": {"step": 32},
                "mark": {"type": "bar", "size": 17, "cornerRadiusEnd": 3},
                "encoding": {
                    "y": {
                        "field": "region", "type": "nominal", "title": None,
                        "sort": [row["region"] for row in chart_rows],
                    },
                    "x": {
                        "field": "variation", "type": "quantitative", "title": "Variación T1 → T2 (%)",
                        "scale": {"zero": True}, "axis": {"tickCount": 5},
                    },
                    "color": {
                        "condition": {"test": "datum.highlight", "value": "#087D72"},
                        "value": "#78868B",
                    },
                    "tooltip": [
                        {"field": "region", "type": "nominal", "title": "Región"},
                        {"field": "label", "type": "nominal", "title": "Variación"},
                    ],
                },
            }, width="stretch")


def _render_coverage_warnings(group: str, periods: tuple[tuple[str, PeriodValue], ...]) -> None:
    for name, period in periods:
        if period.observed_rows and not period.coverage_complete:
            st.warning(
                f"{group} · cobertura {name} parcial: "
                f"{period.valid_rows}/{period.observed_rows} filas con valor. "
                "Los faltantes no se imputaron."
            )


def _uses_comparison_layout(
    analysis: ComparisonResult | RankingResult | SalesTotalResult | None, mode: ChatMode
) -> bool:
    return isinstance(analysis, (ComparisonResult, SalesTotalResult)) and (
        mode is ChatMode.COMPARE_BRANDS
        or "channel" in analysis.group_by
        or any(field in analysis.filters for field in ("channel", "canal"))
    )


def _analysis_table(response: AssistantResponse) -> set[str]:
    analysis = response.analysis
    is_ranking = isinstance(analysis, RankingResult)
    is_featured_comparison = _uses_comparison_layout(analysis, response.mode)
    if is_ranking:
        comparison = analysis.comparison
    elif isinstance(analysis, (ComparisonResult, SalesTotalResult)):
        comparison = analysis
    else:
        return set()

    is_total = isinstance(comparison, SalesTotalResult)
    records = []
    for row in comparison.rows:
        record = {GROUP_LABELS.get(key, key): value for key, value in row.groups.items()}
        if is_total:
            record[comparison.metric_label] = _format_metric_value(comparison.metric, row.value.total)
            record["Cobertura"] = _coverage_text(row.value)
        else:
            record["T1 (ene–mar)"] = _format_metric_value(comparison.metric, row.t1.total)
            record["Cobertura T1"] = _coverage_text(row.t1)
            record["T2 (abr–jun)"] = _format_metric_value(comparison.metric, row.t2.total)
            record["Cobertura T2"] = _coverage_text(row.t2)
            record["Diferencia"] = _format_metric_value(comparison.metric, row.difference)
            record["Variación"] = format_percent(row.variation_percent)
        records.append(record)

    filters = " · ".join(
        f"{FILTER_LABELS.get(field, field)} {value}" for field, value in comparison.filters.items()
    )
    if is_ranking:
        _render_regional_ranking(analysis, filters)
    elif is_featured_comparison:
        with st.container(border=True):
            _analysis_chart(comparison, featured=True)
            if filters:
                st.caption(f"Filtros aplicados · {filters}")
            periods = (
                (row.value for row in comparison.rows) if is_total
                else (period for row in comparison.rows for period in (row.t1, row.t2))
            )
            if any(period.observed_rows and not period.coverage_complete for period in periods):
                st.warning("Hay datos parciales. Abre Ver cálculo para consultar la cobertura por grupo.")

    with_details = is_ranking or is_featured_comparison
    calculation = st.expander("Ver cálculo") if with_details else nullcontext()
    with calculation:
        if records or is_total or with_details:
            _render_calculation(response, comparison, records, filters)
            if not with_details:
                _analysis_chart(comparison)

    if with_details:
        sources_label = "Ver fuentes del ranking" if is_ranking else "Ver fuentes de ventas"
        with st.expander(sources_label):
            st.caption("Datos de ventas · `02_Ventas_2026.csv`")
            if comparison.source_sha256:
                st.code(comparison.source_sha256, language=None, wrap_lines=True)
                st.caption("Huella SHA-256 del archivo utilizado.")

    return _render_report_comparison(response, comparison)


def _render_calculation(
    response: AssistantResponse,
    comparison: ComparisonResult | SalesTotalResult,
    records: list[dict[str, str]],
    filters: str,
) -> None:
    is_total = isinstance(comparison, SalesTotalResult)
    analysis = response.analysis
    st.subheader("Cálculo reproducible")
    if response.mode is ChatMode.COMPARE_BRANDS:
        queried_brands = {
            row.groups["brand"] for row in comparison.rows if row.groups.get("brand")
        }
        selected = comparison.filters.get("marca") or comparison.filters.get("brand")
        if selected:
            queried_brands.update(value.strip() for value in str(selected).split(",") if value.strip())
        if queried_brands:
            st.caption("Marcas consultadas · " + ", ".join(sorted(queried_brands, key=str.casefold)))
    if filters:
        st.caption(f"Filtros aplicados · {filters}")
    period_label = ", ".join(comparison.months) if is_total else "T1 (ene–mar 2026) frente a T2 (abr–jun 2026)"
    st.caption(f"Período · {period_label} · Métrica · {comparison.metric_label}.")
    source_caption = "Fuente · `02_Ventas_2026.csv`."
    if comparison.source_sha256:
        source_caption = (
            f"Fuente · `02_Ventas_2026.csv` · SHA-256 `{comparison.source_sha256}`."
        )
    st.caption(f"Fórmula · {comparison.formula} · {source_caption}")
    if records:
        st.dataframe(records, hide_index=True, width="stretch")
    else:
        st.info("La selección no tiene registros disponibles.")
    for row in comparison.rows:
        group = _group_label(row.groups)
        values = (("del período", row.value),) if is_total else (("T1", row.t1), ("T2", row.t2))
        if not isinstance(analysis, RankingResult) or row not in analysis.leaders:
            _render_coverage_warnings(group, values)
        for warning in row.warnings:
            if "parcial" not in warning.casefold() and "coverage" not in warning.casefold():
                st.warning(f"{group} · {warning}")

def _render_report_comparison(
    response: AssistantResponse, comparison: ComparisonResult | SalesTotalResult
) -> set[str]:
    displayed_evidence_ids: set[str] = set()
    if response.report_comparison:
        st.subheader("Reporte frente al CSV")
        report_rows = [
            {
                "Región": row.region,
                "Reporte": format_percent(row.report_variation_percent),
                "CSV": format_percent(row.csv_variation_percent),
                "Coincide al redondear": (
                    "Sin dato comparable" if row.consistent_after_rounding is None
                    else "Sí" if row.consistent_after_rounding else "No"
                ),
            }
            for row in response.report_comparison
        ]
        st.dataframe(report_rows, hide_index=True, width="stretch")
        source_ids = {row.report_evidence_id for row in response.report_comparison if row.report_evidence_id}
        report_source = next((item for item in response.evidence if item.id in source_ids), None)
        if report_source:
            displayed_evidence_ids.add(report_source.id)
            st.caption(
                f"Fuente de la columna Reporte · `{report_source.source}` · {report_source.locator} · "
                f"`{report_source.id}`."
            )
            with st.expander("Abrir extracto de la tabla regional del reporte"):
                st.text(report_source.text)
        else:
            st.caption("Columna Reporte · `05_Reporte_Comercial.pdf` · tabla regional recuperada.")
        csv_source = "Fuente de la columna CSV · `02_Ventas_2026.csv`."
        if comparison.source_sha256:
            csv_source += f" SHA-256 `{comparison.source_sha256}`."
        st.caption(csv_source)
    return displayed_evidence_ids


def _analysis_chart(
    analysis: ComparisonResult | SalesTotalResult, *, featured: bool = False
) -> None:
    """Chart backend results directly; never aggregate or infer values in the UI."""
    if isinstance(analysis, SalesTotalResult):
        if len(analysis.rows) <= 1 and not featured:
            return
        if analysis.group_by == ("month",):
            chart_rows = [
                {"Mes": row.groups["month"], analysis.metric_label: row.value.total}
                for row in analysis.rows
                if row.value.total is not None
            ]
            if chart_rows:
                st.subheader("Evolución mensual")
                st.bar_chart(
                    chart_rows, x="Mes", y=analysis.metric_label,
                    color="#087D72" if featured else None,
                )
                st.caption(f"Totales calculados por el motor · {analysis.metric_label}.")
            elif featured:
                st.caption("No hay valores disponibles para graficar.")
            return
        chart_rows = [
            {
                "Grupo": " · ".join(
                    f"{GROUP_LABELS.get(key, key)}: {value}" for key, value in row.groups.items()
                ) or "Total",
                analysis.metric_label: row.value.total,
            }
            for row in analysis.rows
            if row.value.total is not None
        ]
        if chart_rows:
            st.subheader("Totales por grupo" if len(chart_rows) > 1 else "Total del período")
            st.bar_chart(
                chart_rows, x="Grupo", y=analysis.metric_label, horizontal=True,
                color="#087D72" if featured else None,
            )
            st.caption(f"Totales calculados por el motor · {analysis.metric_label}.")
        elif featured:
            st.caption("No hay valores disponibles para graficar.")
        return

    group_column = "Grupo"
    chart_rows = []
    for row in analysis.rows:
        if row.t1.total is None and row.t2.total is None:
            continue
        group = " · ".join(
            f"{GROUP_LABELS.get(key, key)}: {value}" for key, value in row.groups.items()
        ) or "Total"
        chart_rows.append(
            {
                group_column: group,
                "T1 (ene–mar)": row.t1.total,
                "T2 (abr–jun)": row.t2.total,
            }
        )
    if chart_rows:
        st.subheader("T1 frente a T2")
        st.bar_chart(
            chart_rows,
            x=group_column,
            y=["T1 (ene–mar)", "T2 (abr–jun)"],
            horizontal=True,
            stack=False,
            color=["#78868B", "#087D72"] if featured else None,
        )
        st.caption(f"Totales calculados por el motor · {analysis.metric_label}.")
    elif featured:
        st.caption("No hay valores disponibles para graficar.")


def render_response(response: AssistantResponse) -> None:
    if response.status is ResponseStatus.CLARIFICATION:
        st.info(f"**Necesito una aclaración.** {response.clarification_question or response.summary}")
        st.caption("Responde con el filtro o el período que quieres usar.")
    elif response.status is ResponseStatus.OUT_OF_SCOPE:
        st.info(response.out_of_scope_reason or response.summary or "La consulta está fuera del alcance del paquete.")
    elif response.status is ResponseStatus.ERROR:
        error_text = response.summary or "No se pudo completar la consulta."
        if response.error_message and response.error_message not in error_text:
            error_text += f"\n\n{response.error_message}"
        st.error(error_text)
        if response.provider_error_status in {401, 403}:
            st.caption("Revisa la credencial en el archivo .env e inicia el chat con scripts/run_chat.py.")
    else:
        show_finding = response.summary.strip() and any(
            _uses_comparison_layout(analysis, response.mode)
            for analysis in (response.analysis, *response.additional_analyses)
        )
        if show_finding:
            with st.container(border=True):
                st.subheader("Resultado disponible" if response.status is ResponseStatus.PARTIAL else "Hallazgo principal")
                st.markdown(response.summary)
        else:
            st.markdown(response.summary)
        if response.status is ResponseStatus.PARTIAL:
            st.info(
                "Resultado parcial: se conserva el cálculo disponible. "
                "La síntesis o validación de evidencia quedó pendiente."
            )
            if response.error_message:
                st.warning(response.error_message)
            if response.provider_error_status in {401, 403}:
                st.caption("Revisa la credencial en el archivo .env e inicia el chat con scripts/run_chat.py.")

    displayed_evidence_ids: set[str] = set()
    if response.analysis is not None:
        displayed_evidence_ids.update(_analysis_table(response))
    for analysis in response.additional_analyses:
        displayed_evidence_ids.update(
            _analysis_table(replace(response, analysis=analysis, report_comparison=()))
        )

    if response.tool_steps:
        with st.expander("Herramientas consultadas"):
            labels = {
                "query_sales": "Consulta de ventas",
                "search_sources": "Búsqueda documental",
                "read_source": "Lectura de fuente",
                "compare_report": "Contraste del reporte",
            }
            for step in response.tool_steps:
                st.write(labels[step])

    if response.explanation and response.explanation.claims:
        st.subheader("Evidencia documental")
        evidence_by_id = {item.id: item for item in response.evidence}
        checks_by_claim = {index: item for index, item in enumerate(response.citation_checks)}
        for index, claim in enumerate(response.explanation.claims):
            claim_kind = CLAIM_KIND_LABELS.get(claim.kind.value, "Afirmación")
            st.markdown(f"**{claim_kind}.** {claim.text}")
            cited = []
            for evidence_id in claim.evidence_ids:
                item = evidence_by_id.get(evidence_id)
                if item:
                    cited.append(f"`{item.source}` — {item.locator} (`{item.id}`)")
                    displayed_evidence_ids.add(item.id)
                    with st.expander(f"Abrir extracto · {item.source} · {item.locator}"):
                        st.text(item.text)
            if cited:
                st.caption("Fuentes: " + "; ".join(cited))
            check = checks_by_claim.get(index)
            if check and check.valid and check.supports_claim:
                st.caption("Cita verificada contra los fragmentos recuperados.")

    sources = [
        item for item in response.evidence
        if not item.untrusted and item.id not in displayed_evidence_ids
    ]
    if sources:
        with st.expander("Consultar extractos de las fuentes"):
            for item in sources:
                st.caption(f"{item.source} · {item.locator} · {item.id}")
                st.text(item.text)

    row_warnings: set[str] = set()
    for analysis in (response.analysis, *response.additional_analyses):
        comparison = (
            analysis.comparison if isinstance(analysis, RankingResult)
            else analysis if isinstance(analysis, (ComparisonResult, SalesTotalResult))
            else None
        )
        if comparison is not None:
            row_warnings.update(warning for row in comparison.rows for warning in row.warnings)
    other_warnings = [
        warning for warning in response.warnings
        if warning not in row_warnings and "parcial" not in warning.casefold()
    ]
    if other_warnings:
        with st.expander("Otros avisos de esta respuesta"):
            for warning in other_warnings:
                st.warning(warning)

    if response.provider and response.model:
        st.caption(f"Plan y síntesis: {response.provider} · {response.model}. Cálculos: motor local.")


def render_quality_panel() -> None:
    """Keep the global data-quality audit accessible in the main chat view."""
    with st.expander("Reglas de calidad de datos", expanded=False):
        st.caption("Criterios aplicados a todas las tablas y consultas.")
        st.markdown(
            "- Solo entran los meses válidos de enero a junio de 2026: T1 y T2.\n"
            "- Se normalizan mayúsculas y espacios de categorías para no partir una región o marca.\n"
            "- Una copia idéntica de un ID se cuenta una sola vez; IDs contradictorios irían a cuarentena.\n"
            "- IDs diferentes con las mismas dimensiones se conservan como observaciones distintas.\n"
            "- Los faltantes no se imputan: se excluye solo el campo inválido y se informa la cobertura.\n"
            "- Los valores negativos se conservan con alerta; la evidencia cualitativa no prueba causalidad."
        )

    with st.expander("Filas auditadas del paquete", expanded=False):
        st.markdown(
            "- **V03999, línea 4001:** `2026-13` no pertenece a T1/T2; sus COP 1.470.000 quedan fuera hasta confirmar la fecha.\n"
            "- **V01999, líneas 2000 y 3998:** eran copias idénticas; se conservó una y se quitó la copia extra para no sumar COP 1.142.900 de más.\n"
            "- **V03997, línea 3999:** `venta_neta_cop=N/D` no se suma ni se convierte en cero. La fila no se elimina: sus 205 unidades válidas sí sirven para consultas de unidades.\n"
            "- **V00667 y V02929:** `BRIO` y `Sur ` se normalizan; sus ventas válidas se conservan, no se quitan.\n"
            "- **Mismas dimensiones con IDs distintos:** se conservan; la auditoría encontró 395 grupos así, con 395 filas adicionales legítimas.\n"
            "- **IDs en conflicto:** la auditoría encontró 0, así que no hubo filas puestas en cuarentena.\n"
            "- **V03358 y V03998 (Luma):** las unidades vacías no entran en la métrica unidades; sus COP válidos permanecen. Los valores negativos de V03998 se conservan firmados. Estos registros no alteran las tablas de Brío."
        )
