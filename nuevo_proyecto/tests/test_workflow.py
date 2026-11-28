from __future__ import annotations

from pathlib import Path

import pytest

from qualachat.contracts import (
    EvidenceClaim,
    EvidenceClaimKind,
    EvidenceTopic,
    ExplanationDraft,
    IntentPlan,
    Metric,
    QueryClassification,
    QueryOperation,
)
from qualachat.documents import load_corpus
from qualachat.llm import LLMServiceError
from qualachat.service import AssistantService, ProgressStage, ResponseStatus
from qualachat.storage import default_sources_dir, ingest_sales_csv


class WorkflowAdapter:
    model = "workflow-test"
    provider = "Gemini"

    def __init__(self, plan: IntentPlan, *, synth_error: bool = False, bad_citation: bool = False):
        self.plan = plan
        self.synth_error = synth_error
        self.bad_citation = bad_citation

    def plan_intent(self, question, *, context=None, is_follow_up=False):
        return self.plan

    def synthesize_evidence(self, question, evidence, *, computed_context=None):
        if self.synth_error:
            raise LLMServiceError("Proveedor temporalmente no disponible.", status_code=503)
        citation = "invented-evidence-id" if self.bad_citation else evidence[0].id
        return ExplanationDraft(
            claims=[
                EvidenceClaim(
                    kind=EvidenceClaimKind.OBSERVED_FACT,
                    topic=EvidenceTopic.METHODOLOGY_LIMITS,
                    text="El documento explica el alcance de la evidencia disponible.",
                    evidence_ids=[citation],
                )
            ]
        )


def _database(tmp_path: Path) -> Path:
    database = tmp_path / "brio.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    return database


def _ranking_plan() -> IntentPlan:
    return IntentPlan(
        classification=QueryClassification.QUANTITATIVE,
        operations=[QueryOperation.RANK_REGIONS],
        metric=Metric.NET_SALES_COP,
    )


def _report_plan() -> IntentPlan:
    return IntentPlan(
        classification=QueryClassification.MIXED,
        operations=[QueryOperation.RANK_REGIONS, QueryOperation.COMPARE_REPORT],
        metric=Metric.NET_SALES_COP,
        include_document_evidence=True,
        document_query="tabla de variación regional del reporte comercial",
    )


def test_graph_branches_clarification_and_out_of_scope_without_calculating(tmp_path):
    clarification = IntentPlan(
        classification=QueryClassification.AMBIGUOUS,
        clarification_question="¿Quieres comparar ventas o unidades?",
    )
    out_of_scope = IntentPlan(
        classification=QueryClassification.OUT_OF_SCOPE,
        out_of_scope_reason="No hay datos de cuota de mercado.",
    )
    service = AssistantService(
        database=tmp_path / "not-needed.sqlite3",
        corpus=(),
        llm=WorkflowAdapter(clarification),
    )

    first = service.ask("Compara las cifras")
    service.llm = WorkflowAdapter(out_of_scope)
    second = service.ask("¿Cuál fue la cuota de mercado?")

    assert first.status is ResponseStatus.CLARIFICATION
    assert first.analysis is None
    assert second.status is ResponseStatus.OUT_OF_SCOPE
    assert second.analysis is None


def test_graph_streams_safe_progress_and_deterministic_partial_result(tmp_path):
    updates = []
    service = AssistantService(
        database=_database(tmp_path),
        corpus=(),
        llm=WorkflowAdapter(_ranking_plan()),
    )

    response = service.ask("Compara la caída de ventas por región", on_progress=updates.append)

    assert response.status is ResponseStatus.ANSWERED
    assert response.analysis is not None
    ready = next(item for item in updates if item.stage is ProgressStage.ANALYSIS_READY)
    assert ready.partial_response is not None
    assert ready.partial_response.analysis == response.analysis
    assert updates[0].stage is ProgressStage.STARTED
    assert updates[-1].stage is ProgressStage.COMPLETED
    assert all(
        token not in update.message.casefold()
        for update in updates
        for token in ("tool", "argument", "document_query", "sql", "operation")
    )


@pytest.mark.parametrize("bad_citation", [False, True])
def test_synthesis_or_citation_failure_keeps_calculation_and_evidence(tmp_path, bad_citation):
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=WorkflowAdapter(
            _report_plan(),
            synth_error=not bad_citation,
            bad_citation=bad_citation,
        ),
    )

    response = service.ask("Compara el reporte con el ranking regional de ventas")

    assert response.status is ResponseStatus.PARTIAL
    assert response.analysis is not None
    assert response.evidence
    assert response.explanation is None
    assert response.error_message
    if bad_citation:
        assert response.citation_checks
