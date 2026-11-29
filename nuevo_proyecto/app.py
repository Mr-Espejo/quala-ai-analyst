from __future__ import annotations

from dataclasses import replace
import hashlib

import streamlit as st

from qualachat.analytics import brand_catalog
from qualachat.bootstrap import ensure_ready
from qualachat.contracts import ChatMode, SessionContext
from qualachat.documents import extract_uploaded_document
from qualachat.llm import check_provider_connection, configured_provider
from qualachat.service import AssistantResponse, AssistantService, ResponseStatus
from qualachat.ui import render_quality_panel, render_response


st.set_page_config(
    page_title="QualaChat",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    [data-testid="stAppDeployButton"],
    [data-testid="stDeployButton"],
    .stAppDeployButton {
        display: none !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner="Preparando ventas y documentos…")
def _load_resources():
    return ensure_ready()


def _remove_uploaded_document() -> None:
    version = st.session_state.get("qualachat_upload_widget_version", 0)
    st.session_state.pop("qualachat_uploaded_document", None)
    st.session_state.pop(f"qualachat_document_upload_{version}", None)
    st.session_state["qualachat_upload_widget_version"] = version + 1


def _merge_partial_retry(previous: AssistantResponse, current: AssistantResponse) -> AssistantResponse:
    evidence_by_id = {item.id: item for item in previous.evidence}
    evidence_by_id.update({item.id: item for item in current.evidence})
    return replace(
        previous,
        status=ResponseStatus.PARTIAL,
        summary=current.summary or previous.summary,
        analysis=current.analysis or previous.analysis,
        additional_analyses=current.additional_analyses or previous.additional_analyses,
        report_comparison=current.report_comparison or previous.report_comparison,
        evidence=tuple(evidence_by_id.values()),
        explanation=current.explanation or previous.explanation,
        citation_checks=current.citation_checks or previous.citation_checks,
        tool_steps=tuple(dict.fromkeys((*previous.tool_steps, *current.tool_steps))),
        warnings=tuple(dict.fromkeys((*previous.warnings, *current.warnings))),
        error_message=current.error_message or previous.error_message,
        provider_error_status=current.provider_error_status or previous.provider_error_status,
        context=current.context or previous.context,
        provider=current.provider or previous.provider,
        model=current.model or previous.model,
        execution_id=current.execution_id or previous.execution_id,
        duration_ms=current.duration_ms or previous.duration_ms,
        completed_at_utc=current.completed_at_utc or previous.completed_at_utc,
        mode=current.mode,
    )


st.session_state.setdefault("qualachat_upload_widget_version", 0)

MODE_LABELS = {
    ChatMode.BRIO.value: "Brío",
    ChatMode.COMPARE_BRANDS.value: "Comparar marcas",
}
mode_key = st.sidebar.radio(
    "Modo de análisis",
    options=tuple(MODE_LABELS),
    format_func=lambda value: MODE_LABELS[value],
    key="qualachat_mode_selector",
)
mode = ChatMode(mode_key)

if "qualachat_messages_by_mode" not in st.session_state:
    st.session_state.qualachat_messages_by_mode = {
        ChatMode.BRIO.value: st.session_state.get("qualachat_messages", []),
        ChatMode.COMPARE_BRANDS.value: [],
    }
messages_by_mode = st.session_state.qualachat_messages_by_mode
messages_by_mode.setdefault(ChatMode.BRIO.value, [])
messages_by_mode.setdefault(ChatMode.COMPARE_BRANDS.value, [])

if "qualachat_contexts_by_mode" not in st.session_state:
    legacy_context = st.session_state.get("qualachat_context", SessionContext())
    st.session_state.qualachat_contexts_by_mode = {
        ChatMode.BRIO.value: legacy_context,
        ChatMode.COMPARE_BRANDS.value: SessionContext(mode=ChatMode.COMPARE_BRANDS),
    }
contexts_by_mode = st.session_state.qualachat_contexts_by_mode
for chat_mode in ChatMode:
    contexts_by_mode.setdefault(chat_mode.value, SessionContext(mode=chat_mode))

if "qualachat_retries_by_mode" not in st.session_state:
    legacy_retry = st.session_state.get("qualachat_retry")
    st.session_state.qualachat_retries_by_mode = (
        {ChatMode.BRIO.value: legacy_retry} if legacy_retry is not None else {}
    )
retries_by_mode = st.session_state.qualachat_retries_by_mode
messages = messages_by_mode[mode.value]
context = contexts_by_mode[mode.value]
# Keep the original keys as aliases for existing Streamlit sessions and callers.
st.session_state.qualachat_messages = messages
st.session_state.qualachat_context = context
st.session_state.qualachat_retry = retries_by_mode.get(mode.value)


with st.sidebar:
    st.header("Paquete cargado")
    try:
        resources = _load_resources()
        st.success(f"Ventas listas · {resources.ingest.row_count:,} filas fuente".replace(",", "."))
        st.caption(f"Documentos indexados: {len(resources.corpus)} fragmentos")
        st.caption(f"CSV SHA-256: `{resources.ingest.source_sha256}`")
        if mode is ChatMode.COMPARE_BRANDS:
            st.caption("Marcas del CSV: " + ", ".join(brand_catalog(resources.database)))
    except Exception:
        st.error("No se pudo preparar el paquete local. Revisa data/sources y ejecuta scripts/ingest.py.")
        st.stop()

    st.divider()
    st.subheader("Investigación nueva")
    upload_key = f"qualachat_document_upload_{st.session_state.qualachat_upload_widget_version}"
    uploaded_file = st.file_uploader(
        "Sube un PDF o DOCX",
        type=["pdf", "docx"],
        accept_multiple_files=False,
        key=upload_key,
        help="El archivo y sus fragmentos viven solo en esta sesión; máximo 20 MiB.",
    )
    if uploaded_file is not None:
        uploaded_bytes = uploaded_file.getvalue()
        upload_digest = hashlib.sha256(uploaded_bytes).hexdigest()
        current_document = st.session_state.get("qualachat_uploaded_document")
        if current_document is None or current_document.get("sha256") != upload_digest:
            try:
                chunks = tuple(extract_uploaded_document(uploaded_file.name, uploaded_bytes))
                st.session_state.qualachat_uploaded_document = {
                    "name": uploaded_file.name,
                    "sha256": upload_digest,
                    "bytes": uploaded_bytes,
                    "chunks": chunks,
                    "error": None,
                }
            except ValueError as exc:
                st.session_state.qualachat_uploaded_document = {
                    "name": uploaded_file.name,
                    "sha256": upload_digest,
                    "chunks": (),
                    "error": str(exc),
                }
    current_document = st.session_state.get("qualachat_uploaded_document")
    if current_document:
        if current_document.get("error"):
            st.error(f"No se procesó {current_document['name']}: {current_document['error']}")
        else:
            st.success(f"Procesado · {len(current_document['chunks'])} fragmentos disponibles")
            st.caption(current_document["name"])
        st.button(
            "Retirar documento",
            key="qualachat_remove_uploaded_document",
            on_click=_remove_uploaded_document,
            use_container_width=True,
        )
    else:
        st.caption("No hay una investigación nueva en esta sesión.")

    st.divider()
    provider = configured_provider()
    if provider == "Gemini":
        st.success("Gemini configurado para esta sesión")
    elif provider == "Kie.ai":
        st.success("Gemini configurado mediante Kie.ai")
    else:
        st.info("Configura GEMINI_API_KEY/GOOGLE_API_KEY o KIE_API_KEY para habilitar el chat.")
    if provider:
        if st.button("Comprobar proveedor", width="stretch"):
            with st.spinner("Enviando una consulta de prueba…"):
                st.session_state.qualachat_provider_check = check_provider_connection()
        result = st.session_state.get("qualachat_provider_check")
        if result is None:
            st.caption("Conexión sin comprobar. La comprobación usa una solicitud del modelo.")
        else:
            level, message = result
            getattr(st, level)(message)
    if st.button("Limpiar conversación", use_container_width=True):
        messages_by_mode[mode.value] = []
        contexts_by_mode[mode.value] = SessionContext(mode=mode)
        retries_by_mode.pop(mode.value, None)
        st.session_state.qualachat_messages = messages_by_mode[mode.value]
        st.session_state.qualachat_context = contexts_by_mode[mode.value]
        st.session_state.pop("qualachat_retry", None)
        st.rerun()

st.title(f"QualaChat · {MODE_LABELS[mode.value]}")
if mode is ChatMode.BRIO:
    st.caption("Consulta el desempeño de Brío y contrasta los resultados con la evidencia del paquete.")
else:
    st.caption("Compara las marcas disponibles en el CSV. El reporte y la investigación del paquete corresponden a Brío.")

if not messages:
    with st.chat_message("assistant"):
        if mode is ChatMode.BRIO:
            st.markdown("Puedo comparar **T1 (enero–marzo)** con **T2 (abril–junio)**, desglosar por canal o presentación y revisar qué respaldan los documentos.")
            st.caption("Prueba: «¿Cuál región tuvo la mayor caída y qué dice el reporte?»")
            st.caption("Después puedes continuar con «¿Y en el canal moderno?»")
        else:
            st.markdown("Puedo comparar marcas por venta neta en COP o unidades, con desglose por región, canal o presentación.")
            st.caption("Prueba: «¿Brío cayó más que Luma entre T1 y T2?» y luego «¿Y si lo medimos en unidades en el canal moderno?»")

for message in messages:
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            render_response(message["response"])

render_quality_panel()

retry = retries_by_mode.get(mode.value)
retry_requested = retry is not None and bool(messages) and st.button("Reintentar última pregunta")
prompt_label = (
    "Pregunta sobre ventas y evidencia de Brío…"
    if mode is ChatMode.BRIO else "Pregunta sobre las marcas del CSV…"
)
prompt = (st.chat_input(prompt_label) or "").strip()
if prompt:
    messages.append({"role": "user", "content": prompt})
    retry = (prompt, context)
    retries_by_mode[mode.value] = retry
    st.session_state.qualachat_retry = retry
    with st.chat_message("user"):
        st.markdown(prompt)

if prompt or retry_requested:
    question, original_context = retry
    progress_state = {"partial_response": None}
    with st.chat_message("assistant"):
        progress_slot = st.empty()
        partial_slot = st.empty()

        def show_progress(update) -> None:
            # ProgressUpdate.message is a user-safe summary. Internal node
            # names, tool calls, and tool arguments are never rendered here.
            message = getattr(update, "message", "")
            if message:
                progress_slot.info(message)
            partial_response = getattr(update, "partial_response", None)
            if partial_response is not None:
                if (
                    partial_response.analysis is not None
                    or partial_response.additional_analyses
                    or partial_response.report_comparison
                    or partial_response.evidence
                    or partial_response.explanation
                ):
                    progress_state["partial_response"] = partial_response
                with partial_slot.container():
                    render_response(partial_response)

        try:
            active_document = st.session_state.get("qualachat_uploaded_document")
            session_corpus = (
                *resources.corpus,
                *(active_document.get("chunks", ()) if active_document else ()),
            )
            service = AssistantService(database=resources.database, corpus=session_corpus, agentic=True)
            progress_slot.caption("Preparando respuesta…")
            ask_options = {"context": original_context, "on_progress": show_progress}
            if mode is not ChatMode.BRIO:
                ask_options["mode"] = mode
            response = service.ask(question, **ask_options)
        except Exception:
            progress_partial_response = progress_state["partial_response"]
            if progress_partial_response is not None:
                response = replace(
                    progress_partial_response,
                    status=ResponseStatus.PARTIAL,
                    summary=(
                        progress_partial_response.summary
                        or "El cálculo está listo; la síntesis documental quedó pendiente."
                    ),
                    error_message=(
                        "No se completó la síntesis y validación de la evidencia. "
                        "Puedes reintentar esta pregunta sin duplicarla en el historial."
                    ),
                    context=progress_partial_response.context or original_context,
                    mode=mode,
                )
            else:
                response = AssistantResponse(
                    status=ResponseStatus.ERROR,
                    question=question,
                    summary="No se pudo procesar la pregunta. Puedes volver a intentarlo.",
                    mode=mode,
                )
        progress_partial_response = progress_state["partial_response"]
        if progress_partial_response is not None and response.status is ResponseStatus.ERROR:
            response = replace(
                progress_partial_response,
                status=ResponseStatus.PARTIAL,
                error_message=(
                    response.error_message
                    or "No se completó la síntesis y validación de la evidencia. "
                    "Puedes reintentar esta pregunta sin duplicarla en el historial."
                ),
                provider_error_status=response.provider_error_status,
                context=progress_partial_response.context or original_context,
                mode=mode,
            )
        elif progress_partial_response is not None and response.status in {
            ResponseStatus.ANSWERED,
            ResponseStatus.PARTIAL,
        }:
            evidence_by_id = {item.id: item for item in progress_partial_response.evidence}
            evidence_by_id.update({item.id: item for item in response.evidence})
            response = replace(
                response,
                analysis=response.analysis or progress_partial_response.analysis,
                additional_analyses=(
                    response.additional_analyses or progress_partial_response.additional_analyses
                ),
                report_comparison=(
                    response.report_comparison or progress_partial_response.report_comparison
                ),
                evidence=tuple(evidence_by_id.values()),
                tool_steps=tuple(dict.fromkeys((
                    *progress_partial_response.tool_steps,
                    *response.tool_steps,
                ))),
                warnings=tuple(dict.fromkeys((
                    *progress_partial_response.warnings,
                    *response.warnings,
                ))),
                execution_id=response.execution_id or progress_partial_response.execution_id,
                provider=response.provider or progress_partial_response.provider,
                model=response.model or progress_partial_response.model,
            )
        progress_slot.empty()
        partial_slot.empty()
        if response.context is not None and response.context.mode is mode:
            contexts_by_mode[mode.value] = response.context
            st.session_state.qualachat_context = response.context
        if retry_requested and not prompt:
            previous = messages[-1]["response"]
            if (
                previous.status is ResponseStatus.PARTIAL
                and response.status in {ResponseStatus.ERROR, ResponseStatus.PARTIAL}
            ):
                response = _merge_partial_retry(previous, response)
            messages[-1]["response"] = response
        else:
            messages.append({"role": "assistant", "response": response})
        if response.status in (ResponseStatus.ERROR, ResponseStatus.PARTIAL):
            retries_by_mode[mode.value] = retry
            st.session_state.qualachat_retry = retry
        else:
            retries_by_mode.pop(mode.value, None)
            st.session_state.pop("qualachat_retry", None)
        st.session_state.qualachat_messages = messages
    st.rerun()
