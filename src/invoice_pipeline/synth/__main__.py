"""Generate labeled synthetic invoices: python -m invoice_pipeline.synth --n 60 --seed 42 --out data/synth"""

import argparse
import json
import random
import tempfile
from pathlib import Path

from invoice_pipeline.synth import LAYOUTS, random_invoice, render_pdf, to_scanned


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=Path("data/synth"))
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    rows, suppliers = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(args.n):
            doc_id, layout = f"inv-{i:04d}", LAYOUTS[i % len(LAYOUTS)]
            variant = "scanned" if i % 2 else "digital"
            inv = random_invoice(rng)
            pdf = args.out / f"{doc_id}.pdf"
            if variant == "scanned":
                digital = Path(tmp) / f"{doc_id}.pdf"
                render_pdf(inv, layout, digital)
                to_scanned(digital, pdf, rng)
            else:
                render_pdf(inv, layout, pdf)
            (args.out / f"{doc_id}.json").write_text(inv.model_dump_json(indent=2), encoding="utf-8")
            rows.append({"id": doc_id, "layout": layout, "variant": variant})
            # Every 10th issuer is left out of the master so the supplier_match rule has real misses.
            if inv.registration_number and i % 10 != 9:
                suppliers.append({"registration_number": inv.registration_number, "name": inv.issuer_name,
                                  "tax_rounding": "floor"})  # generate.py computes tax with floor
    (args.out / "manifest.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    (args.out / "suppliers.json").write_text(json.dumps(suppliers, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(rows)} invoices to {args.out}")


if __name__ == "__main__":
    main()
