from __future__ import annotations

from pathlib import Path
from shutil import copytree

from qualachat.bootstrap import ensure_ready
from qualachat.storage import default_sources_dir


def test_bootstrap_ingests_once_and_reuses_matching_snapshot(tmp_path: Path):
    sources = tmp_path / "sources"
    copytree(default_sources_dir(), sources)
    database = tmp_path / "brio.sqlite3"

    first = ensure_ready(database=database, source_dir=sources)
    second = ensure_ready(database=database, source_dir=sources)

    assert first.reingested is True
    assert first.ingest.row_count == 4000
    assert len(first.corpus) == 44
    assert second.reingested is False
    assert second.ingest.source_sha256 == first.ingest.source_sha256


def test_bootstrap_reingests_when_source_changes(tmp_path: Path):
    sources = tmp_path / "sources"
    copytree(default_sources_dir(), sources)
    database = tmp_path / "brio.sqlite3"
    ensure_ready(database=database, source_dir=sources)

    csv_path = sources / "02_Ventas_2026.csv"
    # Change a source byte without changing its meaning to exercise source hashing.
    csv_path.write_bytes(csv_path.read_bytes() + b"\n")

    changed = ensure_ready(database=database, source_dir=sources)
    assert changed.reingested is True
    assert changed.ingest.row_count == 4000
