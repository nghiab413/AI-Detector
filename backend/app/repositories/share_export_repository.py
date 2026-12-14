"""Layer 4: Scoped SQLAlchemy repository for Share Links, Exports, API Keys & Webhooks."""

import uuid
from datetime import datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.analysis import Analysis, AnalysisSignal
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.review import Review
from app.models.sharing_export_api import (
    ApiKey,
    ExportArtifact,
    ShareLink,
    ShareLinkView,
    Webhook,
    WebhookDelivery,
)
from app.models.similarity import SimilarityMatch, SimilarityResult
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.base import ScopedRepository


class ShareExportRepository(ScopedRepository):
    """Sole SQLAlchemy data layer for Phase 12 sharing, exports, API keys & webhooks."""

    # --- Documents helper ---

    async def get_document_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> Document | None:
        """Load an active document enforcing workspace & `owner_only` isolation."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Document).where(
            Document.id == document_id,
            Document.workspace_id == checked.workspace_id,
            Document.deleted_at.is_(None),
        )
        if checked.owner_only:
            stmt = stmt.where(Document.owner_id == checked.actor_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    # --- Share Links ---

    async def create_share_link(self, session: AsyncSession, *, link: ShareLink) -> ShareLink:
        """Stage a new ShareLink row."""
        session.add(link)
        await session.flush()
        await session.refresh(link)
        return link

    async def list_share_links_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> list[ShareLink]:
        """List share links for a document inside `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(ShareLink)
            .where(
                ShareLink.workspace_id == checked.workspace_id,
                ShareLink.document_id == document_id,
            )
            .order_by(ShareLink.created_at.desc())
        )
        if checked.owner_only:
            stmt = stmt.where(ShareLink.created_by == checked.actor_id)
        return list((await session.execute(stmt)).scalars().all())

    async def get_share_link_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        link_id: uuid.UUID,
    ) -> ShareLink | None:
        """Load one share link scoped to workspace/document/owner."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(ShareLink).where(
            ShareLink.id == link_id,
            ShareLink.document_id == document_id,
            ShareLink.workspace_id == checked.workspace_id,
        )
        if checked.owner_only:
            stmt = stmt.where(ShareLink.created_by == checked.actor_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_active_share_link_by_token_hash_public(
        self,
        session: AsyncSession,
        *,
        token_hash: str,
        now: datetime,
    ) -> ShareLink | None:
        """Public lookup of an active, non-expired, non-exhausted share link by SHA-256 hash."""
        stmt = (
            select(ShareLink)
            .join(Document, Document.id == ShareLink.document_id)
            .where(
                ShareLink.token_hash == token_hash,
                ShareLink.revoked_at.is_(None),
                ShareLink.expires_at > now,
                Document.deleted_at.is_(None),
                or_(ShareLink.max_views.is_(None), ShareLink.view_count < ShareLink.max_views),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def increment_share_view_atomic_public(
        self,
        session: AsyncSession,
        *,
        link_id: uuid.UUID,
        now: datetime,
    ) -> ShareLink | None:
        """Atomically increment `view_count` ONLY if link is still active & below `max_views`."""
        stmt = (
            update(ShareLink)
            .where(
                ShareLink.id == link_id,
                ShareLink.revoked_at.is_(None),
                ShareLink.expires_at > now,
                or_(ShareLink.max_views.is_(None), ShareLink.view_count < ShareLink.max_views),
            )
            .values(view_count=ShareLink.view_count + 1)
            .returning(ShareLink)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def record_share_view_public(
        self,
        session: AsyncSession,
        *,
        view: ShareLinkView,
    ) -> None:
        """Stage a privacy-safe ShareLinkView row (hashed IP only)."""
        session.add(view)
        await session.flush()

    async def load_public_report_snapshot(
        self,
        session: AsyncSession,
        *,
        document_id: uuid.UUID,
        version_id: uuid.UUID | None,
    ) -> tuple[
        Document | None,
        str | None,
        Analysis | None,
        list[AnalysisSignal],
        SimilarityResult | None,
    ]:
        """Load minimal allowlisted document/AI/similarity data for a verified public share."""
        doc = (
            await session.execute(
                select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if doc is None:
            return None, None, None, [], None

        author_name = (
            await session.execute(
                select(func.coalesce(User.display_name, User.email)).where(User.id == doc.owner_id)
            )
        ).scalar_one_or_none()
        target_ver_id = version_id or doc.current_version_id
        analysis: Analysis | None = None
        signals: list[AnalysisSignal] = []
        sim: SimilarityResult | None = None
        if target_ver_id is not None:
            analysis = (
                await session.execute(
                    select(Analysis)
                    .where(
                        Analysis.document_version_id == target_ver_id,
                        Analysis.status == "done",
                    )
                    .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if analysis is not None:
                signals = list(
                    (
                        await session.execute(
                            select(AnalysisSignal)
                            .where(AnalysisSignal.analysis_id == analysis.id)
                            .order_by(AnalysisSignal.value.desc().nullslast())
                        )
                    )
                    .scalars()
                    .all()
                )
            sim = (
                await session.execute(
                    select(SimilarityResult)
                    .where(
                        SimilarityResult.document_version_id == target_ver_id,
                        SimilarityResult.status == "completed",
                    )
                    .order_by(SimilarityResult.run_no.desc(), SimilarityResult.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        return doc, str(author_name) if author_name else None, analysis, signals, sim

    # --- Export Artifacts ---

    async def create_export_artifact(
        self, session: AsyncSession, *, artifact: ExportArtifact
    ) -> ExportArtifact:
        """Stage a new ExportArtifact row."""
        session.add(artifact)
        await session.flush()
        await session.refresh(artifact)
        return artifact

    async def get_export_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        export_id: uuid.UUID,
    ) -> ExportArtifact | None:
        """Load an ExportArtifact enforcing workspace & creator isolation (anti-IDOR)."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(ExportArtifact).where(
            ExportArtifact.id == export_id,
            ExportArtifact.workspace_id == checked.workspace_id,
        )
        if checked.owner_only:
            stmt = stmt.where(ExportArtifact.created_by == checked.actor_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_export_by_verify_code_public(
        self, session: AsyncSession, *, verify_code: str
    ) -> ExportArtifact | None:
        """Public lookup of a completed PDF export by its verification code."""
        stmt = select(ExportArtifact).where(
            ExportArtifact.verify_code == verify_code,
            ExportArtifact.export_type == "pdf_report",
            ExportArtifact.status == "completed",
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_export_for_worker_system(
        self, session: AsyncSession, *, export_id: uuid.UUID
    ) -> ExportArtifact | None:
        """Worker-only lookup of an ExportArtifact."""
        return (
            await session.execute(select(ExportArtifact).where(ExportArtifact.id == export_id))
        ).scalar_one_or_none()

    async def load_pdf_export_bundle_system(
        self,
        session: AsyncSession,
        *,
        document_id: uuid.UUID,
        version_id: uuid.UUID | None,
    ) -> dict[str, object] | None:
        """Load workspace, campaign, document, AI, similarity, and reviews for PDF worker."""
        doc = (
            await session.execute(
                select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if doc is None:
            return None
        ws_name = (
            await session.execute(select(Workspace.name).where(Workspace.id == doc.workspace_id))
        ).scalar_one_or_none()
        camp_title: str | None = None
        if doc.campaign_id is not None:
            ct = (
                await session.execute(select(Campaign.title).where(Campaign.id == doc.campaign_id))
            ).scalar_one_or_none()
            camp_title = str(ct) if ct else None
        author_name = (
            await session.execute(
                select(func.coalesce(User.display_name, User.email)).where(User.id == doc.owner_id)
            )
        ).scalar_one_or_none()

        target_vid = version_id or doc.current_version_id
        version: DocumentVersion | None = None
        analysis: Analysis | None = None
        signals: list[AnalysisSignal] = []
        sim: SimilarityResult | None = None
        sim_matches: list[SimilarityMatch] = []
        if target_vid is not None:
            version = (
                await session.execute(
                    select(DocumentVersion).where(DocumentVersion.id == target_vid)
                )
            ).scalar_one_or_none()
            analysis = (
                await session.execute(
                    select(Analysis)
                    .where(Analysis.document_version_id == target_vid, Analysis.status == "done")
                    .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if analysis is not None:
                signals = list(
                    (
                        await session.execute(
                            select(AnalysisSignal).where(AnalysisSignal.analysis_id == analysis.id)
                        )
                    )
                    .scalars()
                    .all()
                )
            sim = (
                await session.execute(
                    select(SimilarityResult)
                    .where(
                        SimilarityResult.document_version_id == target_vid,
                        SimilarityResult.status == "completed",
                    )
                    .order_by(SimilarityResult.run_no.desc(), SimilarityResult.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if sim is not None:
                sim_matches = list(
                    (
                        await session.execute(
                            select(SimilarityMatch)
                            .where(SimilarityMatch.similarity_result_id == sim.id)
                            .order_by(SimilarityMatch.similarity_percent.desc())
                            .limit(15)
                        )
                    )
                    .scalars()
                    .all()
                )

        reviews = list(
            (
                await session.execute(
                    select(Review, func.coalesce(User.display_name, User.email))
                    .join(User, User.id == Review.reviewer_id)
                    .where(Review.document_id == doc.id)
                    .order_by(Review.created_at.desc())
                    .limit(10)
                )
            ).all()
        )
        return {
            "document": doc,
            "workspace_name": str(ws_name or ""),
            "campaign_title": camp_title,
            "author_name": str(author_name) if author_name else None,
            "version": version,
            "analysis": analysis,
            "signals": signals,
            "similarity": sim,
            "similarity_matches": sim_matches,
            "reviews": reviews,
        }

    async def list_tabular_export_rows_system(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        owner_only_user_id: uuid.UUID | None,
        campaign_id: uuid.UUID | None,
        status_filter: str | None,
        max_rows: int,
    ) -> list[tuple[Document, str | None, str | None, float | None, float | None]]:
        """Load bounded tabular rows for CSV/XLSX worker honoring role & campaign filters."""
        ai_col = (
            select(Analysis.ai_probability)
            .where(
                Analysis.document_version_id == Document.current_version_id,
                Analysis.status == "done",
            )
            .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        sim_col = (
            select(
                func.coalesce(
                    SimilarityResult.effective_similarity_score,
                    SimilarityResult.similarity_score,
                )
            )
            .where(
                SimilarityResult.document_version_id == Document.current_version_id,
                SimilarityResult.status == "completed",
            )
            .order_by(SimilarityResult.run_no.desc(), SimilarityResult.created_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        conditions = [
            Document.workspace_id == workspace_id,
            Document.deleted_at.is_(None),
        ]
        if owner_only_user_id is not None:
            conditions.append(Document.owner_id == owner_only_user_id)
        if campaign_id is not None:
            conditions.append(Document.campaign_id == campaign_id)
        if status_filter is not None:
            conditions.append(Document.submission_status == status_filter)

        stmt = (
            select(
                Document,
                Campaign.title,
                func.coalesce(User.display_name, User.email),
                ai_col,
                sim_col,
            )
            .outerjoin(Campaign, Campaign.id == Document.campaign_id)
            .outerjoin(User, User.id == Document.owner_id)
            .where(*conditions)
            .order_by(Document.created_at.desc())
            .limit(max_rows)
        )
        rows = (await session.execute(stmt)).all()
        return [
            (
                r[0],
                str(r[1]) if r[1] is not None else None,
                str(r[2]) if r[2] is not None else None,
                float(r[3]) if r[3] is not None else None,
                float(r[4]) if r[4] is not None else None,
            )
            for r in rows
        ]

    # --- Personal API Keys ---

    async def create_api_key(self, session: AsyncSession, *, key: ApiKey) -> ApiKey:
        """Stage a new Personal API Key row."""
        session.add(key)
        await session.flush()
        await session.refresh(key)
        return key

    async def list_api_keys_scoped(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> list[ApiKey]:
        """List caller's own personal API keys."""
        checked = self.require_scope(scope)
        stmt = (
            select(ApiKey)
            .where(ApiKey.user_id == checked.actor_id)
            .order_by(ApiKey.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_api_key_scoped(
        self, session: AsyncSession, *, scope: AccessScope, key_id: uuid.UUID
    ) -> ApiKey | None:
        """Load one API key belonging strictly to `scope.actor_id`."""
        checked = self.require_scope(scope)
        stmt = select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == checked.actor_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_api_key_by_hash_system(
        self, session: AsyncSession, *, key_hash: str
    ) -> tuple[ApiKey, User] | None:
        """Authenticate a `Bearer ak_...` token by its SHA-256 hash."""
        stmt = (
            select(ApiKey, User)
            .join(User, User.id == ApiKey.user_id)
            .where(ApiKey.key_hash == key_hash)
        )
        row = (await session.execute(stmt)).one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def touch_api_key_last_used_system(
        self, session: AsyncSession, *, key_id: uuid.UUID, now: datetime
    ) -> None:
        """Update `last_used_at` timestamp on successful API key authentication."""
        await session.execute(update(ApiKey).where(ApiKey.id == key_id).values(last_used_at=now))

    # --- Webhooks & Deliveries ---

    async def count_webhooks_scoped(self, session: AsyncSession, *, scope: AccessScope) -> int:
        """Count webhooks configured in `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(func.count(Webhook.id)).where(Webhook.workspace_id == checked.workspace_id)
        return int((await session.execute(stmt)).scalar_one())

    async def create_webhook(self, session: AsyncSession, *, webhook: Webhook) -> Webhook:
        """Stage a new workspace webhook."""
        session.add(webhook)
        await session.flush()
        await session.refresh(webhook)
        return webhook

    async def list_webhooks_scoped(
        self, session: AsyncSession, *, scope: AccessScope
    ) -> list[Webhook]:
        """List webhooks belonging to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = (
            select(Webhook)
            .where(Webhook.workspace_id == checked.workspace_id)
            .order_by(Webhook.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_webhook_scoped(
        self, session: AsyncSession, *, scope: AccessScope, webhook_id: uuid.UUID
    ) -> Webhook | None:
        """Load one webhook belonging strictly to `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(Webhook).where(
            Webhook.id == webhook_id, Webhook.workspace_id == checked.workspace_id
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def delete_webhook(self, session: AsyncSession, *, webhook: Webhook) -> None:
        """Delete a workspace webhook (cascades deliveries)."""
        await session.delete(webhook)
        await session.flush()

    async def create_delivery(
        self, session: AsyncSession, *, delivery: WebhookDelivery
    ) -> WebhookDelivery:
        """Stage a new WebhookDelivery row."""
        session.add(delivery)
        await session.flush()
        await session.refresh(delivery)
        return delivery

    async def list_deliveries_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[WebhookDelivery], int]:
        """List delivery attempts for a webhook in `scope.workspace_id`."""
        checked = self.require_scope(scope, require_workspace=True)
        total = int(
            (
                await session.execute(
                    select(func.count(WebhookDelivery.id)).where(
                        WebhookDelivery.workspace_id == checked.workspace_id,
                        WebhookDelivery.webhook_id == webhook_id,
                    )
                )
            ).scalar_one()
        )
        stmt = (
            select(WebhookDelivery)
            .where(
                WebhookDelivery.workspace_id == checked.workspace_id,
                WebhookDelivery.webhook_id == webhook_id,
            )
            .order_by(WebhookDelivery.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await session.execute(stmt)).scalars().all()), total

    async def get_delivery_scoped(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        webhook_id: uuid.UUID,
        delivery_id: uuid.UUID,
    ) -> WebhookDelivery | None:
        """Load one delivery record scoped to workspace and webhook."""
        checked = self.require_scope(scope, require_workspace=True)
        stmt = select(WebhookDelivery).where(
            WebhookDelivery.id == delivery_id,
            WebhookDelivery.webhook_id == webhook_id,
            WebhookDelivery.workspace_id == checked.workspace_id,
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def list_active_webhooks_for_event_system(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        event_type: str,
    ) -> list[Webhook]:
        """Find all active workspace webhooks subscribed to `event_type`."""
        stmt = select(Webhook).where(
            Webhook.workspace_id == workspace_id,
            Webhook.is_active.is_(True),
            Webhook.events.contains([event_type]),
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_delivery_with_webhook_for_worker_system(
        self, session: AsyncSession, *, delivery_id: uuid.UUID
    ) -> tuple[WebhookDelivery, Webhook] | None:
        """Worker-only lookup loading a WebhookDelivery together with its parent Webhook."""
        stmt = (
            select(WebhookDelivery, Webhook)
            .join(Webhook, Webhook.id == WebhookDelivery.webhook_id)
            .where(WebhookDelivery.id == delivery_id)
        )
        row = (await session.execute(stmt)).one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def load_pdf_export_context_system(
        self,
        session: AsyncSession,
        *,
        document_id: uuid.UUID,
        version_id: uuid.UUID | None,
    ) -> tuple[
        Document | None,
        DocumentVersion | None,
        Workspace | None,
        Campaign | None,
        User | None,
        Analysis | None,
        list[AnalysisSignal],
        SimilarityResult | None,
    ]:
        """Worker-only read loading full document/analysis/similarity context for PDF+QR."""
        doc = await session.get(Document, document_id)
        if doc is None or doc.deleted_at is not None:
            return None, None, None, None, None, None, [], None
        resolved_vid = version_id or doc.current_version_id
        ver = await session.get(DocumentVersion, resolved_vid) if resolved_vid else None
        ws = await session.get(Workspace, doc.workspace_id)
        campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
        owner = await session.get(User, doc.owner_id)

        analysis: Analysis | None = None
        signals: list[AnalysisSignal] = []
        sim: SimilarityResult | None = None
        if ver is not None:
            analysis = (
                await session.execute(
                    select(Analysis)
                    .where(Analysis.document_version_id == ver.id, Analysis.status == "done")
                    .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if analysis is not None:
                signals = list(
                    (
                        await session.execute(
                            select(AnalysisSignal)
                            .where(AnalysisSignal.analysis_id == analysis.id)
                            .order_by(AnalysisSignal.value.desc().nullslast())
                            .limit(12)
                        )
                    )
                    .scalars()
                    .all()
                )
            sim = (
                await session.execute(
                    select(SimilarityResult)
                    .where(
                        SimilarityResult.document_version_id == ver.id,
                        SimilarityResult.status == "completed",
                    )
                    .order_by(SimilarityResult.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        return doc, ver, ws, campaign, owner, analysis, signals, sim

    async def load_tabular_export_rows_system(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        campaign_id: uuid.UUID | None,
        status_filter: str | None,
        owner_only_user_id: uuid.UUID | None,
        limit: int = 5000,
    ) -> list[tuple[Document, User | None, float | None, float | None]]:
        """Worker-only read loading workspace submission rows for CSV/XLSX export."""
        stmt = select(Document).where(
            Document.workspace_id == workspace_id,
            Document.deleted_at.is_(None),
        )
        if campaign_id is not None:
            stmt = stmt.where(Document.campaign_id == campaign_id)
        if status_filter:
            stmt = stmt.where(Document.submission_status == status_filter)
        if owner_only_user_id is not None:
            stmt = stmt.where(Document.owner_id == owner_only_user_id)
        docs = list(
            (await session.execute(stmt.order_by(Document.created_at.desc()).limit(limit)))
            .scalars()
            .all()
        )
        owner_ids = {d.owner_id for d in docs}
        owners_map: dict[uuid.UUID, User] = {}
        if owner_ids:
            u_stmt = select(User).where(User.id.in_(owner_ids))
            owners_map = {u.id: u for u in (await session.execute(u_stmt)).scalars().all()}

        out: list[tuple[Document, User | None, float | None, float | None]] = []
        for doc in docs:
            ai_val: float | None = None
            sim_val: float | None = None
            if doc.current_version_id is not None:
                a_row = (
                    await session.execute(
                        select(Analysis.ai_probability)
                        .where(
                            Analysis.document_version_id == doc.current_version_id,
                            Analysis.status == "done",
                        )
                        .order_by(Analysis.run_no.desc(), Analysis.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if a_row is not None:
                    ai_val = round(float(a_row), 2)
                s_row = (
                    await session.execute(
                        select(SimilarityResult.similarity_score)
                        .where(
                            SimilarityResult.document_version_id == doc.current_version_id,
                            SimilarityResult.status == "completed",
                        )
                        .order_by(SimilarityResult.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if s_row is not None:
                    sim_val = round(float(s_row), 2)
            out.append((doc, owners_map.get(doc.owner_id), ai_val, sim_val))
        return out
