# CLAUDE.md

This file tells Claude Code how to work in this repository.

## Project

`docling_engine` extracts **tables (headers and values)** from **scanned PDFs and images** using [Docling](https://github.com/docling-project/docling). The OCR backend is pluggable. The text is **mixed Hindi (Devanagari) and English**, and is often handwritten. The main input is scanned attendance registers with these columns: Sr. No., Farmer Name, Mobile Number, Present, Signature.

Everything runs locally. Model weights are downloaded once from Hugging Face or EasyOCR and then cached.

## Layout

```
docling_engine/
  __init__.py        public API: DoclingTableEngine, ExtractionResult, ExtractedTable, ALL_ENGINES
  __main__.py        CLI (python -m docling_engine). Writes CSV/XLSX/JSON/MD and comparison.csv
  engine.py          builds the Docling DocumentConverter (standard OCR pipeline or VLM pipeline) and runs extraction
  ocr_backends.py    registry of OCR backends and the mapping from generic language codes to each engine's codes
  postprocess.py     DataFrame cleanup: header promotion, NFC normalisation, Devanagari digits, page merge, ditto fill
  requirements.txt
  README.md          user-facing docs
test/                sample scans (they contain personal data; do not commit them)
```

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r docling_engine/requirements.txt

# Run from the repo root (the package is run as a module)
python -m docling_engine test/ --engines easyocr --ditto Present
python -m docling_engine file.pdf --engines easyocr,tesseract,ocrmac,granite-vlm --out output/
python -m docling_engine file.pdf --engines easyocr --no-cell-matching --pages 1-2 -v

# Offline run after the models are cached
docling-tools models download
HF_HUB_OFFLINE=1 python -m docling_engine test/ --engines granite-vlm
```

There is no test suite yet. To check a change, run the CLI on a sample and look at `output/<stem>/<engine>/tables.json` and `comparison.csv`.

## Architecture

1. `DoclingTableEngine(engine=...)` sends the engine to one of two pipelines:
   - **OCR engines** (`easyocr`, `tesseract`, `tesserocr`, `ocrmac`, `rapidocr`) use `PdfPipelineOptions` with forced full-page OCR, TableFormer in `ACCURATE` mode, and `images_scale=2.0`.
   - **VLM engines** (`granite-vlm`, `smoldocling-vlm`) use `VlmPipeline`. They use the MLX model spec if `mlx_vlm` is installed and the Transformers spec otherwise.
2. The same pipeline options are registered for `InputFormat.PDF` and `InputFormat.IMAGE`.
3. Each `doc.tables` item goes to `table_to_frame()`. That function exports it with `export_to_dataframe(doc=doc)`, cleans the cells, and promotes the first row to headers if Docling found no header row (columns `0..n`).
4. `merge_continuations()` joins consecutive tables whose normalised headers are equal, so a multi-page register becomes one table.
5. `fill_ditto()` replaces ditto marks only in the columns the user names. It is opt-in because `11` can be a real value.

## Conventions

- **Language codes:** the public API and the CLI take generic ISO-639-1 codes (`en`, `hi`). The mapping to each engine's codes lives only in `_LANG_MAP` in `ocr_backends.py`.
- **Adding an OCR engine:** write a `_builder(langs, force_full_page)` that returns a Docling `OcrOptions`. Then register an `OcrBackend` in `OCR_BACKENDS` with an `install_hint`, and add the language mapping.
- **Imports:** import Docling inside functions, so that `--help` and the other engines still work when an optional backend is missing.
- **Docling versions:** keep the try/except fallbacks for API differences between versions, such as where `AcceleratorOptions` lives and whether `export_to_dataframe` takes `doc`. The target is `docling>=2.55`.
- **Unicode:** always normalise text to NFC. Write CSVs with `encoding="utf-8-sig"` so that Excel shows Devanagari correctly, and write JSON with `ensure_ascii=False`.
- **Errors:** one engine failing must not stop the others. The CLI catches the error, prints the install hint, and records it in `comparison.csv`.

## Known limitations

- The inputs are **handwritten**. OCR engines (EasyOCR, Tesseract) read the printed headers well but make mistakes on handwritten names and numbers. The VLM engines are the best option here, but they are still not reliable on handwriting. Never claim that accuracy is good without checking against the scan.
- Tesseract needs `hin.traineddata`; only `eng` is installed on the dev machine. RapidOCR's default models have no Hindi. Hindi support in Apple Vision (`ocrmac`) depends on the macOS version.
- Signatures come out as noise text. Do not treat the Signature column as data.
- Docling, torch and the models need about 3 GB of disk space, and the VLM about 0.5 GB more. The dev machine is low on disk space, so check before you install.

## Data and privacy

The files in `test/` and in `output/` contain real people's names and mobile numbers. Keep them out of git (see `.gitignore`), out of commits and issues, and do not send them to external services.
