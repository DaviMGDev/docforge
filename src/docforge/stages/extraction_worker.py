"""Run PDF extraction in a separate process with an isolated deduplication table."""

from __future__ import annotations

import json
import logging
import os
import sys


def main() -> None:
    # Keep library diagnostics out of the response stream.
    sys.stdout.flush()
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

    from docforge.logging import setup_logging
    from docforge.models.pipeline import AssetRecord
    from docforge.stages.extract import extract_chunk, open_pdf_document

    setup_logging(log_level=logging.getLevelName(int(sys.argv[1])))
    dedup_table: dict[str, AssetRecord] = {}
    try:
        for line in sys.stdin:
            try:
                request = json.loads(line)
                doc = open_pdf_document(request["pdf_path"])
                try:
                    result = extract_chunk(
                        doc=doc,
                        chunk_index=request["chunk_index"],
                        page_numbers=request["page_numbers"],
                        cache_chunk_dir=request["cache_chunk_dir"],
                        assets_dir=request["assets_dir"],
                        dedup_table=dedup_table,
                        dpi=request["dpi"],
                    )
                finally:
                    doc.close()
                response = {"result": result.model_dump(mode="json")}
            except Exception as exc:
                response = {"error_type": type(exc).__name__, "error": str(exc)}
            protocol.write(json.dumps(response, ensure_ascii=True) + "\n")
    finally:
        protocol.close()


if __name__ == "__main__":
    main()
