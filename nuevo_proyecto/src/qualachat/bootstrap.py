"""Prepare the local sales snapshot and document evidence corpus."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from qualachat.documents import EvidenceChunk, load_corpus
from qualachat.storage import IngestSummary, default_sources_dir, ingest_sales_csv, project_root


DEFAULT_DATABASE = project_root() / "data" / "runtime" / "brio.sqlite3"


@dataclass(frozen=True, slots=True)
class ReadyState:
    database: Path
    ingest: IngestSummary
    corpus: tuple[EvidenceChunk, ...]
    reingested: bool


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_ready(
    *,
    database: str | Path | None = None,
    source_dir: str | Path | None = None,
) -> ReadyState:
    """Ingest only when the source CSV changed, then validate the document corpus."""
    db_path = Path(database) if database is not None else DEFAULT_DATABASE
    source_root = Path(source_dir) if source_dir is not None else default_sources_dir()
    csv_path = source_root / "02_Ventas_2026.csv"
    source_hash = sha256_file(csv_path)
    current_hash: str | None = None
    current_count: int | None = None
    if db_path.is_file():
        with closing(sqlite3.connect(db_path)) as connection:
            try:
                row = connection.execute(
                    "SELECT source_sha256, row_count FROM ingest_runs ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if row:
                    current_hash = row[0]
                    sales_row = connection.execute("SELECT count(*) FROM sales").fetchone()
                    current_count = int(sales_row[0]) if sales_row else None
                    if current_count != int(row[1]):
                        current_hash = None
            except sqlite3.Error:
                current_hash = None

    reingested = current_hash != source_hash
    if reingested:
        ingest = ingest_sales_csv(csv_path, db_path)
    else:
        with closing(sqlite3.connect(db_path)) as connection:
            row = connection.execute(
                "SELECT source_name, source_sha256, row_count FROM ingest_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        ingest = IngestSummary(source_name=row[0], source_sha256=row[1], row_count=row[2])

    corpus = tuple(load_corpus(source_root))
    if not corpus:
        raise RuntimeError("No se extrajeron fragmentos de evidencia documental.")
    return ReadyState(db_path, ingest, corpus, reingested)
