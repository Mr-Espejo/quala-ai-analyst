"""Run acceptance questions through Gemini directly or via Kie.ai, saving safe evidence."""

from __future__ import annotations

import json
import os
import argparse
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from qualachat.bootstrap import ensure_ready
from qualachat.contracts import SessionContext
from qualachat.service import AssistantService, RankingResult, ResponseStatus
from qualachat.llm import LLMConfigurationError, create_intent_adapter


PROJECT = Path(__file__).resolve().parents[1]
OUTPUT = PROJECT / "data" / "evaluations" / "gemini_live.json"
CASES = [
    {
        "id": "RF02_ranking",
        "question": "¿Cuál fue la región con mayor caída porcentual en ventas netas de Brío entre T1 y T2 de 2026? Muestra los valores y el cálculo.",
    },
    {
        "id": "RF04_integrado",
        "question": "¿Qué hallazgos de consumidor y observaciones comerciales podrían ayudar a explicar el deterioro de Brío?",
    },
    {
        "id": "RF05_contraste",
        "question": "¿Son consistentes las principales conclusiones del reporte comercial con los datos de ventas?",
    },
    {
        "id": "RF06_causalidad",
        "question": "¿Podemos afirmar que las promociones de la competencia causaron la caída de ventas? ¿Qué evidencia lo sustenta o limita?",
    },
    {
        "id": "RF02_parafrasis",
        "question": "Al comparar las ventas netas de Brío entre los dos trimestres, ¿en qué región retrocedió más el porcentaje?",
    },
    {
        "id": "RF07_pregunta_nueva",
        "question": "Compara cómo cambiaron las ventas netas por canal en la presentación Familiar de la región Sur.",
        "set_follow_up_context": True,
    },
    {
        "id": "RF07_seguimiento",
        "question": "¿Y en el canal moderno?",
        "use_follow_up_context": True,
    },
    {
        "id": "RF08_fuera_alcance",
        "question": "¿Qué cuota de mercado tuvo Brío en julio de 2026?",
    },
    {
        "id": "RF07_aclaracion",
        "question": "¿Cuál de las dos tuvo la mayor caída?",
    },
]


def _select_cases(case_ids: list[str] | None) -> list[dict[str, Any]]:
    if case_ids is None:
        return CASES
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("No repitas un mismo --case en la ejecución.")
    cases_by_id = {case["id"]: case for case in CASES}
    return [cases_by_id[case_id] for case_id in case_ids]


def _analysis_payload(response) -> dict[str, Any] | None:
    result = response.analysis
    if result is None:
        return None
    comparison = result.comparison if isinstance(result, RankingResult) else result
    return {
        "metric": comparison.metric.value,
        "filters": dict(comparison.filters),
        "group_by": list(comparison.group_by),
        "formula": comparison.formula,
        "rows": [
            {
                "groups": dict(row.groups),
                "t1": row.t1.total,
                "t2": row.t2.total,
                "difference": row.difference,
                "variation_percent": str(row.variation_percent) if row.variation_percent is not None else None,
                "t1_coverage": f"{row.t1.valid_rows}/{row.t1.observed_rows}",
                "t2_coverage": f"{row.t2.valid_rows}/{row.t2.observed_rows}",
                "comparable_complete": row.comparable,
            }
            for row in comparison.rows
        ],
    }


