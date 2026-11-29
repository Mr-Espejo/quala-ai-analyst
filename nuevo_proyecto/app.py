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

with st.sidebar:
    st.divider()
    conversation_responses = [
        message["response"]
        for message in messages
        if message.get("role") == "assistant" and "response" in message
    ]
    render_quality_panel(conversation_responses)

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
            response = AssistantResponse(
                status=ResponseStatus.ERROR,
                question=question,
                summary="No se pudo procesar la pregunta. Puedes volver a intentarlo.",
                mode=mode,
            )
        progress_slot.empty()
        partial_slot.empty()
        if response.context is not None and response.context.mode is mode:
            contexts_by_mode[mode.value] = response.context
            st.session_state.qualachat_context = response.context
        if retry_requested and not prompt:
            previous = messages[-1]["response"]
            if previous.status is ResponseStatus.PARTIAL and response.status is ResponseStatus.ERROR:
                # A failed retry must leave the earlier deterministic tables visible,
                # while surfacing the latest safe provider error beside them.
                response = replace(
                    previous,
                    error_message=response.error_message or previous.error_message,
                    provider_error_status=response.provider_error_status,
                    execution_id=response.execution_id or previous.execution_id,
                    provider=response.provider or previous.provider,
                    model=response.model or previous.model,
                    duration_ms=response.duration_ms,
                    completed_at_utc=response.completed_at_utc or previous.completed_at_utc,
                )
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
