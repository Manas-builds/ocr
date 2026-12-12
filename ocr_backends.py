"""OCR backend registry for Docling.

Each backend maps a generic language list (ISO-639-1 codes such as "en", "hi")
to the engine-specific codes and builds the matching Docling OcrOptions object.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger(__name__)

# Generic code -> engine specific code
_LANG_MAP: dict[str, dict[str, str]] = {
    "easyocr": {"en": "en", "hi": "hi", "mr": "mr", "ne": "ne"},
    "tesseract": {"en": "eng", "hi": "hin", "mr": "mar", "ne": "nep", "sa": "san"},
    "tesserocr": {"en": "eng", "hi": "hin", "mr": "mar", "ne": "nep", "sa": "san"},
    "ocrmac": {"en": "en-US", "hi": "hi-IN"},
    "rapidocr": {},  # language is fixed by the model files, not a parameter
}


def _map_langs(engine: str, langs: list[str]) -> list[str]:
    table = _LANG_MAP.get(engine, {})
    out = []
    for code in langs:
        mapped = table.get(code)
        if mapped is None:
            log.warning("Language %r has no known mapping for %s; passing it through as-is", code, engine)
            mapped = code
        out.append(mapped)
    return out


def _easyocr(langs: list[str], force_full_page: bool):
    from docling.datamodel.pipeline_options import EasyOcrOptions

    # EasyOCR only allows Devanagari models to be combined with English.
    return EasyOcrOptions(
        lang=_map_langs("easyocr", langs),
        force_full_page_ocr=force_full_page,
        confidence_threshold=0.3,
    )


def _tesseract_cli(langs: list[str], force_full_page: bool):
    from docling.datamodel.pipeline_options import TesseractCliOcrOptions

    return TesseractCliOcrOptions(
        lang=_map_langs("tesseract", langs),
        force_full_page_ocr=force_full_page,
    )


def _tesserocr(langs: list[str], force_full_page: bool):
    from docling.datamodel.pipeline_options import TesseractOcrOptions

    return TesseractOcrOptions(
        lang=_map_langs("tesserocr", langs),
        force_full_page_ocr=force_full_page,
    )


def _ocrmac(langs: list[str], force_full_page: bool):
    from docling.datamodel.pipeline_options import OcrMacOptions

    return OcrMacOptions(
        lang=_map_langs("ocrmac", langs),
        force_full_page_ocr=force_full_page,
        recognition="accurate",
    )


def _rapidocr(langs: list[str], force_full_page: bool):
    from docling.datamodel.pipeline_options import RapidOcrOptions

    if any(code != "en" for code in langs):
        log.warning(
            "RapidOCR's default models cover Chinese/English only; Hindi text will not be "
            "recognised unless you point RapidOcrOptions at Devanagari model files."
        )
    return RapidOcrOptions(force_full_page_ocr=force_full_page)


@dataclass(frozen=True)
class OcrBackend:
    name: str
    build: Callable[[list[str], bool], object]
    install_hint: str
    notes: str = ""
    extra: dict = field(default_factory=dict)


OCR_BACKENDS: dict[str, OcrBackend] = {
    "easyocr": OcrBackend(
        "easyocr", _easyocr, "pip install easyocr",
        "Deep-learning OCR with English and Hindi models. A good default for mixed scripts.",
    ),
    "tesseract": OcrBackend(
        "tesseract", _tesseract_cli,
        "brew install tesseract  (+ hin.traineddata in the tessdata folder)",
        "Uses the tesseract CLI. It is fast but weak on handwriting.",
    ),
    "tesserocr": OcrBackend(
        "tesserocr", _tesserocr, "pip install tesserocr  (needs TESSDATA_PREFIX)",
        "Tesseract through Python bindings. It is faster than the CLI.",
    ),
    "ocrmac": OcrBackend(
        "ocrmac", _ocrmac, "pip install ocrmac  (macOS only)",
        "Apple Vision framework. It is fast on Apple silicon; its Hindi support depends on the macOS version.",
    ),
    "rapidocr": OcrBackend(
        "rapidocr", _rapidocr, "pip install rapidocr onnxruntime",
        "ONNX PaddleOCR models. They are Latin/Chinese only by default.",
    ),
}

# Not an OCR engine: a vision-language model that reads the page image end to end.
VLM_BACKENDS = {"granite-vlm", "smoldocling-vlm"}

ALL_ENGINES = list(OCR_BACKENDS) + sorted(VLM_BACKENDS)


def build_ocr_options(engine: str, langs: list[str], force_full_page: bool = True):
    try:
        backend = OCR_BACKENDS[engine]
    except KeyError:
        raise ValueError(f"Unknown OCR engine {engine!r}. Choose from: {', '.join(ALL_ENGINES)}") from None
    return backend.build(list(langs), force_full_page)
