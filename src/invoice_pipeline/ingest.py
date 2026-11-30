"""Upload PDFs into the queue: python -m invoice_pipeline.ingest data/synth [more.pdf ...]"""

import argparse
from pathlib import Path

from invoice_pipeline import store


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+", type=Path, help="PDF files or directories of PDFs")
    args = ap.parse_args(argv)
    # Directories expand here because PowerShell does not expand globs for us.
    pdfs = [q for p in args.paths for q in (sorted(p.glob("*.pdf")) if p.is_dir() else [p])]
    with store.connect() as conn:
        store.migrate(conn)
        for pdf in pdfs:
            print(store.insert_document(conn, pdf.name, pdf.read_bytes()), pdf.name)


if __name__ == "__main__":
    main()
