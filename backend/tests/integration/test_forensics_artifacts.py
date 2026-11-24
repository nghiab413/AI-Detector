"""Live RustFS + Nginx integration tests for Phase 6 derived forensics overlays."""

import os
import uuid

import httpx
import pytest

from app.core.config import get_settings
from app.forensics.artifacts import persist_derived_overlays, sign_derived_artifacts
from app.forensics.pipeline import run_image_forensics
from app.services.storage import StorageService
from tests.fixtures.forensics_images import make_copy_move_jpeg, make_spliced_jpeg

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DB_INTEGRATION") != "1",
    reason="Set RUN_DB_INTEGRATION=1 to run live RustFS/Nginx derived-artifact integration tests",
)


async def test_derived_heatmaps_persist_to_rustfs_and_download_via_presigned_get() -> None:
    """ELA & copy-move overlays persist under users/{id}/derived/ and serve via presigned GET."""
    settings = get_settings()
    storage = StorageService(settings)
    owner_id = uuid.uuid4()
    other_owner_id = uuid.uuid4()
    analysis_id = uuid.uuid4()
    uploaded_keys: list[str] = []

    try:
        splice_report = await run_image_forensics(make_spliced_jpeg(384, 384))
        cm_report = await run_image_forensics(make_copy_move_jpeg(384, 384))
        overlays = [
            *[ov for ov in splice_report.overlays if ov.kind == "ela_heatmap"],
            *[ov for ov in cm_report.overlays if ov.kind == "copy_move_overlay"],
        ]
        assert {ov.kind for ov in overlays} == {"ela_heatmap", "copy_move_overlay"}

        stored = await persist_derived_overlays(
            storage=storage,
            owner_id=owner_id,
            analysis_id=analysis_id,
            overlays=overlays,
        )
        uploaded_keys.extend(item.object_key for item in stored)
        assert len(stored) == 2
        for item in stored:
            assert item.object_key.startswith(f"users/{owner_id}/derived/{analysis_id}/")
            head = await storage.head_object(item.object_key)
            assert head is not None and head.size > 100

        # Cross-owner signing must be rejected immediately (IDOR defense-in-depth)
        with pytest.raises(ValueError, match="owner scope"):
            sign_derived_artifacts(
                storage=storage,
                owner_id=other_owner_id,
                artifacts=stored,
            )

        # Valid owner receives short-lived presigned GET URL routed through Nginx /storage/
        signed = sign_derived_artifacts(
            storage=storage,
            owner_id=owner_id,
            artifacts=stored,
            expires_in=60,
        )
        assert len(signed) == 2

        edge_https = os.environ.get("EDGE_HTTPS_URL", "https://nginx:8443")
        async with httpx.AsyncClient(verify=False, timeout=15.0) as client:  # noqa: S501 — local dev self-signed TLS
            for artifact in signed:
                assert "/storage/" in artifact.url
                assert "rustfs" not in artifact.url
                # Rewrite host to internal nginx container address while preserving Host: localhost
                path_and_query = artifact.url.split("https://localhost", maxsplit=1)[1]
                resp = await client.get(
                    f"{edge_https}{path_and_query}",
                    headers={"Host": "localhost"},
                )
                assert resp.status_code == 200
                assert resp.content.startswith(b"\x89PNG\r\n\x1a\n")
                assert "attachment" in resp.headers.get("content-disposition", "").lower()
    finally:
        for key in uploaded_keys:
            await storage.delete_object(key)
