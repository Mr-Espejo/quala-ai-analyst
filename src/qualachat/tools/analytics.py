"""Read-only sales and source operations backed by the audited snapshot."""

from dataclasses import replace
from pathlib import Path
from typing import Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

from qualachat.analytics import (
    ALL_VALID_MONTHS, ComparisonResult, QueryValidationError, SalesTotalResult,
    aggregate_sales, brand_catalog, compare_periods,
)
from qualachat.contracts import Dimension, Metric, QueryFilters
from qualachat.documents import EvidenceChunk, retrieve


class MonthRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str = Field(description="Primer mes disponible, inclusive, en formato YYYY-MM.")
    end: str = Field(description="Último mes disponible, inclusive, en formato YYYY-MM.")

    @model_validator(mode="after")
    def validate_bounds(self):
        if self.start not in ALL_VALID_MONTHS or self.end not in ALL_VALID_MONTHS:
            raise ValueError("Los límites deben ser meses disponibles en la fuente.")
        if self.start > self.end:
            raise ValueError("El inicio del intervalo debe preceder o coincidir con el fin.")
        return self


class SalesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Metric = Metric.NET_SALES_COP
    filters: QueryFilters = Field(default_factory=QueryFilters)
    brands: list[str] | None = Field(default=None, min_length=1, max_length=5)
    group_by: list[Dimension] = Field(default_factory=list, max_length=5)
    months: list[str] | None = Field(
        default=None, min_length=1, max_length=len(ALL_VALID_MONTHS),
        description="Meses disponibles en formato YYYY-MM. Selecciona meses explícitos, sin repetir.",
    )
    month_range: MonthRange | None = Field(
        default=None, description="Intervalo inclusivo de meses. Alternativa a months.",
    )
    sort_by: Literal["group", "variation_ascending", "variation_descending"] = "group"


    @model_validator(mode="after")
    def validate_operations(self):
        if self.months is not None and self.month_range is not None:
            raise ValueError("Selecciona los meses con un solo campo, months o month_range.")
        if self.months is not None:
            if not set(self.months) <= set(ALL_VALID_MONTHS):
                raise ValueError("Los meses deben estar disponibles en la fuente.")
            if len(self.months) != len(set(self.months)):
                raise ValueError("Cada mes puede aparecer una sola vez.")
        if self.selected_months is not None and self.sort_by != "group":
            raise ValueError("La variación solo se calcula en la comparación T1/T2.")
        return self

    @property
    def selected_months(self) -> tuple[str, ...] | None:
        if self.months is not None:
            return tuple(sorted(self.months))
        if self.month_range is not None:
            return tuple(month for month in ALL_VALID_MONTHS if self.month_range.start <= month <= self.month_range.end)
        if Dimension.MONTH in self.group_by:
            return ALL_VALID_MONTHS
        return None


def query_sales(
    database: Path,
    query: SalesQuery,
    *,
    brand_scope: Literal["brio", "catalog"] = "brio",
) -> ComparisonResult | SalesTotalResult:
    """Run a sales query inside a trusted backend-owned brand scope.

    The model-proposed brands are ignored in Brío mode. Catalog mode requires
    either an explicit brand selection or grouping by brand; unscoped totals
    across several brands are never produced accidentally.
    """
    if brand_scope == "brio":
        # Do not let a model-proposed brand filter widen Brío mode.
        filters = query.filters.model_copy(update={"brand": None})
        selected_brands = None
        group_by = query.group_by
    elif brand_scope == "catalog":
        if query.brands is not None and query.filters.brand is not None:
            raise QueryValidationError("Usa brands o filters.brand, no ambos a la vez.")
        filters = query.filters
        if query.brands is not None:
            selected_brands = tuple(query.brands)
        elif query.filters.brand is not None:
            selected_brands = (query.filters.brand,)
            filters = query.filters.model_copy(update={"brand": None})
        elif Dimension.BRAND in query.group_by:
            selected_brands = brand_catalog(database)
        else:
            raise QueryValidationError(
                "Indica una marca en filters.brand, una lista brands o agrupa por brand para consultar el catálogo."
            )
        group_by = query.group_by
        if len(selected_brands) > 1 and Dimension.BRAND not in group_by:
            group_by = [*group_by, Dimension.BRAND]
    else:
        raise QueryValidationError("El alcance debe ser brio o catalog.")

    if query.selected_months is not None:
        return aggregate_sales(
            database,
            months=query.selected_months,
            metric=query.metric,
            filters=filters,
            group_by=group_by,
            brands=selected_brands,
        )

    result = compare_periods(
        database,
        metric=query.metric,
        filters=filters,
        group_by=group_by,
        brands=selected_brands,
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
