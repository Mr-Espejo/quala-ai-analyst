"""Give Gemini a bounded opportunity to choose, inspect and chain tools."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from time import perf_counter
import re
import sqlite3
from uuid import uuid4

from qualachat.analytics import ComparisonResult, QueryValidationError, rank_regions
from qualachat.agents.protocol import AgentExplanation
from qualachat.contracts import EvidenceTopic, Metric, SessionContext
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


def _sales_payload(result_id: str, comparison: ComparisonResult, references: dict[str, str]) -> dict:
    rows = []
    for index, row in enumerate(comparison.rows, 1):
        prefix = f"{result_id}.r{index}"
        values = {
            "t1": row.t1.total, "t2": row.t2.total,
            "difference": row.difference, "change": row.variation_percent,
        }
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
            "coverage": [f"{row.t1.valid_rows}/{row.t1.observed_rows}", f"{row.t2.valid_rows}/{row.t2.observed_rows}"],
        })
    return {"id": result_id, "metric": comparison.metric.value, "filters": comparison.filters, "rows": rows}


def _source_payload(chunks) -> list[dict]:
    return [
        {"id": item.id, "source": item.source, "location": item.locator, "text": item.text,
         "citation_ref": f"[[{item.id}]]",
         "topics": sorted(item.topics & TOPICS)}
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
        normalized = str(Decimal(value).normalize()) if value.count(".") <= 1 else f"invalid:{value}"
        numbers.add((normalized, percent))
    return numbers


def run_agent(
    service, question: str, *, context: SessionContext | None, adapter_factory, on_progress=None,
) -> AssistantResponse:
    question = question.strip()
    started = perf_counter()
    execution_id = uuid4().hex
    observations = []
    results = {}
    evidence = {}
    references = {}
    numeric_references = {}
    tool_steps = []
    report = ()
    adapter = None
    earlier = context.recent_analysis if context else []
    displayed = None

    def respond(
        status, summary, *, claims=None, citation_checks=(), error=None, code=None, error_kind=None,
    ):
        selected_ids = displayed if displayed is not None else list(results)
        comparisons = [results[item] for item in selected_ids]
        warnings = tuple(dict.fromkeys(
            warning
            for result in comparisons
            for warning in (*result.warnings, *(w for row in result.rows for w in row.warnings))
        ))
        next_context = context
        if status is ResponseStatus.ANSWERED:
            # Keep recent user-visible results and parameters in this browser session.
            sales_history = [
                {**item["result"], "rows": item["result"]["rows"][:10]}
                for item in observations if isinstance(item.get("result"), dict)
                and "rows" in item["result"]
            ]
            next_context = SessionContext(
                last_question=question[:1000],
                recent_analysis=[*earlier, {
                    "question": question[:1000], "summary": summary[:1500], "sales": sales_history[-3:],
                }][-3:],
            )
        response = AssistantResponse(
            status=status, question=question, summary=summary,
            analysis=comparisons[0] if comparisons else None,
            additional_analyses=tuple(comparisons[1:]),
            tool_steps=tuple(tool_steps), report_comparison=report,
            evidence=tuple(evidence.values()), explanation=claims, citation_checks=citation_checks,
            warnings=warnings, context=next_context,
            clarification_question=summary if status is ResponseStatus.CLARIFICATION else None,
            out_of_scope_reason=summary if status is ResponseStatus.OUT_OF_SCOPE else None,
            error_message=error, provider_error_status=code,
            provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
            execution_id=execution_id,
            duration_ms=round((perf_counter() - started) * 1000),
            completed_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        operation_names = {
            "query_sales": "compare_periods",
            "search_sources": "search_documents",
            "read_source": "search_documents",
            "compare_report": "compare_report",
        }
        operations = tuple(dict.fromkeys(
            operation_names[step] for step in tool_steps if step in operation_names
        ))
        try:
            log_execution_trace(
                execution_id=execution_id,
                provider=response.provider,
                model=response.model,
                duration_ms=response.duration_ms,
                result=status.value,
                error_kind=getattr(error_kind, "value", error_kind),
                error_status=code,
                operation=operations or None,
                evidence_refs=tuple(evidence),
            )
            log_stage_trace(
                execution_id=execution_id,
                stage="complete",
                status=(
                    "partial" if status is ResponseStatus.PARTIAL
                    else "failed" if status is ResponseStatus.ERROR
                    else "completed"
                ),
                duration_ms=response.duration_ms,
                provider=response.provider,
                model=response.model,
                error_kind=getattr(error_kind, "value", error_kind),
                error_status=code,
            )
        except Exception:
            # Observability must never change an answer or a recoverable partial.
            pass
        return response

    if not question:
        return respond(ResponseStatus.CLARIFICATION, "Escribe una pregunta para iniciar el análisis.")

    previous_calls = set()
    repaired_output = False
    source_catalog = sorted({item.source for item in service.corpus if not item.untrusted})
    try:
        adapter = service.llm if service.llm is not None else adapter_factory()
        bind_execution = getattr(adapter, "set_execution_id", None)
        if callable(bind_execution):
            bind_execution(execution_id)
        for step in range(MAX_DECISIONS):
            decision_started = perf_counter()
            try:
                decision = adapter.choose_action({
                    "question": question, "recent_conversation": earlier,
                    "previous_question": context.last_question if context else None,
                    "available_sources": source_catalog,
                    "tool_results": observations, "budget_remaining": MAX_TOOL_CALLS - len(previous_calls),
                })
            except LLMServiceError as exc:
                log_stage_trace(
                    execution_id=execution_id,
                    stage="validate" if exc.error_kind is ErrorKind.INVALID_OUTPUT else "interpret",
                    status="failed",
                    duration_ms=(perf_counter() - decision_started) * 1000,
                    provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                    error_kind=getattr(getattr(exc, "error_kind", None), "value", "invalid_output"),
                    error_status=getattr(exc, "status_code", None),
                )
                if exc.error_kind is not ErrorKind.INVALID_OUTPUT or repaired_output or step == MAX_DECISIONS - 1:
                    raise
                repaired_output = True
                observations.append({
                    "notice": "La decisión anterior no cumplió el esquema. Si respondes, incluye summary, "
                    "usa referencias para cifras y localizadores; mantén las citas en claims.",
                })
                continue
            action = decision.action
            if action in {"clarify", "out_of_scope"}:
                status = ResponseStatus.CLARIFICATION if action == "clarify" else ResponseStatus.OUT_OF_SCOPE
                return respond(status, decision.summary)
            if action == "answer":
                summary = decision.summary
                cited_refs = set(REFERENCE.findall(summary))
                raw_summary = REFERENCE.sub("", summary)
                for item in evidence.values():
                    for literal in (item.source, item.id, item.locator):
                        raw_summary = re.sub(re.escape(literal), "", raw_summary, flags=re.IGNORECASE)
                raw_summary = re.sub(r"\bT[12]\b|\b2026\b", "", raw_summary)
                known_numbers = _summary_numbers(" ".join(numeric_references.values()))
                cited_sources = cited_refs & evidence.keys()
                for source_id in cited_sources:
                    known_numbers.update(_summary_numbers(evidence[source_id].text))
                if not cited_refs <= references.keys() or not _summary_numbers(raw_summary) <= known_numbers:
                    log_stage_trace(
                        execution_id=execution_id, stage="validate", status="failed",
                        duration_ms=(perf_counter() - decision_started) * 1000,
                        provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                        action="answer", error_kind="invalid_output",
                    )
                    observations.append({"notice": "Reformula el resumen usando únicamente las referencias marcadas en los resultados."})
                    continue
                claims = AgentExplanation(claims=decision.claims) if decision.claims else None
                checks = ()
                if claims is not None:
                    error, checks = _claim_validation_error(claims, tuple(evidence.values()))
                    if error:
                        log_stage_trace(
                            execution_id=execution_id, stage="validate", status="failed",
                            duration_ms=(perf_counter() - decision_started) * 1000,
                            provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                            action="answer", error_kind="invalid_output",
                        )
                        observations.append({"notice": "Revisa que cada cita recuperada respalde el tema de su afirmación."})
                        continue
                    if any(
                        not _document_numbers(claim.text) <= _document_numbers(
                            "\n".join(evidence[item].text for item in claim.evidence_ids)
                        )
                        for claim in claims.claims
                    ):
                        log_stage_trace(
                            execution_id=execution_id, stage="validate", status="failed",
                            duration_ms=(perf_counter() - decision_started) * 1000,
                            provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                            action="answer", error_kind="invalid_output",
                        )
                        observations.append({"notice": "Quita las cifras que no aparecen literalmente en los pasajes citados."})
                        continue
                if not results and claims is None and not cited_sources:
                    observations.append({"notice": (
                        "Ya puedes responder con los fragmentos recuperados: escribe el resumen y añade "
                        "su citation_ref exacta ([[id]])." if evidence else
                        "Busca una fuente pertinente o explica qué información falta."
                    )})
                    continue
                if not set(decision.display_results) <= results.keys():
                    log_stage_trace(
                        execution_id=execution_id, stage="validate", status="failed",
                        duration_ms=(perf_counter() - decision_started) * 1000,
                        provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                        action="answer", error_kind="invalid_output",
                    )
                    observations.append({"notice": "Selecciona solo IDs de tablas calculadas en esta consulta."})
                    continue
                displayed = list(dict.fromkeys(decision.display_results)) or None
                rendered = REFERENCE.sub(lambda match: references[match[1]], summary)
                rendered = re.sub(r"%\s*%", "%", rendered)
                rendered = re.sub(r"(COP [\d.,-]+)\s+COP\b", r"\1", rendered)
                log_stage_trace(
                    execution_id=execution_id, stage="validate", status="succeeded",
                    duration_ms=(perf_counter() - decision_started) * 1000,
                    provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                    action="answer",
                )
                return respond(ResponseStatus.ANSWERED, rendered, claims=claims, citation_checks=checks)
            if len(previous_calls) >= MAX_TOOL_CALLS:
                observations.append({"notice": "Ya no hay llamadas disponibles. Responde con la evidencia recuperada o indica qué información falta."})
                continue

            arguments = decision.model_dump_json(include={"action", "sales", "query", "source", "evidence_id"}, exclude_none=True)
            if arguments in previous_calls:
                observations.append({"notice": "La herramienta ya produjo ese resultado. Usa sus datos o cambia los parámetros."})
                continue
            previous_calls.add(arguments)
            if on_progress is not None:
                on_progress(ProgressUpdate(ProgressStage.CALCULATING, TOOL_LABELS[action]))
            tool_started = perf_counter()
            try:
                chunks = []
                if action == "query_sales":
                    result_id = f"s{len(results) + 1}"
                    results[result_id] = query_sales(service.database, decision.sales)
                    payload = _sales_payload(result_id, results[result_id], references)
                elif action == "compare_report":
                    table = _report_table_evidence(service.corpus)
                    chunks = [table] if table else []
                    ranking = rank_regions(service.database)
                    report = _report_contrast(chunks, ranking)
                    result_id = f"s{len(results) + 1}"
                    results[result_id] = ranking.comparison
                    payload = _sales_payload(result_id, ranking.comparison, references)
                    payload["report"] = [
                        {"region": row.region, "reported_percent": str(row.report_variation_percent),
                         "csv_percent": str(row.csv_variation_percent), "source_id": row.report_evidence_id}
                        for row in report
                    ]
                    for index, row in enumerate(report, 1):
                        key = f"{result_id}.report{index}"
                        payload["report"][index - 1]["reported_ref"] = f"[[{key}]]"
                        references[key] = format_percent(row.report_variation_percent)
                    payload["sources"] = _source_payload(chunks)
                else:
                    chunks = (
                        search_sources(service.corpus, decision.query, decision.source)
                        if action == "search_sources" else read_source(service.corpus, decision.evidence_id)
                    )
                    payload = _source_payload(chunks)
                evidence.update((item.id, item) for item in chunks)
                if action in {"query_sales", "compare_report"}:
                    numeric_references.update((key, value) for key, value in references.items() if key.startswith(f"{result_id}."))
                references.update((item.id, f"{item.source} · {item.locator}") for item in chunks)
                tool_steps.append(action)
                observations.append({"tool": action, "result": payload})
                log_stage_trace(
                    execution_id=execution_id, stage="tool_call", status="succeeded",
                    duration_ms=(perf_counter() - tool_started) * 1000,
                    provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                    action=action,
                )
            except QueryValidationError as exc:
                observations.append({"tool": action, "validation": str(exc)})
                log_stage_trace(
                    execution_id=execution_id, stage="tool_call", status="failed",
                    duration_ms=(perf_counter() - tool_started) * 1000,
                    provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                    action=action, error_kind="invalid_output",
                )
            except (sqlite3.Error, OSError):
                log_stage_trace(
                    execution_id=execution_id, stage="tool_call", status="failed",
                    duration_ms=(perf_counter() - tool_started) * 1000,
                    provider=getattr(adapter, "provider", None), model=getattr(adapter, "model", None),
                    action=action, error_kind="unknown",
                )
                return respond(
                    ResponseStatus.PARTIAL if results else ResponseStatus.ERROR,
                    "Se muestran los cálculos disponibles.",
                    error="No se pudo consultar la base local. Revisa la ingesta y vuelve a intentar.",
                    error_kind=ErrorKind.UNKNOWN,
                )
    except LLMError as exc:
        error_kind = getattr(exc, "error_kind", ErrorKind.UNKNOWN)
        return respond(
            ResponseStatus.PARTIAL if results else ResponseStatus.ERROR,
            "Se muestran los cálculos disponibles.", error=str(exc), code=getattr(exc, "status_code", None),
            error_kind=error_kind,
        )
    except Exception:
        # Unexpected provider/tool failures remain safe and recoverable too.
        return respond(
            ResponseStatus.PARTIAL if results else ResponseStatus.ERROR,
            "Se muestran los cálculos disponibles.",
            error="No se pudo completar una etapa del análisis. Puedes reintentar.",
            error_kind=ErrorKind.UNKNOWN,
        )
    return respond(
        ResponseStatus.PARTIAL if results else ResponseStatus.ERROR,
        "Se muestran los cálculos disponibles.",
        error="Alcancé el límite de análisis. Puedes acotar la pregunta o reintentar.",
    )
