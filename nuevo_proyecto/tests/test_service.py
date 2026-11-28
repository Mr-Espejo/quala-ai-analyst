from __future__ import annotations

from pathlib import Path

from qualachat.contracts import (
    Dimension,
    EvidenceClaim,
    EvidenceClaimKind,
    EvidenceTopic,
    ExplanationDraft,
    IntentPlan,
    Metric,
    QueryClassification,
    QueryFilters,
    QueryOperation,
    RankingFocus,
    SessionContext,
)
from qualachat.documents import load_corpus
from qualachat.llm import LLMServiceError
from qualachat.service import AssistantService, ResponseStatus
from qualachat.storage import default_sources_dir, ingest_sales_csv


class FakeAdapter:
    model = "fake-test-model"

    def __init__(self, plans: list[IntentPlan], *, unsupported_citations: bool = False):
        self.plans = plans
        self.unsupported_citations = unsupported_citations

    def plan_intent(self, question, *, context=None, is_follow_up=False):
        return self.plans.pop(0)

    def synthesize_evidence(self, question, evidence, *, computed_context=None):
        if self.unsupported_citations:
            return ExplanationDraft(
                claims=[
                    EvidenceClaim(
                        kind=EvidenceClaimKind.OBSERVED_FACT,
                        topic=EvidenceTopic.CONSUMER_PRICE_INDICATIONS,
                        text="La evidencia disponible describe percepciones cualitativas de precio.",
                        evidence_ids=["invented-id"],
                    )
                ]
            )
        supported = next(
            chunk for chunk in evidence
            if EvidenceTopic.REPORT_CENTER_HIGHEST_DROP.value in chunk.topics
        )
        return ExplanationDraft(
            claims=[
                EvidenceClaim(
                    kind=EvidenceClaimKind.OBSERVED_FACT,
                    topic=EvidenceTopic.REPORT_CENTER_HIGHEST_DROP,
                    text="El documento atribuye al reporte una caída distinta de la calculada.",
                    evidence_ids=[supported.id],
                )
            ]
        )


def _report_plan() -> IntentPlan:
    return IntentPlan(
        classification=QueryClassification.MIXED,
        operations=[QueryOperation.RANK_REGIONS, QueryOperation.COMPARE_REPORT],
        metric=Metric.NET_SALES_COP,
        include_document_evidence=True,
        document_query="tabla de variación regional reporte comercial",
    )


def _database(tmp_path: Path) -> Path:
    database = tmp_path / "brio.sqlite3"
    ingest_sales_csv(default_sources_dir() / "02_Ventas_2026.csv", database)
    return database


class IntegratedAdapter(FakeAdapter):
    def synthesize_evidence(self, question, evidence, *, computed_context=None):
        price = next(chunk for chunk in evidence if EvidenceTopic.CONSUMER_PRICE_INDICATIONS.value in chunk.topics)
        promotion = next(chunk for chunk in evidence if EvidenceTopic.PROMOTION_OBSERVATIONS.value in chunk.topics)
        return ExplanationDraft(
            claims=[
                EvidenceClaim(
                    kind=EvidenceClaimKind.OBSERVED_FACT,
                    topic=EvidenceTopic.CONSUMER_PRICE_INDICATIONS,
                    text="La investigación recoge percepciones de precio entre participantes.",
                    evidence_ids=[price.id],
                ),
                EvidenceClaim(
                    kind=EvidenceClaimKind.HYPOTHESIS,
                    topic=EvidenceTopic.PROMOTION_OBSERVATIONS,
                    text="Las observaciones de promociones podrían servir como hipótesis para investigar.",
                    evidence_ids=[promotion.id],
                ),
            ]
        )


class ReportLimitAdapter(FakeAdapter):
    def synthesize_evidence(self, question, evidence, *, computed_context=None):
        report_limits = next(chunk for chunk in evidence if "REP-06" in chunk.locator)
        return ExplanationDraft(
            claims=[
                EvidenceClaim(
                    kind=EvidenceClaimKind.LIMITATION,
                    topic=EvidenceTopic.REPORT_PROMOTION_ESTIMATE,
                    text="La estimación promocional requiere contraste adicional.",
                    evidence_ids=[report_limits.id],
                )
            ]
        )


class SynthesisFailureAdapter(FakeAdapter):
    def synthesize_evidence(self, question, evidence, *, computed_context=None):
        raise LLMServiceError("Proveedor temporalmente no disponible.", status_code=503)


