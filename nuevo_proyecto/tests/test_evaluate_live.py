from __future__ import annotations

from types import SimpleNamespace

import pytest

from scripts.evaluate_live import CASES, _record_response, _select_cases


def test_select_cases_defaults_to_the_full_acceptance_battery() -> None:
    assert _select_cases(None) is CASES


def test_select_cases_preserves_requested_order_for_follow_up_context() -> None:
    selected = _select_cases(["RF07_pregunta_nueva", "RF07_seguimiento"])

    assert [case["id"] for case in selected] == [
        "RF07_pregunta_nueva",
        "RF07_seguimiento",
    ]
    assert selected[1]["use_follow_up_context"] is True


def test_select_cases_rejects_duplicate_scenarios() -> None:
    with pytest.raises(ValueError, match="No repitas"):
        _select_cases(["RF08_fuera_alcance", "RF08_fuera_alcance"])


def test_record_response_keeps_specific_out_of_scope_reason() -> None:
    response = SimpleNamespace(
        status=SimpleNamespace(value="out_of_scope"),
        summary="Faltan datos para esa consulta.",
        model="test-model",
        plan=None,
        analysis=None,
        report_comparison=(),
        explanation=None,
        citation_checks=(),
        evidence=(),
        warnings=(),
        error_message=None,
        provider_error_status=None,
        out_of_scope_reason="No hay datos de cuota de mercado ni de julio.",
        clarification_question=None,
        completed_at_utc="2026-11-27T00:00:00+00:00",
    )

    record = _record_response(response)

    assert record["out_of_scope_reason"] == "No hay datos de cuota de mercado ni de julio."
