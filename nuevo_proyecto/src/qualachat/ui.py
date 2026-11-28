"""Streamlit views for analytical answers and their evidence."""

from __future__ import annotations

import streamlit as st

from qualachat.analytics import ComparisonResult, RankingResult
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
        record["Cobertura T1"] = f"{row.t1.valid_rows}/{row.t1.observed_rows}"
        record["Cobertura T2"] = f"{row.t2.valid_rows}/{row.t2.observed_rows}"
        record["Comparable completo"] = "Sí" if row.comparable else "No"
        records.append(record)

    if records:
        st.subheader("Cálculo reproducible")
        filters = " · ".join(
            f"{FILTER_LABELS.get(field, field)} {value}" for field, value in comparison.filters.items()
        )
        if filters:
            st.caption(f"Filtros aplicados · {filters}")
        st.dataframe(records, hide_index=True, width="stretch")
        st.caption(f"Métrica: {comparison.metric_label}. Fórmula: {comparison.formula}.")
        st.caption("Fuente de las cifras · `02_Ventas_2026.csv`. Cobertura = valores utilizables / registros elegibles.")
        for row in comparison.rows:
            if row.warnings:
                group = " · ".join(row.groups.values())
                st.warning(" ".join(filter(None, (group, *row.warnings))))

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

    if response.analysis is not None:
        _analysis_table(response)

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
            if cited:
                st.caption("Fuentes: " + "; ".join(cited))
            check = checks_by_claim.get(index)
            if check and check.valid and check.supports_claim:
                st.caption("Cita verificada contra los fragmentos recuperados.")

    if response.warnings:
        with st.expander("Advertencias y cobertura"):
            for warning in response.warnings:
                st.warning(warning)

    sources = [item for item in response.evidence if not item.untrusted]
    if sources:
        with st.expander("Consultar extractos de las fuentes"):
            for item in sources:
                st.caption(f"{item.source} · {item.locator} · {item.id}")
                st.text(item.text)

    if response.provider and response.model:
        st.caption(f"Plan y síntesis: {response.provider} · {response.model}. Cálculos: motor local.")


