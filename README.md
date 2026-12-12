# docling_engine

This engine extracts tables (headers and values) from scanned PDFs and images using Docling. You can plug in different OCR backends and compare them. It handles Hindi and English text.

## Setup

```bash
cd /Users/manas/Desktop/Workstation/ocr
python3 -m venv .venv && source .venv/bin/activate
pip install -r docling_engine/requirements.txt

# Tesseract Hindi data. Only eng is installed right now.
curl -L -o /opt/homebrew/share/tessdata/hin.traineddata \
  https://github.com/tesseract-ocr/tessdata_best/raw/main/hin.traineddata
```

Disk space: Docling, torch and the models need about 3 GB. The VLM option needs about 1 GB more.

## Usage

```bash
# Run one engine
python -m docling_engine test/ --engines easyocr --ditto Present

# Compare engines on the same files
python -m docling_engine "test/10056_Prag_scan_signed_trg_evid_farms_o2c_65_UP 2019-pages-11.pdf" \
    --engines easyocr,tesseract,ocrmac,rapidocr,granite-vlm --ditto Present

# If columns are merged or split badly
python -m docling_engine test/ --engines easyocr --no-cell-matching
```

Python:

```python
from docling_engine import DoclingTableEngine

eng = DoclingTableEngine(engine="easyocr", langs=("en", "hi"))
res = eng.extract("scan.pdf", ditto_columns=["Present"])
for t in res.tables:
    print(t.pages, t.headers)
    print(t.frame.head())
```

## Engines

| engine | Hindi | handwriting | notes |
|---|---|---|---|
| `easyocr` | yes | fair | default; deep-learning models for en and hi |
| `tesseract` / `tesserocr` | yes (needs `hin.traineddata`) | poor | fastest on clean printed text |
| `ocrmac` | depends on macOS version | fair | Apple Vision; fast on Apple silicon |
| `rapidocr` | no (default models) | fair | ONNX PaddleOCR |
| `granite-vlm` / `smoldocling-vlm` | limited | better | reads the whole page with a vision-language model, not OCR + TableFormer |

## What the pipeline does

1. Docling renders each page at `--scale` (default 2.0) and runs full-page OCR with the chosen backend.
2. TableFormer (in ACCURATE mode) finds the table grid. Its header cells become the column names. If it finds no header, the first non-empty row is used instead.
3. Text cleanup: NFC Unicode normalisation (so Devanagari matras compare correctly), collapsing extra whitespace, and converting Devanagari digits (०-९) to 0-9 in numeric cells.
4. Tables with the same headers on consecutive pages are merged into one.
5. `--ditto COL`: in that column, ditto marks (`"`, `''`, `11`, `॥`, `do`) are replaced with the value above.
6. Outputs: CSV (UTF-8 with BOM, so Excel shows Hindi correctly), XLSX, JSON, Markdown, and `comparison.csv`.
