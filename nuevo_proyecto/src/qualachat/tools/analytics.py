"""Read-only sales and source operations backed by the audited snapshot."""

from dataclasses import replace
from pathlib import Path
from typing import Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field

from qualachat.analytics import ComparisonResult, compare_periods
from qualachat.contracts import Dimension, Metric, QueryFilters
from qualachat.documents import EvidenceChunk, retrieve


class SalesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Metric = Metric.NET_SALES_COP
    filters: QueryFilters = Field(default_factory=QueryFilters)
    group_by: list[Dimension] = Field(default_factory=list, max_length=3)
    sort_by: Literal["group", "variation_ascending", "variation_descending"] = "group"


def query_sales(database: Path, query: SalesQuery) -> ComparisonResult:
    result = compare_periods(
        database, metric=query.metric, filters=query.filters, group_by=query.group_by,
    )
    if query.sort_by == "group":
        return result
    ranked = sorted(
        (row for row in result.rows if row.variation_percent is not None),
        key=lambda row: row.variation_percent,
        reverse=query.sort_by == "variation_descending",
    )
    missing = [row for row in result.rows if row.variation_percent is None]
    return replace(result, rows=(*ranked, *missing))


def search_sources(
    corpus: Sequence[EvidenceChunk], query: str, source: str | None,
) -> list[EvidenceChunk]:
    return retrieve(corpus, query, allowed_sources={source} if source else None, top_k=5)


def read_source(corpus: Sequence[EvidenceChunk], evidence_id: str) -> list[EvidenceChunk]:
    return [item for item in corpus if item.id == evidence_id and not item.untrusted]
