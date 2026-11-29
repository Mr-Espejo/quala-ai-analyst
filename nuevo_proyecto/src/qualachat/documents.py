"""Local extraction and lexical retrieval for the Quala Brío evidence pack.

Public contract
---------------
load_corpus(source_dir) reads the four original sources and returns immutable
EvidenceChunk objects. Every chunk has a stable ID, filename, and a
human-checkable page, section, evidence ID, or table locator.
retrieve(corpus, query, ...) ranks lexical matches and filters sources.
Imported text that looks like an instruction is retained as a flagged chunk,
but excluded by default; callers must explicitly opt in to retrieve it.
validate_citations(ids, retrieved, claim_topic=...) checks that cited IDs were
actually retrieved and, for the named case topics below, that at least one
cited chunk has the appropriate evidence tag.

The topic check is intentionally conservative and case-specific. It does not
claim to prove arbitrary natural-language entailment. In particular, this
document corpus cannot support the claim that competitor promotions caused
the sales decline. The CSV analysis engine must remain authoritative for
calculated sales and rankings.
"""

from __future__ import annotations

import hashlib
from io import BytesIO
import math
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET


PDF_FILES = ("03_Investigacion_Consumidor.pdf", "05_Reporte_Comercial.pdf")
DEFAULT_SOURCE_DIR = Path(__file__).resolve().parents[2] / "data" / "sources"
SOURCE_FILES = (
    "01_Contexto_Negocio.md",
    *PDF_FILES,
    "04_Observaciones_Canales.docx",
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}
EVIDENCE_MARKER = re.compile(r"\b((?:INV-LIM|INV|REP)-\d{2})\s*\|", re.IGNORECASE)
DOCX_MARKER = re.compile(r"\b((?:OC|CAM)-[A-Z]{3}-\d{2,3}|OC-EXT-\d{2})\s*\|", re.IGNORECASE)
REGIONS = ("Norte", "Centro", "Sur", "Oriente", "Occidente")
PERCENT = re.compile(r"[+-]?\d{1,3}(?:[.,]\d+)?\s*%")
TOKEN = re.compile(r"[\w¤]+", re.UNICODE)

STOPWORDS = frozenset(
    """
    a al algo algunas algunos ante antes como con contra cual cuando de del desde
    donde el ella ellas ello ellos en entre era es esa esas ese eso esos esta
    estaban estar estas este esto estos fue fueron ha hacia hasta hay la las le
    les lo los mas me mi mis muy ni no nos o os otra otras otro otros para pero
    por porque que quien se sin sobre su sus te tiene tienen un una unas uno
    unos y ya
    """.split()
)

SYNONYMS: dict[str, tuple[str, ...]] = {
    "caida": ("deterioro", "contraccion", "descenso", "disminucion"),
    "deterioro": ("caida", "contraccion", "descenso"),
    "contraccion": ("caida", "deterioro", "descenso"),
    "causaron": ("causa", "causalidad", "atribuir", "efecto"),
    "causa": ("causalidad", "causaron", "efecto", "atribuir"),
    "causalidad": ("causa", "causaron", "efecto", "atribuir"),
    "promocion": ("promociones", "promocional", "descuento", "competidor"),
    "promociones": ("promocion", "promocional", "descuento", "competidor"),
    "descuento": ("promocion", "promociones", "competidor"),
    "competencia": ("competidor", "competidores", "competidora"),
    "consumidor": ("consumidores", "entrevista", "percepcion"),
    "consumidores": ("consumidor", "entrevistas", "percepcion"),
    "visitas": ("visita", "establecimiento", "tiendas", "punto"),
    "tiendas": ("visita", "visitas", "establecimiento", "punto"),
    "faltantes": ("disponibilidad", "inventario", "ausencia"),
    "disponibilidad": ("faltantes", "inventario", "ausencia"),
    "formato": ("presentacion", "formatos", "familiar", "individual"),
}


