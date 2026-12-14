"""Campaign Evidence Pack ZIP builder with formula-safe summaries & SHA-256 manifest."""

import hashlib
import io
import json
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.spreadsheet import build_csv_bytes, build_xlsx_bytes

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


@dataclass(frozen=True, slots=True)
class EvidencePdfEntry:
    """Single flagged/rejected submission PDF to bundle into the Evidence Pack."""

    document_id: str
    title: str
    pdf_bytes: bytes


def _safe_pdf_filename(title: str, document_id: str) -> str:
    slug = _SAFE_SLUG_RE.sub("_", title.strip()).strip("_")[:48] or "submission"
    short_id = document_id.replace("-", "")[:8]
    return f"flagged_reports/{slug}_{short_id}.pdf"


def build_evidence_pack_zip(
    *,
    workspace_id: str,
    campaign_id: str | None,
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
    flagged_pdfs: Sequence[EvidencePdfEntry],
) -> bytes:
    """Assemble an auditable ZIP archive containing XLSX, CSV, flagged PDFs & SHA-256 manifest."""
    xlsx_bytes = build_xlsx_bytes("Submissions", headers, rows)
    csv_bytes = build_csv_bytes(headers, rows)

    entries: list[tuple[str, bytes]] = [
        ("summary.xlsx", xlsx_bytes),
        ("summary.csv", csv_bytes),
    ]
    used_names: set[str] = {"summary.xlsx", "summary.csv", "manifest.sha256.json"}
    for pdf in flagged_pdfs:
        candidate = _safe_pdf_filename(pdf.title, pdf.document_id)
        if candidate in used_names:
            candidate = f"flagged_reports/{pdf.document_id.replace('-', '')[:12]}.pdf"
        used_names.add(candidate)
        entries.append((candidate, pdf.pdf_bytes))

    manifest_files = [
        {
            "path": path,
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        for path, content in entries
    ]
    manifest_payload = {
        "schema_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "workspace_id": workspace_id,
        "campaign_id": campaign_id,
        "total_submissions": len(rows),
        "flagged_pdf_count": len(flagged_pdfs),
        "files": manifest_files,
    }
    manifest_bytes = json.dumps(manifest_payload, ensure_ascii=False, indent=2).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, content in entries:
            zf.writestr(path, content)
        zf.writestr("manifest.sha256.json", manifest_bytes)
    return buf.getvalue()
