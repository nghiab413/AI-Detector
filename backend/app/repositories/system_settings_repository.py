"""SystemSettings repository — sole SQLAlchemy boundary for `system_settings`."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth_v2 import SystemSetting


class SystemSettingsRepository:
    """Data-access methods for dynamic runtime flags & operational limits (never commits)."""

    async def get_row(self, session: AsyncSession, key: str) -> SystemSetting | None:
        """Fetch raw `SystemSetting` ORM row for `key`, or None if unset."""
        return await session.get(SystemSetting, key)

    async def list_all(self, session: AsyncSession) -> list[SystemSetting]:
        """List all persisted dynamic system settings ordered by key."""
        stmt = select(SystemSetting).order_by(SystemSetting.key.asc())
        return list((await session.execute(stmt)).scalars().all())

    async def upsert(
        self,
        session: AsyncSession,
        *,
        key: str,
        value_json: dict[str, object],
        updated_by: uuid.UUID,
    ) -> SystemSetting:
        """Insert or update a dynamic setting row without committing."""
        row = await session.get(SystemSetting, key)
        if row is None:
            row = SystemSetting(key=key, value_json=value_json, updated_by=updated_by)
            session.add(row)
        else:
            row.value_json = value_json
            row.updated_by = updated_by
        await session.flush()
        await session.refresh(row)
        return row

    async def get_value(self, session: AsyncSession, key: str) -> dict[str, object] | None:
        """Fetch raw setting dict for `key`, or None if unset."""
        row = await session.get(SystemSetting, key)
        return dict(row.value_json) if row is not None else None

    async def is_registration_enabled(self, session: AsyncSession) -> bool:
        """Return whether self-service registration is currently enabled (default True)."""
        val = await self.get_value(session, "registration_enabled")
        if val is None:
            return True
        raw = val.get("value") if "value" in val else val.get("enabled")
        return bool(raw) if isinstance(raw, bool) else True

    async def get_max_upload_size_mb(self, session: AsyncSession, *, default: int = 20) -> int:
        """Read global max upload limit (MB) from system_settings safely."""
        val = await self.get_value(session, "max_upload_size_mb")
        if val is None:
            return default
        raw = val.get("value")
        if isinstance(raw, bool) or not isinstance(raw, int):
            return default
        return raw if 1 <= raw <= 200 else default

    async def get_max_files_per_upload(self, session: AsyncSession, *, default: int = 10) -> int:
        """Read global max files per upload batch safely."""
        val = await self.get_value(session, "max_files_per_upload")
        if val is None:
            return default
        raw = val.get("value")
        if isinstance(raw, bool) or not isinstance(raw, int):
            return default
        return raw if 1 <= raw <= 50 else default

    async def get_banned_extensions(
        self, session: AsyncSession, *, default: tuple[str, ...] = ()
    ) -> list[str]:
        """Read normalized lowercase banned file extensions (e.g. `.exe`, `.html`)."""
        val = await self.get_value(session, "banned_extensions")
        if val is None:
            return list(default)
        raw = val.get("value")
        if not isinstance(raw, list):
            return list(default)
        return [str(ext).strip().lower() for ext in raw if isinstance(ext, str) and ext.strip()]
