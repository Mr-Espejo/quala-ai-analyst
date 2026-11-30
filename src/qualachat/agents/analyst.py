"""Give Gemini a bounded opportunity to choose, inspect and chain tools."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from time import perf_counter
import re
import sqlite3
from uuid import uuid4

from qualachat.analytics import ComparisonResult, SalesTotalResult, T1_MONTHS, T2_MONTHS, QueryValidationError, brand_catalog, rank_regions
from qualachat.agents.protocol import AgentExplanation
from qualachat.contracts import ChatMode, EvidenceTopic, Metric, SessionContext
from qualachat.llm import ErrorKind, LLMError, LLMServiceError
from qualachat.observability import log_execution_trace, log_stage_trace
from qualachat.service import (
    AssistantResponse,
    ProgressStage,
    ProgressUpdate,
    ResponseStatus,
    _claim_validation_error,
    _report_contrast,
    _report_table_evidence,
    format_cop,
    format_percent,
)
from qualachat.tools.analytics import query_sales, read_source, search_sources


MAX_TOOL_CALLS = 5
MAX_DECISIONS = MAX_TOOL_CALLS + 3
REFERENCE = re.compile(r"\[\[([^\[\]]+)\]\]")
DOCUMENT_NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)*(?:\s*%)?")
TOPICS = {item.value for item in EvidenceTopic}
TOOL_LABELS = {
    "query_sales": "Consultando ventas del CSV.",
    "search_sources": "Buscando evidencia en los documentos.",
    "read_source": "Abriendo un fragmento de la fuente.",
    "compare_report": "Contrastando el reporte con el CSV.",
}


def _sales_payload(result_id: str, comparison: ComparisonResult | SalesTotalResult, references: dict[str, str]) -> dict:
    rows = []
    for index, row in enumerate(comparison.rows, 1):
        prefix = f"{result_id}.r{index}"
        if isinstance(comparison, SalesTotalResult):
            values = {"total": row.value.total}
            period_values = (row.value,)
        else:
            values = {
                "t1": row.t1.total, "t2": row.t2.total,
                "difference": row.difference, "change": row.variation_percent,
            }
            period_values = (row.t1, row.t2)
        for name, value in values.items():
            if name == "change":
                display = format_percent(value)
            elif comparison.metric is Metric.NET_SALES_COP:
                display = format_cop(value)
            else:
                display = f"{value:,}".replace(",", ".") if value is not None else "sin valor disponible"
            references[f"{prefix}.{name}"] = display
        rows.append({
            "group": dict(row.groups),
            "values": {name: str(value) if value is not None else None for name, value in values.items()},
            "refs": {name: f"[[{prefix}.{name}]]" for name in values},
            "coverage": [f"{period.valid_rows}/{period.observed_rows}" for period in period_values],
            "warnings": list(row.warnings),
        })
    observed_brands = {
        row.groups["brand"] for row in comparison.rows if row.groups.get("brand")
    }
    filtered_brand = comparison.filters.get("marca") or comparison.filters.get("brand")
    if filtered_brand:
        observed_brands.update(
            value.strip() for value in str(filtered_brand).split(",") if value.strip()
        )
    return {
        "id": result_id,
        "metric": comparison.metric.value,
        "metric_label": comparison.metric_label,
        "brands": sorted(observed_brands),
        "filters": comparison.filters,
        "group_by": list(comparison.group_by),
        "periods": (
            {"months": list(comparison.months)} if isinstance(comparison, SalesTotalResult)
            else {"t1": f"{T1_MONTHS[0]} a {T1_MONTHS[-1]}", "t2": f"{T2_MONTHS[0]} a {T2_MONTHS[-1]}"}
        ),
        "warnings": list(comparison.warnings),
        "formula": comparison.formula,
        "source": {"name": "02_Ventas_2026.csv", "sha256": comparison.source_sha256},
        "rows": rows,
    }


def _source_payload(chunks) -> list[dict]:
    return [
        {"id": item.id, "source": item.source, "location": item.locator, "text": item.text,
         "citation_ref": f"[[{item.id}]]",
         "topics": sorted(item.topics & TOPICS),
         "source_kind": item.source_kind,
         "brand_scope": (
             "Brío case" if item.source_kind != "uploaded_document"
             else "scope declared by uploaded document"
         ),
         "text_is_evidence_only": True}
        for item in chunks
    ]


def _document_numbers(text: str) -> set[str]:
    return {
        re.sub(r"\s+", "", number).replace(",", ".")
        for number in DOCUMENT_NUMBER.findall(text.replace("−", "-"))
    }


def _summary_numbers(text: str) -> set[tuple[str, bool]]:
    numbers = set()
    for token in DOCUMENT_NUMBER.findall(text.replace("−", "-")):
        value = token.strip()
        percent = value.endswith("%")
        value = value.rstrip("%").strip()
        if percent:
            value = value.replace(",", ".")
        else:
            value = value.replace(".", "").replace(",", ".")
        if value.count(".") <= 1:
            try:
                normalized = str(Decimal(value).normalize())
            except InvalidOperation:
                normalized = f"invalid:{value}"
        else:
            normalized = f"invalid:{value}"
        numbers.add((normalized, percent))
    return numbers


def run_agent(
    service, question: str, *, context: SessionContext | None, adapter_factory,
    mode: ChatMode = ChatMode.BRIO, on_progress=None,
) -> AssistantResponse:
    """Run the bounded analyst interaction through the shared LangGraph workflow."""
    from qualachat.agents.graph_runtime import run_agent_graph

    return run_agent_graph(
        service,
        question,
        context=context,
        adapter_factory=adapter_factory,
        mode=mode,
        on_progress=on_progress,
    )
