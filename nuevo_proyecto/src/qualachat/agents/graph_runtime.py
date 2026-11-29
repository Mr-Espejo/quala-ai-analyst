"""LangGraph node handlers for the bounded analyst tool cycle."""

from __future__ import annotations

from datetime import datetime, timezone
from time import perf_counter
import re
import sqlite3
from uuid import uuid4
from typing import Any

from pydantic import ValidationError

from qualachat.agents.protocol import AgentAction, AgentExplanation
from qualachat.analytics import QueryValidationError, brand_catalog, rank_regions
from qualachat.contracts import ChatMode, Dimension, Metric, QueryFilters, SessionContext
from qualachat.documents import EvidenceChunk
from qualachat.llm import (
    ErrorKind,
    LLMError,
    LLMServiceError,
    create_intent_adapter,
)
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
from qualachat.workflow import WorkflowNode, build_assistant_graph

from qualachat.agents.analyst import (
    MAX_DECISIONS,
    MAX_TOOL_CALLS,
    REFERENCE,
    TOOL_LABELS,
    _document_numbers,
    _sales_payload,
    _source_payload,
    _summary_numbers,
)


class AgentGraphRuntime:
    """Per-request dependencies and node handlers for one tool-agent graph."""

    def __init__(
        self,
        service,
        question: str,
        *,
        context: SessionContext | None,
        adapter_factory=create_intent_adapter,
        mode: ChatMode = ChatMode.BRIO,
        on_progress=None,
    ) -> None:
        self.service = service
        self.question = question.strip()
        self.context = context if context is None or context.mode is mode else None
        self.adapter_factory = adapter_factory
        self.mode = mode
        self.on_progress = on_progress
        self.execution_id = uuid4().hex
        self.started = perf_counter()
        self.adapter = None

        if mode is ChatMode.COMPARE_BRANDS:
            try:
                sales_catalog = list(brand_catalog(service.database))
            except sqlite3.Error:
                sales_catalog = []
        else:
            sales_catalog = ["Brío"]
        self.catalog_ref = "scope.brands"
        self.mode_context = {
            "mode": mode.value,
            "brand_scope": "brio" if mode is ChatMode.BRIO else "catalog",
            "brand_catalog": sales_catalog,
            "qualitative_scope": (
                "La investigación de consumidor, las observaciones comerciales y el reporte "
                "corresponden al caso Brío; un documento cargado conserva el alcance que declara."
            ),
            "report_comparison_allowed": mode is ChatMode.BRIO,
        }
        if sales_catalog:
            self.mode_context["brand_catalog_ref"] = f"[[{self.catalog_ref}]]"
        self.source_catalog = sorted({
            item.source for item in service.corpus if not item.untrusted
        })

    def initial_state(self) -> dict[str, Any]:
        earlier = self.context.recent_analysis if self.context else []
        if not self.question:
            route = "finalize"
            status = ResponseStatus.CLARIFICATION.value
            summary = "Escribe una pregunta para iniciar el análisis."
        else:
            route = "retry"
            status = ""
            summary = ""
        return {
            "question": self.question,
            "context": self.context,
            "mode": self.mode,
            "agent_route": route,
            "agent_action": None,
            "agent_observations": [],
            "agent_results": {},
            "agent_evidence": {},
            "agent_references": {
                self.catalog_ref: ", ".join(self.mode_context["brand_catalog"])
            } if self.mode_context["brand_catalog"] else {},
            "agent_tool_steps": [],
            "agent_error": None,
            "agent_error_kind": None,
            "agent_provider_error_status": None,
            "agent_retry_count": 0,
            "agent_decision_count": 0,
            "agent_tool_call_count": 0,
            "agent_previous_calls": [],
            "agent_repaired_output": False,
            "agent_numeric_references": {},
            "agent_report": (),
            "agent_displayed_results": None,
            "agent_status": status,
            "agent_summary": summary,
            "agent_claims": None,
            "agent_citation_checks": (),
            "agent_provider": None,
            "agent_model": None,
            "agent_mode_context": dict(self.mode_context),
            "agent_response": None,
            "agent_earlier": earlier,
            "agent_source_catalog": self.source_catalog,
        }

    def nodes(self) -> dict[str, WorkflowNode]:
        return {
            "agent_decide": self.decide,
            "agent_execute_tool": self.execute_tool,
            "agent_validate_answer": self.validate_answer,
            "agent_handle_error": self.handle_error,
            "agent_finalize": self.finalize,
        }

    def _emit(self, stage: ProgressStage, message: str, response=None) -> None:
        if self.on_progress is None:
            return
        try:
            self.on_progress(ProgressUpdate(stage, message, response))
        except Exception:
            # A disconnected UI must not cancel the graph run.
            return

    def _adapter(self):
        if self.adapter is None:
            self.adapter = self.service.llm if self.service.llm is not None else self.adapter_factory()
            bind_execution = getattr(self.adapter, "set_execution_id", None)
            if callable(bind_execution):
                bind_execution(self.execution_id)
        return self.adapter

    def _follow_up_sales_query(self, sales):
        """Carry forward validated filters for short references such as “¿Y en el canal moderno?”"""
        if not self.context or not self.context.last_question or not re.match(
            r"^\s*[¿¡\s]*(?:y\b|también\b|tambien\b|además\b|ademas\b|"
            r"entonces\b|ahora\b|en\s+ese\b|en\s+esa\b|con\s+ese\b|"
            r"con\s+esa\b|allí\b|alli\b)",
            self.question,
            flags=re.IGNORECASE,
        ):
            return sales

        previous = None
        for turn in reversed(self.context.recent_analysis):
            for result in reversed(turn.get("sales", [])):
                if isinstance(result, dict) and isinstance(result.get("filters"), dict):
                    previous = result
                    break
            if previous is not None:
                break

        previous_filters = {}
        previous_metric = None
        previous_grouping = []
        previous_brands = None
        if previous is not None:
            filter_names = {
                "marca": "brand",
                "brand": "brand",
                "region": "region",
                "canal": "channel",
                "channel": "channel",
                "presentacion": "presentation",
                "presentation": "presentation",
            }
            previous_filters = {
                filter_names[key]: value
                for key, value in previous["filters"].items()
                if key in filter_names and value is not None
            }
            previous_metric = previous.get("metric")
            previous_grouping = previous.get("group_by", [])
            previous_brands = previous.get("brands")

        if self.mode is ChatMode.COMPARE_BRANDS:
            # Multi-brand selections are represented both as a brands list and
            # in some older result snapshots as filters.brand. Keep one source.
            previous_filters.pop("brand", None)

        if not previous_filters and self.context.last_filters:
            previous_filters = self.context.last_filters.model_dump(exclude_none=True)
        if previous_metric is None and self.context.last_metric is not None:
            previous_metric = self.context.last_metric.value
        if not previous_grouping and self.context.last_group_by:
            previous_grouping = [item.value for item in self.context.last_group_by]

        merged_filters = {**previous_filters, **sales.filters.model_dump(exclude_none=True)}
        updates = {"filters": QueryFilters.model_validate(merged_filters)}
        if not sales.group_by and previous_grouping:
            try:
                updates["group_by"] = [Dimension(item) for item in previous_grouping]
            except ValueError:
                pass

        explicit_metric = re.search(
            r"\bunidades?\b|\bventas?(?:\s+neta)?\b|\bCOP\b|\bpesos\b",
            self.question,
            flags=re.IGNORECASE,
        )
        if not explicit_metric and previous_metric:
            try:
                updates["metric"] = Metric(previous_metric)
            except ValueError:
                pass
        if (
            self.mode is ChatMode.COMPARE_BRANDS
            and not sales.brands
            and sales.filters.brand is None
            and previous_brands
        ):
            updates["brands"] = previous_brands
        return sales.model_copy(update=updates)

    @staticmethod
    def _notice(state: dict[str, Any], notice: str, **updates: Any) -> dict[str, Any]:
        return {
            **updates,
            "agent_observations": [*state.get("agent_observations", []), {"notice": notice}],
        }

    def _log_stage(
        self,
        state: dict[str, Any],
        *,
        stage: str,
        status: str,
        duration_ms: float,
        action: str | None = None,
        error_kind: str | None = None,
        error_status: int | None = None,
    ) -> None:
        try:
            adapter = self.adapter
            log_stage_trace(
                execution_id=self.execution_id,
                stage=stage,
                status=status,
                duration_ms=duration_ms,
                provider=(getattr(adapter, "provider", None) if adapter else None),
                model=(getattr(adapter, "model", None) if adapter else None),
                action=action,
                error_kind=error_kind,
                error_status=error_status,
            )
        except Exception:
            return

    def _error(
        self,
        *,
        message: str,
        kind: ErrorKind | str = ErrorKind.UNKNOWN,
        status_code: int | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        return {
            "agent_route": "error",
            "agent_error": message,
            "agent_error_kind": getattr(kind, "value", kind),
            "agent_provider_error_status": status_code,
            "agent_provider": provider or getattr(self.adapter, "provider", None),
            "agent_model": model or getattr(self.adapter, "model", None),
        }

    def decide(self, state: dict[str, Any]) -> dict[str, Any]:
        if not state.get("question", "").strip():
            return {"agent_route": "finalize"}
        decision_count = state.get("agent_decision_count", 0)
        if decision_count >= MAX_DECISIONS:
            return self._error(
                message="Alcancé el límite de análisis. Puedes acotar la pregunta o reintentar."
            )

        self._emit(ProgressStage.INTERPRETING, "Interpretando la consulta.")
        started = perf_counter()
        try:
            adapter = self._adapter()
            decision = adapter.choose_action({
                "question": self.question,
                "recent_conversation": state.get("agent_earlier", []),
                "previous_question": state.get("context").last_question if state.get("context") else None,
                "mode_context": state.get("agent_mode_context", self.mode_context),
                "available_sources": state.get("agent_source_catalog", self.source_catalog),
                "tool_results": state.get("agent_observations", []),
                "budget_remaining": MAX_TOOL_CALLS - state.get("agent_tool_call_count", 0),
            })
            decision = AgentAction.model_validate(decision)
        except (LLMServiceError, ValidationError, ValueError) as exc:
            count = decision_count + 1
            error_kind = getattr(exc, "error_kind", ErrorKind.INVALID_OUTPUT)
            provider = getattr(exc, "provider", None) or getattr(self.adapter, "provider", None)
            model = getattr(self.adapter, "model", None)
            self._log_stage(
                state,
                stage="validate" if error_kind is ErrorKind.INVALID_OUTPUT else "interpret",
                status="failed",
                duration_ms=(perf_counter() - started) * 1000,
                error_kind=getattr(error_kind, "value", error_kind),
                error_status=getattr(exc, "status_code", None),
            )
            if (
                error_kind is ErrorKind.INVALID_OUTPUT
                and not state.get("agent_repaired_output", False)
                and count < MAX_DECISIONS
            ):
                return self._notice(
                    state,
                    "La decisión anterior no cumplió el esquema. Si respondes, incluye summary, "
                    "usa referencias para cifras y localizadores; mantén las citas en claims.",
                    agent_route="retry",
                    agent_decision_count=count,
                    agent_repaired_output=True,
                    agent_retry_count=state.get("agent_retry_count", 0) + 1,
                    agent_provider=provider,
                    agent_model=model,
                )
            safe_message = str(exc) if isinstance(exc, LLMError) else "La respuesta del modelo no cumplió el formato esperado."
            return {
                **self._error(
                    message=safe_message,
                    kind=error_kind,
                    status_code=getattr(exc, "status_code", None),
                    provider=provider,
                    model=model,
                ),
                "agent_decision_count": count,
            }
        except Exception:
            return {
                **self._error(message="No se pudo interpretar la consulta. Puedes reintentar."),
                "agent_decision_count": decision_count + 1,
            }

        count = decision_count + 1
        provider = getattr(self.adapter, "provider", None)
        model = getattr(self.adapter, "model", None)
        action = decision.action
        updates: dict[str, Any] = {
            "agent_action": decision,
            "agent_decision_count": count,
            "agent_provider": provider,
            "agent_model": model,
        }

        if action == "compare_report" and self.mode is ChatMode.COMPARE_BRANDS:
            return self._notice(
                state,
                "El reporte comercial y la investigación del paquete cubren Brío. "
                "No uses ese contraste para explicar otra marca.",
                **updates,
                agent_route="retry",
            )
        if action == "clarify":
            return {**updates, "agent_route": "finalize", "agent_status": ResponseStatus.CLARIFICATION.value,
                    "agent_summary": decision.summary}
        if action == "out_of_scope":
            return {**updates, "agent_route": "finalize", "agent_status": ResponseStatus.OUT_OF_SCOPE.value,
                    "agent_summary": decision.summary}
        if action == "answer":
            return {**updates, "agent_route": "answer"}

        previous_calls = list(state.get("agent_previous_calls", []))
        if len(previous_calls) >= MAX_TOOL_CALLS:
            return self._notice(
                state,
                "Ya no hay llamadas disponibles. Responde con la evidencia recuperada o indica qué información falta.",
                **updates,
                agent_route="retry",
            )
        arguments = decision.model_dump_json(
            include={"action", "sales", "query", "source", "evidence_id"}, exclude_none=True
        )
        if arguments in previous_calls:
            return self._notice(
                state,
                "La herramienta ya produjo ese resultado. Usa sus datos o cambia los parámetros.",
                **updates,
                agent_route="retry",
            )
        previous_calls.append(arguments)
        return {
            **updates,
            "agent_route": action,
            "agent_previous_calls": previous_calls,
            "agent_tool_call_count": len(previous_calls),
        }

    def execute_tool(self, state: dict[str, Any]) -> dict[str, Any]:
        decision: AgentAction = state["agent_action"]
        action = decision.action
        stage = ProgressStage.CALCULATING if action in {"query_sales", "compare_report"} else ProgressStage.RETRIEVING
        self._emit(stage, TOOL_LABELS[action])
        started = perf_counter()
        results = dict(state.get("agent_results", {}))
        evidence = dict(state.get("agent_evidence", {}))
        references = dict(state.get("agent_references", {}))
        numeric_references = dict(state.get("agent_numeric_references", {}))
        observations = list(state.get("agent_observations", []))
        tool_steps = list(state.get("agent_tool_steps", []))
        report = tuple(state.get("agent_report", ()))
        chunks: list[EvidenceChunk] = []

        try:
            if action == "query_sales":
                result_id = f"s{len(results) + 1}"
                results[result_id] = query_sales(
                    self.service.database,
                    self._follow_up_sales_query(decision.sales),
                    brand_scope=self.mode_context["brand_scope"],
                )
                payload = _sales_payload(result_id, results[result_id], references)
            elif action == "compare_report":
                table = _report_table_evidence(self.service.corpus)
                chunks = [table] if table else []
                ranking = rank_regions(self.service.database)
                report = _report_contrast(chunks, ranking)
                result_id = f"s{len(results) + 1}"
                results[result_id] = ranking.comparison
                payload = _sales_payload(result_id, ranking.comparison, references)
                payload["report"] = [
                    {
                        "region": row.region,
                        "reported_percent": str(row.report_variation_percent),
                        "csv_percent": str(row.csv_variation_percent),
                        "source_id": row.report_evidence_id,
                    }
                    for row in report
                ]
                for index, row in enumerate(report, 1):
                    key = f"{result_id}.report{index}"
                    payload["report"][index - 1]["reported_ref"] = f"[[{key}]]"
                    references[key] = format_percent(row.report_variation_percent)
                payload["sources"] = _source_payload(chunks)
            elif action == "search_sources":
                chunks = search_sources(self.service.corpus, decision.query, decision.source)
                payload = _source_payload(chunks)
            elif action == "read_source":
                chunks = read_source(self.service.corpus, decision.evidence_id)
                payload = _source_payload(chunks)
            else:
                return self._error(message="La acción solicitada no está habilitada.", kind=ErrorKind.INVALID_OUTPUT)

            evidence.update((item.id, item) for item in chunks)
            if action in {"query_sales", "compare_report"}:
                numeric_references.update(
                    (key, value) for key, value in references.items() if key.startswith(f"{result_id}.")
                )
            references.update((item.id, f"{item.source} · {item.locator}") for item in chunks)
            tool_steps.append(action)
            observations.append({"tool": action, "result": payload})
            self._log_stage(
                state,
                stage="tool_call",
                status="succeeded",
                duration_ms=(perf_counter() - started) * 1000,
                action=action,
            )
            update = {
                "agent_route": "retry",
                "agent_results": results,
                "agent_evidence": evidence,
                "agent_references": references,
                "agent_numeric_references": numeric_references,
                "agent_tool_steps": tool_steps,
                "agent_observations": observations,
                "agent_report": report,
                "agent_error": None,
            }
            if results:
                partial = self.response_from_state(
                    {**state, **update},
                    status=ResponseStatus.PARTIAL,
                    summary="El cálculo está disponible; continúo revisando la evidencia.",
                )
                self._emit(
                    ProgressStage.ANALYSIS_READY,
                    "El cálculo está disponible; continúo revisando la evidencia.",
                    partial,
                )
            return update
        except QueryValidationError as exc:
            observations.append({"tool": action, "validation": str(exc)})
            self._log_stage(
                state,
                stage="tool_call",
                status="failed",
                duration_ms=(perf_counter() - started) * 1000,
                action=action,
                error_kind=ErrorKind.INVALID_OUTPUT.value,
            )
            return {"agent_route": "retry", "agent_observations": observations}
        except (sqlite3.Error, OSError):
            self._log_stage(
                state,
                stage="tool_call",
                status="failed",
                duration_ms=(perf_counter() - started) * 1000,
                action=action,
                error_kind=ErrorKind.UNKNOWN.value,
            )
            return {
                **self._error(message="No se pudo consultar una fuente local. Revisa la ingesta y vuelve a intentar."),
                "agent_tool_steps": tool_steps,
                "agent_results": results,
                "agent_evidence": evidence,
                "agent_references": references,
                "agent_numeric_references": numeric_references,
                "agent_observations": observations,
                "agent_report": report,
            }
        except Exception:
            self._log_stage(
                state,
                stage="tool_call",
                status="failed",
                duration_ms=(perf_counter() - started) * 1000,
                action=action,
                error_kind=ErrorKind.UNKNOWN.value,
            )
            return {
                **self._error(message="No se pudo completar una herramienta. Puedes reintentar."),
                "agent_tool_steps": tool_steps,
                "agent_results": results,
                "agent_evidence": evidence,
                "agent_references": references,
                "agent_numeric_references": numeric_references,
                "agent_observations": observations,
                "agent_report": report,
            }

    def validate_answer(self, state: dict[str, Any]) -> dict[str, Any]:
        self._emit(ProgressStage.VALIDATING, "Validando cifras y citas.")
        decision: AgentAction = state["agent_action"]
        summary = decision.summary or ""
        evidence = state.get("agent_evidence", {})
        references = state.get("agent_references", {})
        numeric_references = state.get("agent_numeric_references", {})
        results = state.get("agent_results", {})
        started = perf_counter()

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

        error_notice = None
        if not cited_refs <= references.keys() or not _summary_numbers(raw_summary) <= known_numbers:
            error_notice = "Reformula el resumen usando únicamente las referencias marcadas en los resultados."

        claims = AgentExplanation(claims=decision.claims) if decision.claims else None
        checks = ()
        if error_notice is None and claims is not None:
            citation_error, checks = _claim_validation_error(claims, tuple(evidence.values()))
            if citation_error:
                error_notice = "Revisa que cada cita recuperada respalde el tema de su afirmación."
            elif any(
                not _document_numbers(claim.text) <= _document_numbers(
                    "\n".join(evidence[item].text for item in claim.evidence_ids)
                )
                for claim in claims.claims
            ):
                error_notice = "Quita las cifras que no aparecen literalmente en los pasajes citados."

        cites_catalog = self.catalog_ref in cited_refs
        if error_notice is None and not results and claims is None and not cited_sources and not cites_catalog:
            error_notice = (
                "Ya puedes responder con los fragmentos recuperados: escribe el resumen y añade "
                "su citation_ref exacta ([[id]])." if evidence else
                "Busca una fuente pertinente o explica qué información falta."
            )
            if self.catalog_ref in references:
                error_notice += (
                    " Si la pregunta es sobre las marcas disponibles en el modo activo, "
                    "usa brand_catalog_ref de mode_context en el resumen."
                )
        if error_notice is None and not set(decision.display_results) <= results.keys():
            error_notice = "Selecciona solo IDs de tablas calculadas en esta consulta."

        if error_notice:
            self._log_stage(
                state,
                stage="validate",
                status="failed",
                duration_ms=(perf_counter() - started) * 1000,
                action="answer",
                error_kind=ErrorKind.INVALID_OUTPUT.value,
            )
            return self._notice(
                state,
                error_notice,
                agent_route=("error" if state.get("agent_decision_count", 0) >= MAX_DECISIONS else "retry"),
                agent_retry_count=state.get("agent_retry_count", 0) + 1,
            )

        rendered = REFERENCE.sub(lambda match: references[match[1]], summary)
        rendered = re.sub(r"%\s*%", "%", rendered)
        rendered = re.sub(r"(COP [\d.,-]+)\s+COP\b", r"\1", rendered)
        self._log_stage(
            state,
            stage="validate",
            status="succeeded",
            duration_ms=(perf_counter() - started) * 1000,
            action="answer",
        )
        return {
            "agent_route": "finalize",
            "agent_status": ResponseStatus.ANSWERED.value,
            "agent_summary": rendered,
            "agent_claims": claims,
            "agent_citation_checks": checks,
            "agent_displayed_results": list(dict.fromkeys(decision.display_results)) or None,
            "agent_error": None,
        }

    def handle_error(self, state: dict[str, Any]) -> dict[str, Any]:
        results = state.get("agent_results", {})
        partial = bool(results)
        error = state.get("agent_error") or "No se pudo completar la consulta. Puedes reintentar."
        return {
            "agent_route": "finalize",
            "agent_status": (
                ResponseStatus.PARTIAL.value if partial else ResponseStatus.ERROR.value
            ),
            "agent_summary": (
                "Se muestran los cálculos disponibles." if partial
                else "No se pudo completar la consulta."
            ),
            "agent_error": error,
        }

    def response_from_state(
        self,
        state: dict[str, Any],
        *,
        status: ResponseStatus | None = None,
        summary: str | None = None,
    ) -> AssistantResponse:
        results = state.get("agent_results", {})
        displayed = state.get("agent_displayed_results")
        selected = displayed if displayed is not None else list(results)
        comparisons = [results[item] for item in selected if item in results]
        response_status = status or ResponseStatus(
            state.get("agent_status") or ResponseStatus.ERROR.value
        )
        warnings = tuple(dict.fromkeys(
            warning
            for result in comparisons
            for warning in (
                *result.warnings,
                *(warning for row in result.rows for warning in row.warnings),
            )
        ))
        next_context = state.get("context")
        selected_summary = summary or state.get("agent_summary") or (
            "Se muestran los cálculos disponibles." if comparisons
            else "No se pudo completar la consulta."
        )
        if response_status is ResponseStatus.ANSWERED:
            sales_history = [
                {**item["result"], "rows": item["result"]["rows"][:10]}
                for item in state.get("agent_observations", [])
                if isinstance(item.get("result"), dict) and "rows" in item["result"]
            ]
            earlier = state.get("agent_earlier", [])
            next_context = SessionContext(
                mode=self.mode,
                last_question=self.question[:1000],
                recent_analysis=[*earlier, {
                    "question": self.question[:1000],
                    "summary": selected_summary[:1500],
                    "sales": sales_history[-3:],
                }][-3:],
            )
        return AssistantResponse(
            status=response_status,
            question=self.question,
            summary=selected_summary,
            analysis=comparisons[0] if comparisons else None,
            additional_analyses=tuple(comparisons[1:]),
            tool_steps=tuple(state.get("agent_tool_steps", [])),
            report_comparison=tuple(state.get("agent_report", ())),
            evidence=tuple(state.get("agent_evidence", {}).values()),
            explanation=state.get("agent_claims"),
            citation_checks=tuple(state.get("agent_citation_checks", ())),
            warnings=warnings,
            clarification_question=(
                selected_summary if response_status is ResponseStatus.CLARIFICATION else None
            ),
            out_of_scope_reason=(
                selected_summary if response_status is ResponseStatus.OUT_OF_SCOPE else None
            ),
            error_message=state.get("agent_error"),
            provider_error_status=state.get("agent_provider_error_status"),
            context=next_context,
            provider=state.get("agent_provider") or getattr(self.adapter, "provider", None),
            model=state.get("agent_model") or getattr(self.adapter, "model", None),
            execution_id=self.execution_id,
            duration_ms=round((perf_counter() - self.started) * 1000),
            completed_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            mode=self.mode,
        )

    def finalize(self, state: dict[str, Any]) -> dict[str, Any]:
        response = self.response_from_state(state)
        operation_names = {
            "query_sales": "compare_periods",
            "search_sources": "search_documents",
            "read_source": "search_documents",
            "compare_report": "compare_report",
        }
        operations = tuple(dict.fromkeys(
            operation_names[step]
            for step in state.get("agent_tool_steps", [])
            if step in operation_names
        ))
        try:
            log_execution_trace(
                execution_id=self.execution_id,
                provider=response.provider,
                model=response.model,
                duration_ms=response.duration_ms,
                result=response.status.value,
                error_kind=state.get("agent_error_kind"),
                error_status=response.provider_error_status,
                operation=operations or None,
                evidence_refs=tuple(state.get("agent_evidence", {})),
            )
            log_stage_trace(
                execution_id=self.execution_id,
                stage="complete",
                status=(
                    "partial" if response.status is ResponseStatus.PARTIAL
                    else "failed" if response.status is ResponseStatus.ERROR
                    else "completed"
                ),
                duration_ms=response.duration_ms,
                provider=response.provider,
                model=response.model,
                error_kind=state.get("agent_error_kind"),
                error_status=response.provider_error_status,
            )
        except Exception:
            pass
        self._emit(ProgressStage.COMPLETED, "Respuesta lista.", response)
        return {"agent_response": response}


def run_agent_graph(
    service,
    question: str,
    *,
    context: SessionContext | None,
    adapter_factory=create_intent_adapter,
    mode: ChatMode = ChatMode.BRIO,
    on_progress=None,
) -> AssistantResponse:
    runtime = AgentGraphRuntime(
        service,
        question,
        context=context,
        adapter_factory=adapter_factory,
        mode=mode,
        on_progress=on_progress,
    )
    runtime._emit(ProgressStage.STARTED, "Consulta recibida.")
    graph = build_assistant_graph({}, agentic_nodes=runtime.nodes())
    final_state = runtime.initial_state()
    try:
        for streamed_state in graph.stream(final_state, stream_mode="values"):
            final_state = streamed_state
    except Exception:
        recovered = {
            **final_state,
            **runtime._error(message="No se pudo completar la consulta. Puedes reintentar."),
        }
        recovered = runtime.handle_error(recovered)
        final_state = {**recovered, **runtime.finalize(recovered)}
    response = final_state.get("agent_response")
    if not isinstance(response, AssistantResponse):
        return runtime.response_from_state({
            **final_state,
            "agent_status": ResponseStatus.ERROR.value,
            "agent_summary": "No se pudo completar la consulta. Puedes reintentar.",
            "agent_error": "No se pudo completar la consulta. Puedes reintentar.",
        })
    return response
