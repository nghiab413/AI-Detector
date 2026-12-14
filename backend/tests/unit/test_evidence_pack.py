"""Unit tests for Campaign Evidence Pack ZIP builder and SHA-256 manifest integrity."""

import hashlib
import io
import json
import zipfile

from app.core.evidence_pack import EvidencePdfEntry, build_evidence_pack_zip


def test_build_evidence_pack_zip_contains_valid_manifest_and_entries() -> None:
    """Evidence Pack ZIP bundles XLSX, CSV, flagged PDFs, and matching SHA-256 manifest."""
    fake_pdf = b"%PDF-1.4\n%fake-evidence-report\n%%EOF\n"
    raw_zip = build_evidence_pack_zip(
        workspace_id="11111111-1111-1111-1111-111111111111",
        campaign_id="22222222-2222-2222-2222-222222222222",
        headers=["Document ID", "Title", "AI Probability (%)"],
        rows=[
            ["doc-1", "=HYPERLINK(\"http://evil\")", 88.5],
            ["doc-2", "Clean Essay", 12.0],
        ],
        flagged_pdfs=[
            EvidencePdfEntry(
                document_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                title="Flagged Essay 1",
                pdf_bytes=fake_pdf,
            )
        ],
    )

    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        names = set(zf.namelist())
        assert "summary.xlsx" in names
        assert "summary.csv" in names
        assert "manifest.sha256.json" in names
        assert "flagged_reports/Flagged_Essay_1_aaaaaaaa.pdf" in names

        manifest = json.loads(zf.read("manifest.sha256.json").decode("utf-8"))
        assert manifest["total_submissions"] == 2
        assert manifest["flagged_pdf_count"] == 1
        assert len(manifest["files"]) == 3

        for entry in manifest["files"]:
            actual = zf.read(entry["path"])
            assert len(actual) == entry["size_bytes"]
            assert hashlib.sha256(actual).hexdigest() == entry["sha256"]

        # Verify CSV formula injection neutralization survived inside the pack
        csv_text = zf.read("summary.csv").decode("utf-8-sig")
        assert "'=HYPERLINK" in csv_text