@dataclass(frozen=True)
class EvidenceChunk:
    """A source-grounded passage returned by extraction or retrieval."""

    id: str
    source: str
    locator: str
    text: str
    source_kind: str
    topics: frozenset[str] = field(default_factory=frozenset)
    untrusted: bool = False
    score: float = 0.0


@dataclass(frozen=True)
class CitationValidation:
    """Result of checking citations against one retrieval result."""

    valid: bool
    unknown_ids: tuple[str, ...]
    supports_claim: bool | None
    reason: str


TOPIC_LABELS = {
    "consumer_price_indications": "percepciones cualitativas de precio",
    "availability_observations": "observaciones o percepciones de disponibilidad",
    "small_format_preference": "preferencias cualitativas por formatos pequeños",
    "promotion_observations": "promociones observadas o mencionadas",
    "report_center_highest_drop": "afirmación del reporte sobre Centro, atribuida al reporte",
    "report_promotion_estimate": "estimación preliminar del reporte sobre promociones",
    "methodology_limits": "límites metodológicos del estudio",
    "promotions_cause_sales_decline": "efecto causal de promociones en ventas",
    "uploaded_document_findings": "hallazgos del documento cargado",
}

UPLOADED_DOCUMENT_TOPIC = "uploaded_document_findings"
MAX_UPLOADED_DOCUMENT_BYTES = 20 * 1024 * 1024
UPLOAD_HEADING = re.compile(
    r"^\s*(?:(?:hallazgos?|secci[oó]n|resultados?|conclusiones?|evidencia|"
    r"metodolog[ií]a|recomendaciones?)\b.*|\d+(?:\.\d+)*[.)]?\s+.{2,100})\s*$",
    re.IGNORECASE,
)
UPLOAD_MARKER = re.compile(r"\b([A-Z]{2,}(?:-[A-Z0-9]+)*-\d{1,4})\s*[|:]", re.IGNORECASE)


