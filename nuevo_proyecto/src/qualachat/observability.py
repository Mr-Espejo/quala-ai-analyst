"""Safe execution metadata logging for QualaChat.

Only bounded identifiers and outcome metadata are emitted. Prompts, evidence
text, exception messages, provider payloads, and credentials are never accepted
by the trace function.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence

from qualachat.contracts import QueryOperation


_LOGGER = logging.getLogger("qualachat.execution")
_RESULTS = {
    "answered",
    "partial",
    "clarification",
    "out_of_scope",
    "error",
    "success",
    "provider_error",
    "unknown",
}
_ERROR_KINDS = {
    "authentication",
    "transient",
    "provider_request",
    "invalid_output",
    "unknown",
}
_OPERATIONS = {
    "rank_regions",
    "compare_periods",
    "breakdown",
    "search_documents",
    "compare_report",
    "multiple",
    "unknown",
}
_PROVIDERS = {"Gemini", "Gemini vía Kie.ai", "Kie.ai", "unknown"}
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
_EXECUTION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_EVIDENCE_REF_RE = re.compile(r"^ev-[a-fA-F0-9]{12}$")


def _enum_value(value: str | None, allowed: set[str]) -> str:
    return value if isinstance(value, str) and value in allowed else "unknown"


def _safe_model(value: str | None) -> str:
    if not isinstance(value, str) or not _MODEL_RE.fullmatch(value):
        return "unknown"
    # Model labels are operational metadata, but fail closed on key-like values.
    folded = value.casefold()
    if any(marker in folded for marker in ("api_key", "apikey", "secret", "token", "bearer")):
        return "unknown"
    return value


def _safe_operations(value: str | Sequence[str | QueryOperation] | None) -> str:
    if isinstance(value, str):
        operations = value.split(",")
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        operations = [
            item if isinstance(item, str) else getattr(item, "value", None)
            for item in value
        ]
    else:
        return "unknown"
    if not operations or len(operations) > 3 or any(
        not isinstance(item, str)
        or item not in _OPERATIONS - {"multiple", "unknown"}
        for item in operations
    ):
        return "unknown"
    return ",".join(operations)


def _safe_duration(value: int | float) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if value < 0:
        return 0
    return min(int(value), 86_400_000)


def _safe_status(value: int | None) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 400 <= value <= 599:
        return None
    return value


def _safe_evidence_refs(values: Sequence[str] | None) -> list[str]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        return []
    return list(dict.fromkeys(
        item for item in values
        if isinstance(item, str) and _EVIDENCE_REF_RE.fullmatch(item)
    ))[:20]


def log_execution_trace(
    *,
    execution_id: str,
    provider: str | None,
    model: str | None,
    duration_ms: int | float,
    result: str,
    error_kind: str | None,
    error_status: int | None,
    operation: str | Sequence[str | QueryOperation] | None,
    evidence_refs: Sequence[str] | None,
) -> None:
    """Emit one JSON trace record containing only approved execution metadata."""
    safe_execution_id = (
        execution_id if isinstance(execution_id, str) and _EXECUTION_ID_RE.fullmatch(execution_id)
        else "unknown"
    )
    safe_provider = provider if isinstance(provider, str) and provider in _PROVIDERS else "unknown"
    safe_kind = None if error_kind is None else _enum_value(error_kind, _ERROR_KINDS)
    record = {
        "event": "execution_trace",
        "execution_id": safe_execution_id,
        "provider": safe_provider,
        "model": _safe_model(model),
        "duration_ms": _safe_duration(duration_ms),
        "result": _enum_value(result, _RESULTS),
        "error_kind": safe_kind,
        "error_status": _safe_status(error_status),
        "operation": _safe_operations(operation),
        "evidence_refs": _safe_evidence_refs(evidence_refs),
    }
    payload = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    try:
        _LOGGER.info("%s", payload, extra={"execution_trace": record})
    except Exception:
        # Telemetry must never prevent a user response.
        return
