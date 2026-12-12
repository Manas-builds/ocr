"""Turn Docling tables into clean header/value data (Hindi + English aware)."""

from __future__ import annotations

import re
import unicodedata

import pandas as pd

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMERICISH = re.compile(r"^[\d०-९\s/\-.,:+()]+$")
_WS = re.compile(r"\s+")
# Ditto marks people write in registers: " '' 〃 11 ll || ॥ -do- do
_DITTO = re.compile(r"^\s*([\"'‘’“”〃]{1,3}|1{1,2}|l{1,2}|I{1,2}|\|{1,2}|॥|-?\s*do\s*-?)\s*$", re.IGNORECASE)


def clean_text(value) -> str:
    """NFC-normalise (needed for Devanagari matras), collapse whitespace and
    convert Devanagari digits to ASCII in numeric-looking cells."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = unicodedata.normalize("NFC", str(value))
    text = _WS.sub(" ", text).strip()
    if text and _NUMERICISH.match(text):
        text = text.translate(_DEVANAGARI_DIGITS)
    return text


def _is_generic_header(columns) -> bool:
    """True if Docling found no header row (columns are just 0..n-1)."""
    return all(str(c).strip().isdigit() for c in columns)


def _dedupe_headers(headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for i, h in enumerate(headers):
        h = h or f"column_{i + 1}"
        if h in seen:
            seen[h] += 1
            h = f"{h}_{seen[h]}"
        else:
            seen[h] = 0
        out.append(h)
    return out


def table_to_frame(table, doc) -> pd.DataFrame:
    """Export a Docling TableItem to a DataFrame with real headers."""
    try:
        df = table.export_to_dataframe(doc=doc)
    except TypeError:  # older docling versions take no doc argument
        df = table.export_to_dataframe()

    df = df.map(clean_text) if hasattr(df, "map") else df.applymap(clean_text)
    headers = [clean_text(c) for c in df.columns]

    # No header row was detected: promote the first non-empty row.
    if _is_generic_header(headers) and not df.empty:
        first = next((i for i in range(len(df)) if any(df.iloc[i])), None)
        if first is not None:
            headers = list(df.iloc[first])
            df = df.iloc[first + 1:]

    df.columns = _dedupe_headers(headers)
    # Drop rows that are entirely empty.
    df = df[(df != "").any(axis=1)].reset_index(drop=True)
    return df


def header_key(headers) -> tuple:
    """Header signature used to detect a table that continues across pages."""
    return tuple(re.sub(r"[^\w]", "", h, flags=re.UNICODE).lower() for h in headers)


def merge_continuations(frames: list[tuple[int, pd.DataFrame]]) -> list[tuple[list[int], pd.DataFrame]]:
    """Concatenate consecutive tables that share the same headers (multi-page tables)."""
    merged: list[tuple[list[int], pd.DataFrame]] = []
    for page, df in frames:
        if merged and header_key(merged[-1][1].columns) == header_key(df.columns):
            pages, prev = merged[-1]
            df = df.set_axis(prev.columns, axis=1)
            merged[-1] = (pages + [page], pd.concat([prev, df], ignore_index=True))
        else:
            merged.append(([page], df))
    return merged


def fill_ditto(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Replace ditto marks with the value above, only in the named columns."""
    wanted = {c.lower() for c in columns}
    df = df.copy()
    for col in df.columns:
        if not any(w in col.lower() for w in wanted):
            continue
        last = ""
        values = []
        for v in df[col]:
            if v and _DITTO.match(v) and last:
                values.append(last)
            else:
                values.append(v)
                if v:
                    last = v
        df[col] = values
    return df


def fill_ratio(df: pd.DataFrame) -> float:
    if df.empty:
        return 0.0
    return float((df != "").to_numpy().mean())