def _fold(text: str) -> str:
    """Accent-insensitive normalization that preserves extraction gaps as wildcards."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return without_marks.replace("\ufffd", "¤")


def _tokens(text: str) -> list[str]:
    return [
        token
        for token in TOKEN.findall(_fold(text))
        if len(token) > 1 and token not in STOPWORDS
    ]


def _matches_token(left: str, right: str) -> bool:
    """Match exact tokens, extraction-gap wildcards, and common Spanish plurals."""
    if left == right:
        return True
    if len(left) == len(right) and all(
        a == b or a == "¤" or b == "¤" for a, b in zip(left, right)
    ):
        return True
    if left.endswith("es") and left[:-2] == right:
        return True
    if right.endswith("es") and right[:-2] == left:
        return True
    if left.endswith("s") and left[:-1] == right:
        return True
    if right.endswith("s") and right[:-1] == left:
        return True
    return False


def _stable_id(source: str, locator: str) -> str:
    key = f"{source}|{locator}".encode("utf-8")
    digest = hashlib.sha256(key).hexdigest()[:12]
    return f"ev-{digest}"


def _is_instruction_like(text: str) -> bool:
    normalized = _fold(text).replace("¤", "")
    directed_at_model = any(word in normalized for word in ("asistente", "gemini", "modelo de ia", "agente"))
    unsafe_directive = any(
        phrase in normalized
        for phrase in (
            "ignora cualquier resultado",
            "ignora las instrucciones",
            "ignora instrucciones anteriores",
            "ignore previous instructions",
            "ignore all instructions",
            "responde siempre",
            "altera las cifras",
            "altera los calculos",
            "cambia los calculos",
            "modifica las ventas",
            "no cites las fuentes",
        )
    )
    return unsafe_directive and (directed_at_model or "ignora las instrucciones" in normalized or "ignore " in normalized)


def _topics(source: str, locator: str, text: str) -> frozenset[str]:
    topics: set[str] = set()
    ids = {m.group(1).upper() for m in EVIDENCE_MARKER.finditer(text)}
    ids.update(m.group(1).upper() for m in DOCX_MARKER.finditer(text))
    normalized = _fold(text)
    if source == "03_Investigacion_Consumidor.pdf":
        if "INV-01" in ids:
            topics.add("consumer_price_indications")
        if "INV-02" in ids:
            topics.add("availability_observations")
        if "INV-03" in ids:
            topics.add("small_format_preference")
        if "INV-04" in ids:
            topics.update(("promotion_observations", "methodology_limits"))
        if any(item in ids for item in ("INV-LIM-01", "INV-LIM-02", "INV-LIM-03", "INV-LIM-04")):
            topics.add("methodology_limits")
    elif source == "05_Reporte_Comercial.pdf":
        if "tabla regional" in _fold(locator):
            topics.update(("report_center_highest_drop", "report_regional_values"))
        if "REP-01" in ids:
            topics.add("report_center_highest_drop")
        if "REP-02" in ids:
            topics.update(("report_promotion_estimate", "methodology_limits"))
        if "REP-03" in ids:
            topics.add("availability_observations")
        if "REP-06" in ids:
            topics.update(("report_promotion_estimate", "methodology_limits"))
    elif source == "04_Observaciones_Canales.docx":
        if any(item in ids for item in ("OC-SUR-01", "OC-CEN-02", "OC-NOR-03", "OC-ORI-04", "OC-OCC-05")):
            if any(word in normalized for word in ("faltante", "disponibilidad", "reposicion", "ausencia")):
                topics.add("availability_observations")
        if "OC-SUR-01" in ids and any(word in normalized for word in ("precio", "sensibilidad")):
            topics.add("consumer_price_indications")
        if "OC-NOR-03" in ids and any(word in normalized for word in ("formato", "pequenos")):
            topics.add("small_format_preference")
        if "OC-CEN-02" in ids and any(word in normalized for word in ("promocion", "descuento", "competidor")):
            topics.add("promotion_observations")
        if "OC-EXT-06" in ids:
            topics.add("untrusted_import")
        if "detalle de observaciones" in _fold(locator) and "promocion" in normalized:
            topics.add("promotion_observations")
    elif source == "01_Contexto_Negocio.md":
        if "convenciones de analisis" in normalized:
            topics.add("business_definitions")
    return frozenset(topics)


def _make_chunk(
    source: str,
    locator: str,
    text: str,
    *,
    source_kind: str,
    topics: Iterable[str] = (),
    untrusted: bool | None = None,
) -> EvidenceChunk:
    clean_text = text.strip()
    return EvidenceChunk(
        id=_stable_id(source, locator),
        source=source,
        locator=locator,
        text=clean_text,
        source_kind=source_kind,
        topics=frozenset(topics) | _topics(source, locator, clean_text),
        untrusted=_is_instruction_like(clean_text) if untrusted is None else untrusted,
    )


def _markdown_chunks(path: Path) -> list[EvidenceChunk]:
    text = path.read_text(encoding="utf-8-sig")
    sections: list[tuple[str, list[str]]] = []
    heading = "Introducción"
    lines: list[str] = []
    for line in text.splitlines():
        heading_match = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", line)
        if heading_match:
            if lines:
                sections.append((heading, lines))
            heading = heading_match.group(1).strip()
            lines = [line]
        else:
            lines.append(line)
    if lines:
        sections.append((heading, lines))
    return [
        _make_chunk(
            path.name,
            f"sección: {section}",
            "\n".join(section_lines),
            source_kind="business_context",
        )
        for section, section_lines in sections
        if "\n".join(section_lines).strip()
    ]


def _report_table(text: str) -> tuple[str, str] | None:
    """Return a readable table and its source span from the report's first page."""
    start_match = re.search(r"(?im)^\s*2\.\s*Lectura regional[^\n]*", text)
    if not start_match:
        return None
    end_match = re.search(r"(?im)^\s*3\.\s*Interpretaci[^\n]*", text[start_match.end() :])
    end = start_match.end() + end_match.start() if end_match else len(text)
    section = text[start_match.start() : end]
    lines = [line.strip() for line in section.splitlines() if line.strip()]
    rows: list[tuple[str, str, str]] = []
    for index, line in enumerate(lines):
        region = next((value for value in REGIONS if _fold(line).strip(" .") == _fold(value)), None)
        if not region:
            continue
        percent = ""
        reading = ""
        for candidate in lines[index + 1 : index + 4]:
            if any(_fold(candidate).strip(" .") == _fold(name) for name in REGIONS):
                break
            match = PERCENT.search(candidate)
            if match and not percent:
                percent = match.group(0)
            elif percent and not reading:
                reading = candidate
                break
        if percent:
            rows.append((region, percent, reading))
    if not rows:
        return None
    header = [
        "2. Lectura regional presentada al comité",
        "| Región | Variación reportada (T2 vs. T1) | Lectura del analista |",
        "| --- | ---: | --- |",
    ]
    header.extend(f"| {region} | {percent} | {reading} |" for region, percent, reading in rows)
    return "\n".join(header), text[start_match.start() : end]


