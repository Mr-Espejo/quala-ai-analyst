from __future__ import annotations

import json

from qualachat.bootstrap import ensure_ready


def main() -> None:
    ready = ensure_ready()
    print(
        json.dumps(
            {
                "database": str(ready.database),
                "sales_rows": ready.ingest.row_count,
                "source_sha256": ready.ingest.source_sha256,
                "document_chunks": len(ready.corpus),
                "reingested": ready.reingested,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