def test_smallest_decline_and_other_regions_use_ranked_context(tmp_path):
    ranking_plan = IntentPlan(
        classification=QueryClassification.QUANTITATIVE,
        operations=[QueryOperation.RANK_REGIONS],
        ranking_focus=RankingFocus.SMALLEST_DECLINE,
    )
    service = AssistantService(
        database=_database(tmp_path),
        corpus=(),
        llm=FakeAdapter([ranking_plan, ranking_plan.model_copy(update={
            "ranking_focus": RankingFocus.OTHER_REGIONS, "follow_up_reference": True,
        })]),
    )

    first = service.ask("region con menor caida en ventar")
    assert first.status is ResponseStatus.ANSWERED
    assert first.summary == "Menor caída porcentual observada: Norte (-3,48%)."
    assert first.context.last_rank_regions == ["Norte"]

    followup = service.ask("y las otras", context=first.context)
    assert followup.status is ResponseStatus.ANSWERED
    assert followup.analysis.focus is RankingFocus.OTHER_REGIONS
    assert followup.summary.startswith("Otras regiones:")
    assert all(region in followup.summary for region in ("Sur", "Centro", "Occidente", "Oriente"))
    assert "Norte" not in followup.summary


def test_model_can_request_smallest_decline_without_exact_wording(tmp_path):
    plan = IntentPlan(
        classification=QueryClassification.QUANTITATIVE,
        operations=[QueryOperation.RANK_REGIONS],
        ranking_focus=RankingFocus.SMALLEST_DECLINE,
    )
    service = AssistantService(database=_database(tmp_path), corpus=(), llm=FakeAdapter([plan]))
    result = service.ask("¿Dónde retrocedieron menos las ventas?")
    assert result.summary == "Menor caída porcentual observada: Norte (-3,48%)."


class WrongTopicAdapter(FakeAdapter):
    def synthesize_evidence(self, question, evidence, *, computed_context=None):
        promotion = next(chunk for chunk in evidence if "REP-02" in chunk.locator)
        return ExplanationDraft(claims=[
            EvidenceClaim(
                kind=EvidenceClaimKind.OBSERVED_FACT,
                topic=EvidenceTopic.REPORT_CENTER_HIGHEST_DROP,
                text="El reporte identifica a Centro como la región con mayor caída.",
                evidence_ids=[promotion.id],
            ),
        ])


def test_service_computes_ranking_and_validates_report_citations(tmp_path):
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=FakeAdapter([_report_plan()]),
    )

    response = service.ask("Compara el reporte con la mayor caída regional del CSV")

    assert response.status is ResponseStatus.ANSWERED
    assert response.analysis.leaders[0].groups["region"] == "Sur"
    assert response.analysis.leaders[0].comparable is False
    assert any(row.region == "Centro" and row.consistent_after_rounding is False for row in response.report_comparison)
    table = next(item for item in response.evidence if "tabla regional" in item.locator)
    assert len(response.report_comparison) == 5
    assert {row.report_evidence_id for row in response.report_comparison} == {table.id}
    assert response.citation_checks and all(check.valid and check.supports_claim for check in response.citation_checks)
    assert any("REP-02" in item.locator for item in response.evidence)
    assert any(EvidenceTopic.REPORT_PROMOTION_ESTIMATE.value in item.topics for item in response.evidence)
    assert response.model == "fake-test-model"
    assert any("cobertura parcial" in warning for warning in response.warnings)


def test_report_limits_fragment_supports_promotion_estimate_limitation(tmp_path):
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=ReportLimitAdapter([_report_plan()]),
    )

    response = service.ask("¿Son consistentes las principales conclusiones del reporte comercial con los datos de ventas?")

    assert response.status is ResponseStatus.ANSWERED
    assert response.explanation is not None
    assert response.citation_checks and all(check.valid and check.supports_claim for check in response.citation_checks)
    assert any("REP-06" in chunk.locator for chunk in response.evidence)


def test_service_rejects_citations_not_in_retrieved_evidence(tmp_path):
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=FakeAdapter([_report_plan()], unsupported_citations=True),
    )

    response = service.ask("Compara el reporte con la mayor caída regional del CSV")

    assert response.status is ResponseStatus.PARTIAL
    assert response.analysis is not None
    assert response.explanation is None
    assert "no pertenecen" in (response.error_message or "")


