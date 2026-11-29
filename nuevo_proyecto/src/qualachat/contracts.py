"""Validated contracts for turning a chat question into a backend plan.

The language model proposes intent only. This module intentionally has no
fields for sales values, rankings, answers, or calculations. The backend must
validate every proposed filter and merge follow-up filters with session state.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class QueryClassification(str, Enum):
    QUANTITATIVE = "quantitative"
    DOCUMENTARY = "documentary"
    MIXED = "mixed"
    AMBIGUOUS = "ambiguous"
    OUT_OF_SCOPE = "out_of_scope"


class QueryOperation(str, Enum):
    RANK_REGIONS = "rank_regions"
    COMPARE_PERIODS = "compare_periods"
    BREAKDOWN = "breakdown"
    SEARCH_DOCUMENTS = "search_documents"
    COMPARE_REPORT = "compare_report"


class RankingFocus(str, Enum):
    GREATEST_DECLINE = "greatest_decline"
    SMALLEST_DECLINE = "smallest_decline"
    ALL = "all"
    OTHER_REGIONS = "other_regions"


class Metric(str, Enum):
    NET_SALES_COP = "net_sales_cop"
    UNITS = "units"


class ChatMode(str, Enum):
    BRIO = "brio"
    COMPARE_BRANDS = "compare_brands"


class Dimension(str, Enum):
    REGION = "region"
    CHANNEL = "channel"
    PRESENTATION = "presentation"
    BRAND = "brand"
    MONTH = "month"


class QueryFilters(BaseModel):
    """Untrusted proposed filters; whitelist checks belong to the backend."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    region: str | None = Field(default=None, max_length=40)
    channel: str | None = Field(default=None, max_length=40)
    presentation: str | None = Field(default=None, max_length=40)
    brand: str | None = Field(default=None, max_length=40)


class SessionContext(BaseModel):
    """Small prior-turn context supplied only to resolve follow-up references."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    mode: ChatMode = ChatMode.BRIO
    last_question: str | None = Field(default=None, max_length=1000)
    last_filters: QueryFilters | None = None
    last_operation: QueryOperation | None = None
    last_metric: Metric | None = None
    last_group_by: list[Dimension] = Field(default_factory=list, max_length=3)
    last_rank_focus: RankingFocus | None = None
    last_rank_regions: list[str] = Field(default_factory=list, max_length=5)
    recent_analysis: list[dict[str, Any]] = Field(default_factory=list, max_length=3)


class IntentPlan(BaseModel):
    """Structured proposal for the deterministic analytics/RAG backend."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    classification: QueryClassification
    operations: list[QueryOperation] = Field(default_factory=list, max_length=3)
    metric: Metric | None = None
    group_by: list[Dimension] = Field(default_factory=list, max_length=3)
    ranking_focus: RankingFocus | None = None
    filters: QueryFilters = Field(default_factory=QueryFilters)
    include_document_evidence: bool = False
    document_query: str | None = Field(default=None, max_length=1000)
    follow_up_reference: bool = False
    clarification_question: str | None = Field(default=None, max_length=500)
    out_of_scope_reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_plan_shape(self) -> "IntentPlan":
        if len(self.operations) != len(set(self.operations)):
            raise ValueError("operations no puede contener operaciones repetidas")

        analytical = {
            QueryOperation.RANK_REGIONS,
            QueryOperation.COMPARE_PERIODS,
            QueryOperation.BREAKDOWN,
            QueryOperation.COMPARE_REPORT,
        }
        documentary = {
            QueryOperation.SEARCH_DOCUMENTS,
            QueryOperation.COMPARE_REPORT,
        }
        operation_set = set(self.operations)
        if self.ranking_focus is not None and QueryOperation.RANK_REGIONS not in operation_set:
            raise ValueError("ranking_focus requiere la operación rank_regions")

        if self.classification in {
            QueryClassification.AMBIGUOUS,
            QueryClassification.OUT_OF_SCOPE,
        }:
            if operation_set:
                raise ValueError("una consulta sin resolución no debe proponer operaciones")
            if self.classification == QueryClassification.AMBIGUOUS and not self.clarification_question:
                raise ValueError("una consulta ambigua requiere una pregunta de aclaración")
            if self.classification == QueryClassification.OUT_OF_SCOPE and not self.out_of_scope_reason:
                raise ValueError("una consulta fuera de alcance requiere explicar el motivo")
            return self

        if not operation_set:
            raise ValueError("una consulta atendible requiere al menos una operación")

        if self.classification == QueryClassification.QUANTITATIVE:
            if not operation_set <= analytical - {QueryOperation.COMPARE_REPORT}:
                raise ValueError("una consulta cuantitativa no debe proponer búsqueda documental")
        elif self.classification == QueryClassification.DOCUMENTARY:
            if operation_set != {QueryOperation.SEARCH_DOCUMENTS}:
                raise ValueError("una consulta documental solo puede buscar documentos")
        elif self.classification == QueryClassification.MIXED:
            if not operation_set & analytical or not operation_set & documentary:
                raise ValueError("una consulta mixta requiere análisis y evidencia documental")

        if QueryOperation.SEARCH_DOCUMENTS in operation_set and not self.document_query:
            raise ValueError("la búsqueda documental requiere document_query")
        if self.classification in {
            QueryClassification.DOCUMENTARY,
            QueryClassification.MIXED,
        } and not self.include_document_evidence:
            raise ValueError("una consulta documental o mixta debe incluir evidencia documental")
        if self.classification == QueryClassification.QUANTITATIVE and self.include_document_evidence:
            raise ValueError("una consulta cuantitativa no debe pedir evidencia documental")
        if operation_set & analytical and self.metric is None:
            self.metric = Metric.NET_SALES_COP
        return self