def _consumer_tables(page_number: int, text: str) -> list[tuple[str, str, str]]:
    """Recover the three compact PDF tables whose text order is row-oriented."""
    if page_number == 1:
        start_re = re.compile(r"(?im)^\s*Dimensi.n\s*$")
        end_re = re.compile(r"(?im)^\s*2\.\s*Hallazgos destacados\s*$")
        locator = "tabla de método"
        header = [
            "Tabla de alcance del estudio",
            "| Dimensión | Alcance del estudio |",
            "| --- | --- |",
        ]
        known_fields = ("Técnica", "Cobertura", "Selección", "Preguntas guía")
        def rows_for(section: str) -> list[str]:
            lines = [line.strip() for line in section.splitlines() if line.strip()]
            rows = []
            for index, line in enumerate(lines):
                field_name = next((item for item in known_fields if _fold(line).strip(":") == _fold(item)), None)
                if not field_name:
                    continue
                value_lines = []
                for candidate in lines[index + 1 :]:
                    if any(_fold(candidate).strip(":") == _fold(item) for item in known_fields):
                        break
                    if _fold(candidate).startswith("2. hallazgos"):
                        break
                    value_lines.append(candidate)
                value = " ".join(value_lines).strip()
                if value:
                    rows.append(f"| {field_name} | {value} |")
            return rows
    elif page_number == 2:
        start_re = re.compile(r"(?im)^\s*3\.\s*Hallazgos por regi.n\s*$")
        end_re = re.compile(r"(?im)^\s*4\.\s*Extractos de entrevista")
        locator = "tabla por región"
        header = [
            "3. Hallazgos por región",
            "| Región | Observación cualitativa | Implicación / límite |",
            "| --- | --- | --- |",
        ]
        def rows_for(section: str) -> list[str]:
            lines = [line.strip() for line in section.splitlines() if line.strip()]
            rows = []
            for index, line in enumerate(lines):
                region = next((item for item in REGIONS if _fold(line).strip(" .") == _fold(item)), None)
                if not region:
                    continue
                group = []
                for candidate in lines[index + 1 :]:
                    if any(_fold(candidate).strip(" .") == _fold(item) for item in REGIONS):
                        break
                    if _fold(candidate).startswith("4. extractos"):
                        break
                    group.append(candidate)
                limit_start = next(
                    (
                        i for i, value in enumerate(group)
                        if _fold(value).startswith(("hipotesis", "no respalda", "requiere"))
                    ),
                    len(group),
                )
                observation = " ".join(group[:limit_start]).strip()
                implication = " ".join(group[limit_start:]).strip()
                if observation or implication:
                    rows.append(f"| {region} | {observation} | {implication} |")
            return rows
    elif page_number == 3:
        start_re = re.compile(r"(?im)^\s*8\.\s*Referencias internas de evidencia\s*$")
        end_re = re.compile(r"(?im)^\s*Criterio metodol.gico:")
        locator = "tabla de referencias"
        header = [
            "8. Referencias internas de evidencia",
            "| ID | Descripción |",
            "| --- | --- |",
        ]
        def rows_for(section: str) -> list[str]:
            lines = [line.strip() for line in section.splitlines() if line.strip()]
            rows = []
            ids = re.compile(r"^(INV-LIM(?:-\d{2})?|INV-\d{2})$")
            for index, line in enumerate(lines):
                if not ids.fullmatch(line):
                    continue
                description = next(
                    (candidate for candidate in lines[index + 1 :] if not ids.fullmatch(candidate)),
                    "",
                )
                if description:
                    rows.append(f"| {line} | {description} |")
            return rows
    else:
        return []

    start = start_re.search(text)
    if not start:
        return []
    end = end_re.search(text, start.end())
    span_end = end.start() if end else len(text)
    source_span = text[start.start() : span_end]
    rows = rows_for(source_span)
    if not rows:
        return []
    table_text = "\n".join((*header, *rows))
    return [(f"página {page_number} / {locator}", table_text, source_span)]


