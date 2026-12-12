"""CLI: python -m docling_engine INPUT [INPUT ...] --engines easyocr,tesseract --out output/

Writes, for each input file and each engine:
  <out>/<file-stem>/<engine>/table_<n>.csv   (UTF-8 with BOM so Excel shows Hindi correctly)
  <out>/<file-stem>/<engine>/tables.xlsx     (one sheet per table, if openpyxl is installed)
  <out>/<file-stem>/<engine>/tables.json     (headers, rows and records per table)
  <out>/<file-stem>/<engine>/document.md     (full Docling markdown, for debugging)
  <out>/<file-stem>/comparison.csv           (time, tables, rows and fill ratio per engine)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import traceback
from pathlib import Path

import pandas as pd

from .engine import DoclingTableEngine, ExtractionResult
from .ocr_backends import ALL_ENGINES, OCR_BACKENDS

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def _inputs(paths: list[str]) -> list[Path]:
    files = []
    for p in map(Path, paths):
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.suffix.lower() in SUPPORTED)
        elif p.suffix.lower() in SUPPORTED:
            files.append(p)
        else:
            logging.warning("Skipping unsupported file %s", p)
    return files


def write_result(result: ExtractionResult, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, t in enumerate(result.tables, 1):
        t.frame.to_csv(out_dir / f"table_{i}.csv", index=False, encoding="utf-8-sig")

    (out_dir / "tables.json").write_text(
        json.dumps(
            {"source": result.source, "engine": result.engine, "tables": [t.to_dict() for t in result.tables]},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (out_dir / "document.md").write_text(result.markdown, encoding="utf-8")

    if result.tables:
        try:
            with pd.ExcelWriter(out_dir / "tables.xlsx") as xw:
                for i, t in enumerate(result.tables, 1):
                    pages = "-".join(map(str, (t.pages[0], t.pages[-1]))) if len(t.pages) > 1 else str(t.pages[0])
                    t.frame.to_excel(xw, sheet_name=f"T{i}_p{pages}"[:31], index=False)
        except ImportError:
            logging.info("openpyxl not installed; skipping tables.xlsx")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="docling_engine", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="PDF/image files or folders")
    ap.add_argument("--engines", default="easyocr",
                    help=f"Comma-separated, or 'all'. Options: {', '.join(ALL_ENGINES)}")
    ap.add_argument("--langs", default="en,hi", help="Generic language codes (default: en,hi)")
    ap.add_argument("--out", default="output", help="Output folder")
    ap.add_argument("--table-mode", choices=["accurate", "fast"], default="accurate")
    ap.add_argument("--no-cell-matching", action="store_true",
                    help="Use TableFormer's cells instead of matching OCR boxes (try this if columns get merged)")
    ap.add_argument("--no-merge", action="store_true", help="Keep each page's table separate")
    ap.add_argument("--ditto", default="",
                    help="Comma-separated column names in which ditto marks (\" '' 11 ॥ do) mean 'same as above'")
    ap.add_argument("--scale", type=float, default=2.0, help="Page image scale before OCR (default 2.0)")
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "mps", "cuda"])
    ap.add_argument("--pages", help="Page range, e.g. 1-3")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")

    engines = ALL_ENGINES if args.engines == "all" else [e.strip() for e in args.engines.split(",") if e.strip()]
    langs = tuple(code.strip() for code in args.langs.split(",") if code.strip())
    ditto = [c.strip() for c in args.ditto.split(",") if c.strip()]
    page_range = tuple(int(x) for x in args.pages.split("-")) if args.pages else None
    if page_range and len(page_range) == 1:
        page_range = (page_range[0], page_range[0])

    files = _inputs(args.inputs)
    if not files:
        print("No supported input files found.", file=sys.stderr)
        return 1

    out_root = Path(args.out)
    for engine_name in engines:
        try:
            engine = DoclingTableEngine(
                engine=engine_name,
                langs=langs,
                table_mode=args.table_mode,
                cell_matching=not args.no_cell_matching,
                images_scale=args.scale,
                device=args.device,
            )
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2

        for f in files:
            summary_path = out_root / f.stem / "comparison.csv"
            print(f"[{engine_name}] {f.name} ...", flush=True)
            try:
                result = engine.extract(f, merge_pages=not args.no_merge, ditto_columns=ditto,
                                        page_range=page_range)
                write_result(result, out_root / f.stem / engine_name)
                row = result.summary() | {"error": ""}
                print(f"    {row['tables']} table(s), {row['rows']} rows, "
                      f"fill {row['fill_ratio']:.0%}, {row['seconds']}s")
                for t in result.tables:
                    print(f"    pages {t.pages}: {t.headers}")
            except Exception as e:  # keep going with the other engines
                hint = OCR_BACKENDS[engine_name].install_hint if engine_name in OCR_BACKENDS else "pip install 'docling[vlm]'"
                print(f"    FAILED: {e}\n    hint: {hint}", file=sys.stderr)
                if args.verbose:
                    traceback.print_exc()
                row = {"engine": engine_name, "seconds": 0, "tables": 0, "rows": 0, "fill_ratio": 0.0,
                       "error": str(e)[:300]}

            summary_path.parent.mkdir(parents=True, exist_ok=True)
            prev = pd.read_csv(summary_path) if summary_path.exists() else pd.DataFrame()
            if not prev.empty:
                prev = prev[prev["engine"] != engine_name]
            pd.concat([prev, pd.DataFrame([row])], ignore_index=True).to_csv(summary_path, index=False)

    print(f"\nDone. Results in {out_root.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
