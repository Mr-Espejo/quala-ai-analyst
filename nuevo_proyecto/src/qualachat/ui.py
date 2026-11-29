"""Streamlit views for analytical answers and their evidence."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from dataclasses import replace

import streamlit as st

from qualachat.analytics import ComparisonResult, RankingResult
from qualachat.contracts import ChatMode
from qualachat.service import AssistantResponse, ResponseStatus, format_cop, format_percent


FILTER_LABELS = {"marca": "Marca", "region": "Región", "canal": "Canal", "presentacion": "Presentación"}
GROUP_LABELS = {"brand": "Marca", "region": "Región", "channel": "Canal", "presentation": "Presentación"}


def _analysis_table(response: AssistantResponse) -> None:
    analysis = response.analysis
    if isinstance(analysis, RankingResult):
        comparison = analysis.comparison
    elif isinstance(analysis, ComparisonResult):
        comparison = analysis
    else:
        return

    records = []
    for row in comparison.rows:
        record = {GROUP_LABELS.get(key, key): value for key, value in row.groups.items()}
        if comparison.metric.value == "net_sales_cop":
            record.update({"T1 (ene–mar)": format_cop(row.t1.total), "T2 (abr–jun)": format_cop(row.t2.total)})
            record["Diferencia"] = format_cop(row.difference)
        else:
            record.update({"T1 (ene–mar)": row.t1.total, "T2 (abr–jun)": row.t2.total})
            record["Diferencia"] = row.difference
        record["Variación"] = format_percent(row.variation_percent)
        if response.mode is ChatMode.COMPARE_BRANDS:
            record["Cobertura T1"] = f"{row.t1.valid_rows}/{row.t1.observed_rows}"
            record["Cobertura T2"] = f"{row.t2.valid_rows}/{row.t2.observed_rows}"
        records.append(record)

    if records:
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
        filters = " · ".join(
            f"{FILTER_LABELS.get(field, field)} {value}" for field, value in comparison.filters.items()
        )
        if filters:
            st.caption(f"Filtros aplicados · {filters}")
        st.dataframe(records, hide_index=True, width="stretch")
        st.caption(f"Métrica: {comparison.metric_label}. Fórmula: {comparison.formula}.")
        if response.mode is ChatMode.COMPARE_BRANDS and comparison.source_sha256:
            st.caption(
                f"Fuente de las cifras · `02_Ventas_2026.csv` · "
                f"SHA-256 `{comparison.source_sha256}`."
            )
        else:
            st.caption("Fuente de las cifras · `02_Ventas_2026.csv`.")
        _analysis_chart(response.analysis)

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
        source_ids = {row.report_evidence_id for row in response.report_comparison}
        for item in response.evidence:
            if item.id in source_ids:
                st.caption(f"Fuente de la columna Reporte · {item.source} · {item.locator} · {item.id}")
        st.caption("Fuente de la columna CSV · `02_Ventas_2026.csv`.")


def _analysis_chart(analysis: ComparisonResult | RankingResult) -> None:
    """Chart backend results directly; never aggregate or infer values in the UI."""
    comparison = analysis.comparison if isinstance(analysis, RankingResult) else analysis
    if isinstance(analysis, RankingResult):
        chart_rows = [
            {
                "Región": row.groups.get("region", "Sin región"),
                # Match the precision shown in the table; the unrounded result
                # remains available in ComparisonResult for other consumers.
                "Variación (%)": float(
                    row.variation_percent.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                ),
            }
            for row in comparison.rows
            if row.variation_percent is not None
        ]
        if chart_rows:
            st.subheader("Variación calculada por región")
            st.bar_chart(chart_rows, x="Región", y="Variación (%)", horizontal=True)
            st.caption(f"Variación T1 (ene–mar) frente a T2 (abr–jun) · {comparison.metric_label}.")
        return

    group_column = "Grupo"
    chart_rows = []
    for row in comparison.rows:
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
        )
        st.caption(f"Totales calculados por el motor · {comparison.metric_label}.")


def render_response(response: AssistantResponse) -> None:
    if response.status is ResponseStatus.CLARIFICATION:
        st.info(f"**Necesito una aclaración.** {response.clarification_question or response.summary}")
        st.caption("Responde con el filtro o el período que quieres usar.")
    elif response.status is ResponseStatus.OUT_OF_SCOPE:
        st.info(response.out_of_scope_reason or response.summary)
    elif response.status is ResponseStatus.ERROR:
        st.error(response.error_message or response.summary)
        if response.provider_error_status in {401, 403}:
            st.caption("Revisa la credencial en el archivo .env e inicia el chat con scripts/run_chat.py.")
    else:
        st.markdown(response.summary)
        if response.status is ResponseStatus.PARTIAL:
            st.info("Resultado parcial: el cálculo determinista está disponible, pero la explicación documental no se completó.")
            if response.error_message:
                st.warning(response.error_message)
            if response.provider_error_status in {401, 403}:
                st.caption("Revisa la credencial en el archivo .env e inicia el chat con scripts/run_chat.py.")

    if response.analysis is not None:
        _analysis_table(response)
    for analysis in response.additional_analyses:
        _analysis_table(replace(response, analysis=analysis, report_comparison=()))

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

    if response.warnings:
        with st.expander("Advertencias de esta respuesta"):
            for warning in response.warnings:
                st.warning(warning)

    if response.explanation and response.explanation.claims:
        st.subheader("Lectura de los documentos")
        evidence_by_id = {item.id: item for item in response.evidence}
        checks_by_claim = {index: item for index, item in enumerate(response.citation_checks)}
        for index, claim in enumerate(response.explanation.claims):
            st.markdown(f"- **{claim.kind.value.replace('_', ' ').capitalize()}:** {claim.text}")
            cited = []
            for evidence_id in claim.evidence_ids:
                item = evidence_by_id.get(evidence_id)
                if item:
                    cited.append(f"`{item.source}` — {item.locator} (`{item.id}`)")
                    with st.expander(f"Abrir extracto citado · {item.source} · {item.locator}"):
                        st.text(item.text)
            if cited:
                st.caption("Fuentes: " + "; ".join(cited))
            check = checks_by_claim.get(index)
            if check and check.valid and check.supports_claim:
                st.caption("Cita verificada contra los fragmentos recuperados.")

    sources = [item for item in response.evidence if not item.untrusted]
    if sources:
        with st.expander("Consultar extractos de las fuentes"):
            for item in sources:
                st.caption(f"{item.source} · {item.locator} · {item.id}")
                st.text(item.text)

    if response.provider and response.model:
        st.caption(f"Plan y síntesis: {response.provider} · {response.model}. Cálculos: motor local.")


def render_quality_panel(responses: list[AssistantResponse]) -> None:
    """Show audit rules and per-table data actions in the collapsible sidebar."""
    st.header("Reglas y limpieza de datos")
    st.caption("Estas reglas aplican a todas las tablas y consultas.")
    st.markdown(
        "- Solo entran los meses válidos de enero a junio de 2026: T1 y T2.\n"
        "- Se normalizan mayúsculas y espacios de categorías para no partir una región o marca.\n"
        "- Una copia idéntica de un ID se cuenta una sola vez; IDs contradictorios irían a cuarentena.\n"
        "- IDs diferentes con las mismas dimensiones se conservan como observaciones distintas.\n"
        "- Los faltantes no se imputan: se excluye solo el campo inválido y se informa cobertura.\n"
        "- Los valores negativos se conservan con alerta; la evidencia cualitativa no prueba causalidad."
    )

    with st.expander("Qué filas no se agregaron y por qué", expanded=False):
        st.markdown(
            "- **V03999, línea 4001:** `2026-13` no pertenece a T1/T2; sus COP 1.470.000 quedan fuera hasta confirmar la fecha.\n"
            "- **V01999, líneas 2000 y 3998:** eran copias idénticas; se conservó una y se quitó la copia extra para no sumar COP 1.142.900 de más.\n"
            "- **V03997, línea 3999:** `venta_neta_cop=N/D` no se suma ni se convierte en cero. La fila no se elimina: sus 205 unidades válidas sí sirven para consultas de unidades.\n"
            "- **V00667 y V02929:** `BRIO` y `Sur ` se normalizan; sus ventas válidas se conservan, no se quitan.\n"
            "- **Mismas dimensiones con IDs distintos:** se conservan; la auditoría encontró 395 grupos así, con 395 filas adicionales legítimas.\n"
            "- **IDs en conflicto:** la auditoría encontró 0, así que no hubo filas puestas en cuarentena.\n"
            "- **V03358 y V03998 (Luma):** las unidades vacías no entran en la métrica unidades; sus COP válidos permanecen. Los valores negativos de V03998 se conservan firmados. Estos registros no alteran las tablas de Brío."
        )

    table_responses: list[tuple[AssistantResponse, ComparisonResult | None]] = []
    for response in responses:
        if isinstance(response.analysis, RankingResult):
            comparison = response.analysis.comparison
        elif isinstance(response.analysis, ComparisonResult):
            comparison = response.analysis
        else:
            comparison = None
        if comparison is not None or response.report_comparison:
            table_responses.append((response, comparison))

    st.divider()
    st.subheader("Acciones por tabla")
    if not table_responses:
        st.caption("Las acciones aparecerán aquí cuando una consulta genere una tabla.")
        return

    for index, (response, comparison) in enumerate(table_responses):
        title = response.question.strip()
        if len(title) > 54:
            title = title[:51].rstrip() + "…"
        with st.expander(f"Tabla {index + 1}: {title}", expanded=index == len(table_responses) - 1):
            warning_items: list[str] = list(response.warnings)

            if comparison is not None:
                filters = " · ".join(
                    f"{FILTER_LABELS.get(key, key)} {value}" for key, value in comparison.filters.items()
                ) or "sin filtros adicionales"
                groups = ", ".join(GROUP_LABELS.get(group, group) for group in comparison.group_by) or "total"
                st.markdown(
                    f"**Tabla de ventas:** {comparison.metric_label}; T1 frente a T2; "
                    f"agrupación por {groups}; filtros: {filters}."
                )
                st.caption("Acciones: se aplican las reglas de limpieza anteriores antes de sumar; no se imputan faltantes.")
                for row in comparison.rows:
                    group = " · ".join(
                        f"{GROUP_LABELS.get(key, key)}: {value}" for key, value in row.groups.items()
                    ) or "Total"
                    st.caption(
                        f"{group} · cobertura T1 {row.t1.valid_rows}/{row.t1.observed_rows} · "
                        f"T2 {row.t2.valid_rows}/{row.t2.observed_rows} · "
                        f"{'completa' if row.comparable else 'parcial'}"
                    )
                    warning_items.extend(row.warnings)
                warning_items.extend(comparison.warnings)

            if response.report_comparison:
                st.markdown(
                    "**Tabla de contraste:** se alineó la variación reportada con la calculada desde el CSV por región."
                )
                for row in response.report_comparison:
                    st.caption(
                        f"{row.region}: reporte {format_percent(row.report_variation_percent)} · "
                        f"CSV {format_percent(row.csv_variation_percent)} · "
                        f"{'coincide al redondear' if row.consistent_after_rounding else 'difiere'}"
                    )

            for warning in dict.fromkeys(warning_items):
                st.warning(warning)