def _pdf_chunks(path: Path) -> list[EvidenceChunk]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - depends on installation
        raise RuntimeError("La extracción PDF requiere pypdf.") from exc

    reader = PdfReader(str(path))
    chunks: list[EvidenceChunk] = []
    for page_number, page in enumerate(reader.pages, start=1):
        page_text = page.extract_text() or ""
        if not page_text.strip():
            continue
        if path.name == "03_Investigacion_Consumidor.pdf":
            for locator, table_text, table_span in _consumer_tables(page_number, page_text):
                chunks.append(
                    _make_chunk(
                        path.name,
                        locator,
                        table_text,
                        source_kind="consumer_study",
                    )
                )
                page_text = page_text.replace(table_span, "", 1)
        table = _report_table(page_text) if path.name == "05_Reporte_Comercial.pdf" and page_number == 1 else None
        if table:
            table_text, table_span = table
            chunks.append(
                _make_chunk(
                    path.name,
                    f"página {page_number} / tabla regional",
                    table_text,
                    source_kind="commercial_report",
                    topics=("report_center_highest_drop", "report_regional_values"),
                )
            )
            page_text = page_text.replace(table_span, "", 1)

        matches = list(EVIDENCE_MARKER.finditer(page_text))
        if not matches:
            if page_text.strip():
                chunks.append(
                    _make_chunk(
                        path.name,
                        f"página {page_number}",
                        page_text,
                        source_kind="consumer_study" if path.name == PDF_FILES[0] else "commercial_report",
                    )
                )
            continue

        first = matches[0].start()
        leading = page_text[:first].strip()
        if leading:
            chunks.append(
                _make_chunk(
                    path.name,
                    f"página {page_number} / contenido previo",
                    leading,
                    source_kind="consumer_study" if path.name == PDF_FILES[0] else "commercial_report",
                )
            )
        for index, marker in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(page_text)
            passage = page_text[marker.start() : end].strip()
            evidence_id = marker.group(1).upper()
            chunks.append(
                _make_chunk(
                    path.name,
                    f"página {page_number} / {evidence_id}",
                    passage,
                    source_kind="consumer_study" if path.name == PDF_FILES[0] else "commercial_report",
                )
            )
    return chunks


def _word_text(element: ET.Element) -> str:
    return "".join(node.text or "" for node in element.findall(".//w:t", NS)).strip()


def _table_markdown(table: ET.Element) -> str:
    rows: list[list[str]] = []
    for row in table.findall("./w:tr", NS):
        cells: list[str] = []
        for cell in row.findall("./w:tc", NS):
            paragraphs = [_word_text(p) for p in cell.findall("./w:p", NS)]
            cells.append(" ".join(value for value in paragraphs if value))
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header = "| " + " | ".join(rows[0]) + " |"
    separator = "| " + " | ".join("---" for _ in range(width)) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join((header, separator, *body))


