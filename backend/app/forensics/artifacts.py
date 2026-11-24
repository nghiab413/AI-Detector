"""Derived forensics artifact storage (RustFS `users/{id}/derived/...`) & presigned GET signing."""

import re
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.forensics.base import DerivedOverlay
from app.schemas.analysis import DerivedArtifactOut
from app.services.storage import StorageService, validate_object_key

_SAFE_KIND_RE = re.compile(r"[^a-z0-9_\-]")


class StoredDerivedArtifact(BaseModel):
    """Persisted RustFS metadata stored in `analyses.derived_artifacts` JSONB."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    label: str
    object_key: str
    filename: str
    content_type: str = "image/png"
    width: int = Field(ge=1)
    height: int = Field(ge=1)


def build_derived_object_key(owner_id: uuid.UUID, analysis_id: uuid.UUID, kind: str) -> str:
    """Build strict owner-scoped key `users/{owner_id}/derived/{analysis_id}/{kind}_{id}.png`."""
    safe_kind = _SAFE_KIND_RE.sub("_", kind.lower()).strip("_") or "overlay"
    suffix = uuid.uuid4().hex[:12]
    key = f"users/{owner_id}/derived/{analysis_id}/{safe_kind}_{suffix}.png"
    return validate_object_key(key)


async def persist_derived_overlays(
    *,
    storage: StorageService,
    owner_id: uuid.UUID,
    analysis_id: uuid.UUID,
    overlays: list[DerivedOverlay],
) -> list[StoredDerivedArtifact]:
    """Persist visual overlays (ELA heatmap, copy-move overlay) to private RustFS bucket."""
    stored: list[StoredDerivedArtifact] = []
    for overlay in overlays:
        object_key = build_derived_object_key(owner_id, analysis_id, overlay.kind)
        await storage.put_bytes(
            object_key=object_key,
            data=overlay.png_bytes,
            content_type="image/png",
        )
        stored.append(
            StoredDerivedArtifact(
                kind=overlay.kind,
                label=overlay.label,
                object_key=object_key,
                filename=overlay.filename,
                content_type="image/png",
                width=overlay.width,
                height=overlay.height,
            )
        )
    return stored


def sign_derived_artifacts(
    *,
    storage: StorageService,
    owner_id: uuid.UUID,
    artifacts: list[StoredDerivedArtifact],
    expires_in: int | None = None,
) -> list[DerivedArtifactOut]:
    """Generate short-lived presigned GET URLs strictly verified against `owner_id` prefix."""
    expected_prefix = f"users/{owner_id}/derived/"
    signed_items: list[DerivedArtifactOut] = []
    for item in artifacts:
        if not item.object_key.startswith(expected_prefix):
            raise ValueError("Derived artifact key does not match owner scope")
        presigned = storage.create_presigned_get(
            object_key=item.object_key,
            download_filename=item.filename,
            content_type=item.content_type,
            expires_in=expires_in,
        )
        signed_items.append(
            DerivedArtifactOut(
                kind=item.kind,
                label=item.label,
                url=presigned.url,
                expires_at=presigned.expires_at,
            )
        )
    return signed_items
