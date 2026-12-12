"""Strict upload envelope and spreadsheet-formula sanitization."""

import re
from pathlib import Path

import pandas as pd

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
CSV_MIME_TYPES = {"text/csv", "application/csv", "application/vnd.ms-excel"}
PARQUET_MIME_TYPES = {"application/vnd.apache.parquet", "application/octet-stream"}


def validate_upload_payload(filename: str | None, content_type: str | None, payload: bytes) -> str:
    if len(payload) > MAX_UPLOAD_BYTES:
        raise ValueError("Upload exceeds the 10 MB limit")
    suffix = Path(filename or "").suffix.lower()
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if suffix == ".parquet":
        if (
            mime not in PARQUET_MIME_TYPES
            or len(payload) < 8
            or payload[:4] != b"PAR1"
            or payload[-4:] != b"PAR1"
        ):
            raise ValueError("Invalid Parquet MIME type or file signature")
        return "parquet"
    if suffix == ".csv":
        if mime not in CSV_MIME_TYPES:
            raise ValueError("Invalid CSV MIME type")
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV must be valid UTF-8 text") from exc
        if not text.strip() or "\x00" in text or not re.search(r"[,;\t]", text.splitlines()[0]):
            raise ValueError("Invalid CSV content")
        return "csv"
    raise ValueError("Only CSV or Parquet format files are supported")


def sanitize_formula_injection(frame: pd.DataFrame) -> pd.DataFrame:
    sanitized = frame.copy()

    def clean(value):
        if not isinstance(value, str):
            return value
        stripped = value.lstrip()
        if stripped.startswith(("=", "+", "-", "@")):
            leading = value[: len(value) - len(stripped)]
            return f"{leading}'{stripped}"
        return value

    for column in sanitized.select_dtypes(include=["object", "string"]).columns:
        sanitized[column] = sanitized[column].map(clean)
    return sanitized