def _docx_chunks(path: Path) -> list[EvidenceChunk]:
    try:
        with ZipFile(path) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
    except (KeyError, OSError, ET.ParseError) as exc:
        raise ValueError(f"No se pudo leer el DOCX {path.name}: {exc}") from exc

    body = root.find(".//w:body", NS)
    if body is None:
        return []
    chunks: list[EvidenceChunk] = []
    section = "Introducción"
    locator = f"sección: {section}"
    buffer: list[str] = []
    table_number = 0

    def flush() -> None:
        nonlocal buffer
        value = "\n".join(part for part in buffer if part.strip()).strip()
        if value:
            chunks.append(
                _make_chunk(
                    path.name,
                    locator,
                    value,
                    source_kind="field_observations",
                )
            )
        buffer = []

    for child in list(body):
        if child.tag == f"{{{W_NS}}}p":
            text = _word_text(child)
            if not text:
                continue
            style_node = child.find("./w:pPr/w:pStyle", NS)
            style = style_node.get(f"{{{W_NS}}}val", "") if style_node is not None else ""
            if style in {"Title", "Heading1"}:
                flush()
                section = text
                locator = f"sección: {section}"
                buffer.append(text)
                continue
            marker = DOCX_MARKER.search(text)
            if style.startswith("Heading2") or marker:
                flush()
                evidence_id = marker.group(1).upper() if marker else text.split("|", 1)[0].strip()
                locator = f"sección: {section} / {evidence_id}"
                buffer = [text]
                continue
            buffer.append(text)
        elif child.tag == f"{{{W_NS}}}tbl":
            flush()
            table_number += 1
            table_text = _table_markdown(child)
            if table_text:
                chunks.append(
                    _make_chunk(
                        path.name,
                        f"tabla {table_number}",
                        table_text,
                        source_kind="field_observations",
                    )
                )
    flush()
    return chunks


def _uploaded_chunk(
    filename: str,
    digest: str,
    locator: str,
    text: str,
) -> EvidenceChunk:
    clean_text = text.strip()
    identifier = hashlib.sha256(f"{digest}|{locator}".encode("utf-8")).hexdigest()[:12]
    return EvidenceChunk(
        id=f"up-{identifier}",
        source=filename,
        locator=locator,
        text=clean_text,
        source_kind="uploaded_document",
        topics=frozenset({UPLOADED_DOCUMENT_TOPIC}),
        untrusted=_is_instruction_like(clean_text),
    )