def test_integrated_findings_retrieves_typed_support_from_both_documents(tmp_path):
    plan = IntentPlan(
        classification=QueryClassification.MIXED,
        operations=[QueryOperation.RANK_REGIONS, QueryOperation.SEARCH_DOCUMENTS],
        metric=Metric.NET_SALES_COP,
        include_document_evidence=True,
        document_query="hallazgos de consumidor y observaciones comerciales",
    )
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=IntegratedAdapter([plan]),
    )

    response = service.ask("¿Qué hallazgos de consumidor y observaciones comerciales podrían ayudar a explicar el deterioro de Brío?")

    sources = {item.source for item in response.evidence}
    topics = {topic for item in response.evidence for topic in item.topics}
    assert response.status is ResponseStatus.ANSWERED
    assert "03_Investigacion_Consumidor.pdf" in sources
    assert "04_Observaciones_Canales.docx" in sources
    assert EvidenceTopic.CONSUMER_PRICE_INDICATIONS.value in topics
    assert EvidenceTopic.PROMOTION_OBSERVATIONS.value in topics
    assert len(response.citation_checks) == 2
    assert all(check.valid and check.supports_claim for check in response.citation_checks)


def test_service_rejects_existing_citation_that_does_not_support_the_claim(tmp_path):
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=WrongTopicAdapter([_report_plan()]),
    )

    response = service.ask("Contrasta el reporte comercial con el CSV de Brío")

    assert response.status is ResponseStatus.PARTIAL
    assert response.explanation is None
    check, = response.citation_checks
    assert check.valid and check.supports_claim is False
    assert len(response.report_comparison) == 5


def test_report_comparison_survives_provider_failure_during_synthesis(tmp_path):
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=SynthesisFailureAdapter([_report_plan()]),
    )

    response = service.ask("Compara el reporte con la mayor caída regional del CSV")

    assert response.status is ResponseStatus.PARTIAL
    assert response.analysis is not None
    assert response.report_comparison
    assert any(row.region == "Centro" and row.consistent_after_rounding is False for row in response.report_comparison)
    assert "Centro" in response.summary
    assert response.provider_error_status == 503


def test_follow_up_preserves_previous_filters_and_grouping(tmp_path):
    first = IntentPlan(
        classification=QueryClassification.QUANTITATIVE,
        operations=[QueryOperation.BREAKDOWN],
        metric=Metric.NET_SALES_COP,
        group_by=[Dimension.CHANNEL],
        filters=QueryFilters(region="Sur"),
    )
    followup = IntentPlan(
        classification=QueryClassification.QUANTITATIVE,
        operations=[QueryOperation.BREAKDOWN],
        metric=Metric.NET_SALES_COP,
        filters=QueryFilters(channel="Moderno"),
        follow_up_reference=True,
    )
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=FakeAdapter([first, followup]),
    )

    initial = service.ask("Compara las ventas por canal en Sur")
    response = service.ask("¿Y en el moderno?", context=initial.context)

    assert response.status is ResponseStatus.ANSWERED
    assert response.analysis.filters == {"region": "Sur", "canal": "Moderno"}
    assert response.analysis.group_by == ("channel",)
    assert response.context.last_filters.region == "Sur"
    assert response.context.last_filters.channel == "Moderno"


def test_ambiguous_query_returns_clarification_without_calculation(tmp_path):
    plan = IntentPlan(
        classification=QueryClassification.AMBIGUOUS,
        clarification_question="¿Quieres venta en COP o unidades?",
    )
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=FakeAdapter([plan]),
    )

    response = service.ask("Compara las cifras")

    assert response.status is ResponseStatus.CLARIFICATION
    assert response.analysis is None
    assert response.clarification_question == "¿Quieres venta en COP o unidades?"


def test_out_of_scope_query_skips_analytics_and_explains_missing_data(tmp_path):
    plan = IntentPlan(
        classification=QueryClassification.OUT_OF_SCOPE,
        out_of_scope_reason="El paquete no contiene datos de cuota de mercado ni de julio de 2026.",
    )
    service = AssistantService(
        database=_database(tmp_path),
        corpus=load_corpus(),
        llm=FakeAdapter([plan]),
    )

    response = service.ask("¿Qué cuota de mercado tuvo Brío en julio de 2026?")

    assert response.status is ResponseStatus.OUT_OF_SCOPE
    assert response.analysis is None
    assert "cuota de mercado" in response.out_of_scope_reason
