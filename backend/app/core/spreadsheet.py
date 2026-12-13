"""Formula-injection-safe CSV (UTF-8 BOM) and XLSX (`openpyxl`) tabular export helpers."""

import csv
import io
from collections.abc import Sequence

from openpyxl import Workbook

_DANGEROUS_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")
_MAX_CELL_LEN = 4000


def sanitize_spreadsheet_cell(value: object) -> str:
    """Neutralize CSV/Excel formula injection (DDE/CSV Injection) on any cell value."""
    if value is None:
        return ""
    text = str(value).replace("\x00", "")
    if len(text) > _MAX_CELL_LEN:
        text = text[:_MAX_CELL_LEN]
    if not text:
        return ""
    stripped = text.lstrip(" ")
    if text[0] in _DANGEROUS_PREFIXES or (stripped and stripped[0] in _DANGEROUS_PREFIXES):
        return f"'{text}"
    return text


def build_csv_bytes(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> bytes:
    """Encode tabular rows into UTF-8 with BOM (`\\ufeff`) CSV safe for Excel."""
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_spreadsheet_cell(cell) for cell in row])
    return buf.getvalue().encode("utf-8")


def build_xlsx_bytes(
    sheet_title: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
) -> bytes:
    """Encode tabular rows into a streaming write-only `.xlsx` workbook with sanitized cells."""
    wb = Workbook(write_only=True)
    safe_title = sanitize_spreadsheet_cell(sheet_title).lstrip("'")[:31] or "Summary"
    for ch in ("[", "]", "*", "?", "/", "\\", ":"):
        safe_title = safe_title.replace(ch, "_")
    ws = wb.create_sheet(title=safe_title)
    ws.append([sanitize_spreadsheet_cell(h) for h in headers])
    for row in rows:
        ws.append([sanitize_spreadsheet_cell(cell) for cell in row])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
