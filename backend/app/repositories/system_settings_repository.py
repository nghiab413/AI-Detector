"""SystemSettings repository — sole SQLAlchemy boundary for `system_settings`."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth_v2 import SystemSetting


class SystemSettingsRepository:
    """Data-access methods for dynamic runtime flags (never commits)."""

    async def get_value(self, session: AsyncSession, key: str) -> dict[str, object] | None:
        """Fetch raw setting dict for `key`, or None if unset."""
        row = await session.get(SystemSetting, key)
        return dict(row.value_json) if row is not None else None

    async def is_registration_enabled(self, session: AsyncSession) -> bool:
        """Return whether self-service registration is currently enabled (default True)."""
        val = await self.get_value(session, "registration_enabled")
        if val is None:
            return True
        enabled = val.get("enabled")
        return bool(enabled) if isinstance(enabled, bool) else True