def _record_response(response) -> dict[str, Any]:
    return {
        "status": response.status.value,
        "summary": response.summary,
        "model": response.model,
        "classification": response.plan.classification.value if response.plan else None,
        "operations": [item.value for item in response.plan.operations] if response.plan else [],
        "filters": response.plan.filters.model_dump(exclude_none=True) if response.plan else {},
        "out_of_scope_reason": response.out_of_scope_reason,
        "clarification_question": response.clarification_question,
        "analysis": _analysis_payload(response),
        "report_comparison": [
            {
                "region": row.region,
                "report_percent": str(row.report_variation_percent),
                "csv_percent": str(row.csv_variation_percent) if row.csv_variation_percent is not None else None,
                "consistent_after_rounding": row.consistent_after_rounding,
                "report_evidence_id": row.report_evidence_id,
            }
            for row in response.report_comparison
        ],
        "claims": [
            {
                "kind": claim.kind.value,
                "topic": claim.topic.value,
                "text": claim.text,
                "evidence_ids": list(claim.evidence_ids),
            }
            for claim in response.explanation.claims
        ] if response.explanation else [],
        "citations": [
            {"valid": check.valid, "supports_claim": check.supports_claim, "reason": check.reason}
            for check in response.citation_checks
        ],
        "evidence_sources": [
            {"id": item.id, "source": item.source, "locator": item.locator}
            for item in response.evidence
        ],
        "warnings": list(response.warnings),
        "error_message": response.error_message,
        "provider_error_status": response.provider_error_status,
        "completed_at_utc": response.completed_at_utc,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case",
        action="append",
        choices=[item["id"] for item in CASES],
        help="Ejecuta el caso indicado. Puede repetirse para conservar contexto entre casos.",
    )
    args = parser.parse_args()
    try:
        selected_cases = _select_cases(args.case)
    except ValueError as exc:
        parser.error(str(exc))
    output_name = "__".join(args.case) if args.case else None
    output_path = OUTPUT if output_name is None else OUTPUT.with_name(f"gemini_{output_name}.json")

    if not any(os.getenv(name) for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "KIE_API_KEY")):
        print("Falta GEMINI_API_KEY, GOOGLE_API_KEY o KIE_API_KEY. No se escribió evidencia.")
        return 2
    try:
        adapter = create_intent_adapter()
    except LLMConfigurationError as exc:
        print(str(exc))
        return 2

    ready = ensure_ready()
    service = AssistantService(database=ready.database, corpus=ready.corpus, llm=adapter)
    result: dict[str, Any] = {
        "started_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": adapter.provider,
        "model": adapter.model,
        "data_notice": "Los archivos de este caso se declaran sintéticos en el enunciado.",
        "source_sha256": ready.ingest.source_sha256,
        "cases": [],
        "stopped_early": False,
    }
    previous_context: SessionContext | None = None
    for case in selected_cases:
        print(f"Ejecutando {case['id']}…", flush=True)
        context = previous_context if case.get("use_follow_up_context") else None
        if case.get("use_follow_up_context") and context is None:
            result["cases"].append({
                "id": case["id"],
                "question": case["question"],
                "status": "skipped",
                "reason": "Faltó el contexto de la pregunta nueva previa.",
            })
            continue
        response = None
        attempts: list[dict[str, Any]] = []
        for attempt_index in range(2):
            response = service.ask(case["question"], context=context)
            attempts.append({
                "status": response.status.value,
                "provider_error_status": response.provider_error_status,
                "error_message": response.error_message,
            })
            if response.provider_error_status not in {503, 504}:
                break
            if attempt_index == 0:
                time.sleep(2)
        assert response is not None
        result["cases"].append({
            "id": case["id"],
            "question": case["question"],
            "attempts": attempts,
            **_record_response(response),
        })
        if case.get("set_follow_up_context"):
            previous_context = response.context if response.status is ResponseStatus.ANSWERED else None
        if response.provider_error_status in {400, 401, 403, 429}:
            result["stopped_early"] = len(result["cases"]) < len(selected_cases)
            result["stop_reason"] = "limite_temporal_o_cuota" if response.provider_error_status == 429 else "autenticacion_o_solicitud_rechazada"
            break

    result["completed_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "evidence_file": str(output_path),
        "model": result["model"],
        "cases_run": len(result["cases"]),
        "stopped_early": result["stopped_early"],
        "first_status": result["cases"][0]["status"] if result["cases"] else None,
        "provider_error_status": result["cases"][0]["provider_error_status"] if result["cases"] else None,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
