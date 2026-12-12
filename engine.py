"""Docling-based table extraction engine with pluggable OCR backends."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .ocr_backends import OCR_BACKENDS, VLM_BACKENDS, build_ocr_options
from .postprocess import fill_ditto, fill_ratio, merge_continuations, table_to_frame

log = logging.getLogger(__name__)


@dataclass
class ExtractedTable:
    pages: list[int]
    frame: pd.DataFrame

    @property
    def headers(self) -> list[str]:
        return list(self.frame.columns)

    @property
    def rows(self) -> list[list[str]]:
        return self.frame.values.tolist()

    def to_dict(self) -> dict:
        return {
            "pages": self.pages,
            "headers": self.headers,
            "rows": self.rows,
            "records": self.frame.to_dict(orient="records"),
        }


@dataclass
class ExtractionResult:
    source: str
    engine: str
    seconds: float
    tables: list[ExtractedTable] = field(default_factory=list)
    markdown: str = ""

    def summary(self) -> dict:
        frames = [t.frame for t in self.tables]
        rows = sum(len(f) for f in frames)
        cells = sum(f.size for f in frames)
        filled = sum(fill_ratio(f) * f.size for f in frames)
        return {
            "engine": self.engine,
            "seconds": round(self.seconds, 1),
            "tables": len(self.tables),
            "rows": rows,
            "fill_ratio": round(filled / cells, 3) if cells else 0.0,
        }


def _accelerator(device: str, threads: int):
    try:  # docling >= 2.40
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    except ImportError:
        from docling.datamodel.pipeline_options import AcceleratorDevice, AcceleratorOptions
    return AcceleratorOptions(num_threads=threads, device=AcceleratorDevice(device))


class DoclingTableEngine:
    """Extract tables (headers and values) from scanned PDFs and images.

    engine: one of OCR_BACKENDS ("easyocr", "tesseract", "tesserocr", "ocrmac",
            "rapidocr") or a VLM pipeline ("granite-vlm", "smoldocling-vlm").
    """

    def __init__(
        self,
        engine: str = "easyocr",
        langs: tuple[str, ...] = ("en", "hi"),
        table_mode: str = "accurate",
        cell_matching: bool = True,
        force_full_page_ocr: bool = True,
        images_scale: float = 2.0,
        device: str = "auto",
        threads: int = 4,
    ):
        if engine not in OCR_BACKENDS and engine not in VLM_BACKENDS:
            raise ValueError(f"Unknown engine {engine!r}")
        self.engine = engine
        self.langs = list(langs)
        self.table_mode = table_mode
        self.cell_matching = cell_matching
        self.force_full_page_ocr = force_full_page_ocr
        self.images_scale = images_scale
        self.device = device
        self.threads = threads
        self._converter = None

    # ------------------------------------------------------------------ build
    def _build_standard(self):
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
        from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption

        opts = PdfPipelineOptions()
        opts.do_ocr = True
        opts.ocr_options = build_ocr_options(self.engine, self.langs, self.force_full_page_ocr)
        opts.do_table_structure = True
        opts.table_structure_options.mode = (
            TableFormerMode.ACCURATE if self.table_mode == "accurate" else TableFormerMode.FAST
        )
        # With handwriting that crosses cell borders, False often keeps columns apart better.
        opts.table_structure_options.do_cell_matching = self.cell_matching
        opts.images_scale = self.images_scale  # upscale scans so the OCR sees more pixels
        opts.accelerator_options = _accelerator(self.device, self.threads)

        return DocumentConverter(
            allowed_formats=[InputFormat.PDF, InputFormat.IMAGE],
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=opts),
                InputFormat.IMAGE: ImageFormatOption(pipeline_options=opts),
            },
        )

    def _build_vlm(self):
        from docling.datamodel import vlm_model_specs
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import VlmPipelineOptions
        from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption
        from docling.pipeline.vlm_pipeline import VlmPipeline

        try:
            import mlx_vlm  # noqa: F401
            suffix = "MLX"  # Apple silicon
        except ImportError:
            suffix = "TRANSFORMERS"
        base = "GRANITEDOCLING" if self.engine == "granite-vlm" else "SMOLDOCLING"
        spec = getattr(vlm_model_specs, f"{base}_{suffix}", None)
        if spec is None:
            raise RuntimeError(f"{base}_{suffix} is not in this docling version; upgrade docling")

        opts = VlmPipelineOptions(vlm_options=spec)
        opts.accelerator_options = _accelerator(self.device, self.threads)
        fmt = {"pipeline_cls": VlmPipeline, "pipeline_options": opts}
        return DocumentConverter(
            allowed_formats=[InputFormat.PDF, InputFormat.IMAGE],
            format_options={
                InputFormat.PDF: PdfFormatOption(**fmt),
                InputFormat.IMAGE: ImageFormatOption(**fmt),
            },
        )

    @property
    def converter(self):
        if self._converter is None:
            self._converter = self._build_vlm() if self.engine in VLM_BACKENDS else self._build_standard()
        return self._converter

    # ---------------------------------------------------------------- extract
    def extract(
        self,
        source: str | Path,
        merge_pages: bool = True,
        ditto_columns: list[str] | None = None,
        page_range: tuple[int, int] | None = None,
    ) -> ExtractionResult:
        source = str(source)
        kwargs = {"page_range": page_range} if page_range else {}
        t0 = time.perf_counter()
        conv = self.converter.convert(source, raises_on_error=False, **kwargs)
        seconds = time.perf_counter() - t0
        if conv.errors:
            for err in conv.errors:
                log.warning("[%s] %s", self.engine, err)

        doc = conv.document
        frames: list[tuple[int, pd.DataFrame]] = []
        for table in doc.tables:
            page = table.prov[0].page_no if table.prov else 0
            df = table_to_frame(table, doc)
            if df.shape[1] >= 2 and not df.empty:
                frames.append((page, df))

        grouped = merge_continuations(frames) if merge_pages else [([p], f) for p, f in frames]
        tables = []
        for pages, df in grouped:
            if ditto_columns:
                df = fill_ditto(df, ditto_columns)
            tables.append(ExtractedTable(pages=pages, frame=df))

        return ExtractionResult(
            source=source,
            engine=self.engine,
            seconds=seconds,
            tables=tables,
            markdown=doc.export_to_markdown(),
        )