class EvidenceTopic(str, Enum):
    """Topics supported by the local corpus evidence tags."""

    CONSUMER_PRICE_INDICATIONS = "consumer_price_indications"
    AVAILABILITY_OBSERVATIONS = "availability_observations"
    SMALL_FORMAT_PREFERENCE = "small_format_preference"
    PROMOTION_OBSERVATIONS = "promotion_observations"
    REPORT_CENTER_HIGHEST_DROP = "report_center_highest_drop"
    REPORT_PROMOTION_ESTIMATE = "report_promotion_estimate"
    METHODOLOGY_LIMITS = "methodology_limits"
    UPLOADED_DOCUMENT_FINDINGS = "uploaded_document_findings"


class EvidenceClaimKind(str, Enum):
    OBSERVED_FACT = "observed_fact"
    HYPOTHESIS = "hypothesis"
    LIMITATION = "limitation"


class EvidenceFragment(BaseModel):
    """A retrieved fragment reduced to its ID, locator, text, and safe topic labels."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=200)
    locator: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=8000)
    topics: list[EvidenceTopic] = Field(default_factory=list, max_length=12)


class EvidenceClaim(BaseModel):
    """A concise qualitative claim tied to retrieved evidence IDs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: EvidenceClaimKind
    topic: EvidenceTopic
    text: str = Field(min_length=1, max_length=600)
    evidence_ids: list[str] = Field(min_length=1, max_length=8)

    @field_validator("text")
    @classmethod
    def claims_must_not_repeat_numeric_figures(cls, value: str) -> str:
        if any(character.isdigit() for character in value):
            raise ValueError("las cifras oficiales se renderizan desde el motor, no en los claims")
        return value

    @model_validator(mode="after")
    def citation_ids_must_be_unique(self) -> "EvidenceClaim":
        if len(self.evidence_ids) != len(set(self.evidence_ids)):
            raise ValueError("evidence_ids no puede contener IDs repetidos")
        return self


class ExplanationDraft(BaseModel):
    """Structured qualitative synthesis; citation membership is backend-owned."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    claims: list[EvidenceClaim] = Field(min_length=1, max_length=10)