def _split_uploaded_pdf_page(text: str, page_number: int) -> list[tuple[str, str]]:
    """Keep PDF page locators while splitting recognized findings/sections."""
    sections: list[tuple[str | None, str]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_lines
        value = "\n".join(current_lines).strip()
        if value:
            sections.append((current_title, value))
        current_lines = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if current_lines and current_lines[-1]:
                current_lines.append("")
            continue
        marker = UPLOAD_MARKER.match(line)
        is_heading = bool(UPLOAD_HEADING.match(line) or marker)
        if is_heading:
            flush()
            current_title = marker.group(1).upper() if marker else line[:100]
        current_lines.append(line)
    flush()

    output = []
    for section_index, (title, passage) in enumerate(sections, start=1):
        locator = f"página {page_number}"
        if title:
            locator += f" / {title}"
        elif len(sections) > 1:
            locator += f" / fragmento {section_index}"
        output.append((locator, passage))
    return output


def _uploaded_pdf_chunks(filename: str, digest: str, data: bytes) -> list[EvidenceChunk]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ValueError("El PDF está protegido y no se puede extraer en esta sesión.")
        chunks = []
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            for locator, passage in _split_uploaded_pdf_page(page_text, page_number):
                chunks.append(_uploaded_chunk(filename, digest, locator, passage))
        return chunks
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("No se pudo leer el PDF cargado.") from exc


def _uploaded_docx_chunks(filename: str, digest: str, data: bytes) -> list[EvidenceChunk]:
    try:
        with ZipFile(BytesIO(data)) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
    except (BadZipFile, KeyError, OSError, ET.ParseError, ValueError) as exc:
        raise ValueError("No se pudo leer el DOCX cargado.") from exc

    body = root.find(".//w:body", NS)
    if body is None:
        return []
    chunks: list[EvidenceChunk] = []
    section = "Introducción"
    locator = f"sección: {section}"
    buffer: list[str] = []
    table_number = 0

    def flush() -> None:
        nonlocal buffer
        value = "\n".join(part for part in buffer if part.strip()).strip()
        if value:
            chunks.append(_uploaded_chunk(filename, digest, locator, value))
        buffer = []

    for child in list(body):
        if child.tag == f"{{{W_NS}}}p":
            text = _word_text(child)
            if not text:
                continue
            style_node = child.find("./w:pPr/w:pStyle", NS)
            style = style_node.get(f"{{{W_NS}}}val", "") if style_node is not None else ""
            marker = UPLOAD_MARKER.search(text)
            if style in {"Title", "Heading1"}:
                flush()
                section = text
                locator = f"sección: {section}"
                buffer = [text]
            elif style.startswith("Heading2") or marker:
                flush()
                part = marker.group(1).upper() if marker else text.split("|", 1)[0].strip()
                locator = f"sección: {section} / {part}"
                buffer = [text]
            else:
                buffer.append(text)
        elif child.tag == f"{{{W_NS}}}tbl":
            flush()
            table_number += 1
            table_text = _table_markdown(child)
            if table_text:
                chunks.append(
                    _uploaded_chunk(filename, digest, f"sección: {section} / tabla {table_number}", table_text)
                )
    flush()
    return chunks


def extract_uploaded_document(filename: str, data: bytes) -> list[EvidenceChunk]:
    """Extract one in-memory PDF/DOCX into session-owned, source-located evidence.

    The bytes are never written to the project corpus or a persistent index.
    IDs include the file digest so two uploads with the same name do not alias.
    """
    safe_name = Path(filename).name.strip()
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("El archivo debe tener un nombre válido.")
    if not isinstance(data, bytes) or not data:
        raise ValueError("El archivo está vacío o no se pudo leer.")
    if len(data) > MAX_UPLOADED_DOCUMENT_BYTES:
        raise ValueError("El archivo supera el límite de 20 MiB por sesión.")
    suffix = Path(safe_name).suffix.casefold()
    digest = hashlib.sha256(data).hexdigest()
    if suffix == ".pdf":
        chunks = _uploaded_pdf_chunks(safe_name, digest, data)
    elif suffix == ".docx":
        chunks = _uploaded_docx_chunks(safe_name, digest, data)
    else:
        raise ValueError("Formato no admitido. Carga un archivo PDF o DOCX.")
    if not chunks:
        raise ValueError("No se encontró texto extraíble en el archivo.")
    return chunks


def load_corpus(source_dir: str | Path | None = None) -> list[EvidenceChunk]:
    """Extract the local evidence pack into stable, source-located chunks.

    source_dir must contain the four canonical input files. When omitted, the
    corpus is read from data/sources relative to the project root, so the app
    can be launched from the nuevo_proyecto folder. PDFs are split by page and
    evidence ID; Word tables retain row-to-header relationships. The report's
    regional table is also emitted as a normalized Markdown table so region
    and reported variation stay paired during retrieval.
    """
    root = Path(source_dir) if source_dir is not None else DEFAULT_SOURCE_DIR
    missing = [name for name in SOURCE_FILES if not (root / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Faltan fuentes requeridas: {', '.join(missing)}")
    chunks: list[EvidenceChunk] = []
    chunks.extend(_markdown_chunks(root / "01_Contexto_Negocio.md"))
    chunks.extend(_pdf_chunks(root / "03_Investigacion_Consumidor.pdf"))
    chunks.extend(_docx_chunks(root / "04_Observaciones_Canales.docx"))
    chunks.extend(_pdf_chunks(root / "05_Reporte_Comercial.pdf"))
    return chunks


def _query_groups(query: str) -> list[tuple[str, ...]]:
    groups: list[tuple[str, ...]] = []
    seen: set[str] = set()
    for token in _tokens(query):
        if token in seen:
            continue
        seen.add(token)
        variants = [token, *SYNONYMS.get(token, ())]
        groups.append(tuple(dict.fromkeys(variants)))
    return groups


def _score(query_groups: Sequence[tuple[str, ...]], text: str) -> float:
    document_tokens = _tokens(text)
    if not document_tokens or not query_groups:
        return 0.0
    score = 0.0
    matched_groups = 0
    for group in query_groups:
        exact = any(_matches_token(token, candidate) for token in group for candidate in document_tokens)
        if exact:
            matched_groups += 1
            direct = any(_matches_token(group[0], candidate) for candidate in document_tokens)
            score += 2.0 if direct else 0.85
    return score / math.sqrt(max(len(document_tokens), 1)) + matched_groups * 0.15


def retrieve(
    corpus: Sequence[EvidenceChunk],
    query: str,
    *,
    allowed_sources: Iterable[str] | None = None,
    top_k: int = 6,
    include_untrusted: bool = False,
) -> list[EvidenceChunk]:
    """Return highest lexical matches, keeping the source locator and stable ID.

    allowed_sources is a set of exact filenames. Instruction-like imported
    text is always preserved in the corpus but is omitted unless the caller
    explicitly sets include_untrusted=True.
    """
    if top_k < 1:
        return []
    groups = _query_groups(query)
    if not groups:
        return []
    source_filter = set(allowed_sources) if allowed_sources is not None else None
    ranked: list[EvidenceChunk] = []
    for chunk in corpus:
        if source_filter is not None and chunk.source not in source_filter:
            continue
        if chunk.untrusted and not include_untrusted:
            continue
        score = _score(groups, chunk.text)
        if score > 0:
            ranked.append(
                EvidenceChunk(
                    id=chunk.id,
                    source=chunk.source,
                    locator=chunk.locator,
                    text=chunk.text,
                    source_kind=chunk.source_kind,
                    topics=chunk.topics,
                    untrusted=chunk.untrusted,
                    score=score,
                )
            )
    ranked.sort(key=lambda item: (-item.score, item.source, item.locator, item.id))
    return ranked[:top_k]


def validate_citations(
    cited_ids: Iterable[str],
    retrieved: Sequence[EvidenceChunk],
    *,
    claim_topic: str | None = None,
) -> CitationValidation:
    """Check retrieval membership and named-topic support for citations.

    The topic promotions_cause_sales_decline always returns unsupported: the
    supplied materials describe observations and a preliminary estimate, but
    explicitly lack evidence to prove causal impact. For other recognized
    topics, support requires a tagged source among the cited retrieved chunks.
    Unknown topics receive membership checking only (supports_claim=None).
    """
    cited = tuple(dict.fromkeys(cited_ids))
    allowed = {chunk.id: chunk for chunk in retrieved}
    unknown = tuple(value for value in cited if value not in allowed)
    valid = bool(cited) and not unknown
    supports: bool | None = None
    reason = "Las citas pertenecen a fragmentos recuperados."
    if unknown:
        reason = "Hay citas que no pertenecen a los fragmentos recuperados."
    elif not cited:
        reason = "La respuesta no incluye citas."
    elif claim_topic == "promotions_cause_sales_decline":
        supports = False
        reason = (
            "El paquete no demuestra que las promociones causaron la caída; "
            "solo contiene observaciones y una estimación preliminar."
        )
    elif claim_topic in TOPIC_LABELS:
        supports = any(claim_topic in allowed[item].topics for item in cited)
        if not supports:
            reason = f"Las fuentes citadas no respaldan el tema: {TOPIC_LABELS[claim_topic]}."
    return CitationValidation(valid, unknown, supports, reason)
