"""Read-only aggregate queries for the admin dashboard."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analysis import Analysis
from app.models.file import FileRecord
from app.models.user import User
from app.schemas.admin import (
    AdminAccountOut,
    AdminAccountStatusUpdate,
    AdminCategoryCount,
    AdminDashboardSummary,
    AdminTimePoint,
    PaginatedAdminAccounts,
)


class AdminService:
    """Build admin metrics from existing tables without changing schema."""

    async def get_dashboard(self, session: AsyncSession) -> AdminDashboardSummary:
        total_checks = int(
            (await session.execute(select(func.count(Analysis.id)))).scalar_one()
        )
        total_accounts = int(
            (await session.execute(select(func.count(User.id)))).scalar_one()
        )

        now = datetime.now(UTC)
        new_accounts = int(
            (
                await session.execute(
                    select(func.count(User.id)).where(User.created_at >= now - timedelta(days=7))
                )
            ).scalar_one()
        )

        category_rows = (
            await session.execute(
                select(FileRecord.file_category, func.count(Analysis.id))
                .join(Analysis, Analysis.file_id == FileRecord.id)
                .group_by(FileRecord.file_category)
            )
        ).all()
        category_counts = {"image": 0, "pdf": 0, "docx": 0}
        for category, count in category_rows:
            if category in category_counts:
                category_counts[category] = int(count)

        day_expr = cast(Analysis.created_at, Date)
        day_category_rows = (
            await session.execute(
                select(
                    day_expr.label("day"),
                    FileRecord.file_category,
                    func.count(Analysis.id),
                )
                .join(FileRecord, Analysis.file_id == FileRecord.id)
                .where(Analysis.created_at >= now - timedelta(days=30))
                .group_by(day_expr, FileRecord.file_category)
                .order_by(day_expr)
            )
        ).all()
        counts_by_day: dict[object, dict[str, int]] = {}
        for day, category, count in day_category_rows:
            counts_by_day.setdefault(day, {})[category] = int(count)
        checks_over_time = [
            self._build_time_point(
                date=(now - timedelta(days=offset)).date(),
                category_counts=counts_by_day.get((now - timedelta(days=offset)).date(), {}),
            )
            for offset in range(29, -1, -1)
        ]

        return AdminDashboardSummary(
            total_checks=total_checks,
            checks_by_category=[
                AdminCategoryCount(category=category, count=count)
                for category, count in category_counts.items()
            ],
            total_accounts=total_accounts,
            new_accounts_7_days=new_accounts,
            checks_over_time=checks_over_time,
        )

    async def list_accounts(
        self,
        session: AsyncSession,
        *,
        search: str | None,
        limit: int,
        offset: int,
    ) -> PaginatedAdminAccounts:
        """Return sanitized, paginated account rows with analysis counts."""
        filters: list[Any] = []
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            filters.append(User.email.ilike(f"%{escaped}%", escape="\\"))

        total = int(
            (await session.execute(select(func.count(User.id)).where(*filters))).scalar_one()
        )
        rows = (
            await session.execute(
                select(User, func.count(Analysis.id))
                .outerjoin(Analysis, Analysis.owner_id == User.id)
                .where(*filters)
                .group_by(User.id)
                .order_by(User.created_at.desc(), User.id.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return PaginatedAdminAccounts(
            items=[
                AdminAccountOut(
                    id=user.id,
                    email=user.email,
                    role=user.role,
                    is_active=user.is_active,
                    created_at=user.created_at,
                    analysis_count=int(count),
                )
                for user, count in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def set_account_active(
        self,
        session: AsyncSession,
        *,
        admin_user_id: UUID,
        user_id: UUID,
        payload: AdminAccountStatusUpdate,
    ) -> AdminAccountOut:
        """Lock/unlock an account while preventing an admin from disabling themselves."""
        if user_id == admin_user_id:
            raise ValueError("SELF_STATUS_CHANGE_NOT_ALLOWED")
        user = await session.get(User, user_id)
        if user is None:
            raise LookupError("ACCOUNT_NOT_FOUND")
        user.is_active = payload.is_active
        await session.commit()
        await session.refresh(user)
        count = int(
            (
                await session.execute(
                    select(func.count(Analysis.id)).where(Analysis.owner_id == user.id)
                )
            ).scalar_one()
        )
        return AdminAccountOut(
            id=user.id,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            created_at=user.created_at,
            analysis_count=count,
        )

    @staticmethod
    def _build_time_point(
        *,
        date: date,
        category_counts: dict[str, int],
    ) -> AdminTimePoint:
        image_count = category_counts.get("image", 0)
        pdf_count = category_counts.get("pdf", 0)
        docx_count = category_counts.get("docx", 0)
        return AdminTimePoint(
            date=date,
            count=image_count + pdf_count + docx_count,
            image_count=image_count,
            pdf_count=pdf_count,
            docx_count=docx_count,
        )
