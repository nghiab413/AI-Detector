"""Layer 3: Dynamic System Settings service with per-key validation, Redis cache & Pub/Sub."""

import json
import uuid
from dataclasses import dataclass
from http import HTTPStatus
from typing import Literal

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.schemas.admin_analytics import SystemSettingItemOut, SystemSettingsListResponse
from app.schemas.audit import AuditEventCreate
from app.services.audit import AuditService
from app.services.auth import RequestContext

logger = structlog.get_logger(__name__)

SETTINGS_CACHE_KEY = "sys_settings:cache:v1"
SETTINGS_PUBSUB_CHANNEL = "settings:updated"

SettingValueType = Literal["bool", "int", "str", "string_list"]
SettingCategory = Literal["registration_upload", "thresholds", "quotas_retention", "email"]


@dataclass(frozen=True, slots=True)
class SettingSpec:
    """Declarative validation metadata for one dynamic system setting key."""

    key: str
    value_type: SettingValueType
    category: SettingCategory
    default_value: object
    min_int: int | None = None
    max_int: int | None = None
    max_len: int | None = None
    max_items: int | None = None
    respect_nginx_ceiling: bool = False


SETTINGS_CATALOG: dict[str, SettingSpec] = {
    "registration_enabled": SettingSpec(
        key="registration_enabled",
        value_type="bool",
        category="registration_upload",
        default_value=True,
    ),
    "max_upload_size_mb": SettingSpec(
        key="max_upload_size_mb",
        value_type="int",
        category="registration_upload",
        default_value=20,
        min_int=1,
        max_int=200,
        respect_nginx_ceiling=True,
    ),
    "max_files_per_upload": SettingSpec(
        key="max_files_per_upload",
        value_type="int",
        category="registration_upload",
        default_value=10,
        min_int=1,
        max_int=50,
    ),
    "allowed_extensions": SettingSpec(
        key="allowed_extensions",
        value_type="string_list",
        category="registration_upload",
        default_value=[".jpg", ".jpeg", ".png", ".webp", ".pdf", ".docx"],
        max_items=32,
    ),
    "banned_extensions": SettingSpec(
        key="banned_extensions",
        value_type="string_list",
        category="registration_upload",
        default_value=[".exe", ".bat", ".sh", ".js", ".php", ".html", ".svg"],
        max_items=64,
    ),
    "banned_keywords": SettingSpec(
        key="banned_keywords",
        value_type="string_list",
        category="thresholds",
        default_value=[],
        max_items=200,
    ),
    "large_file_threshold_mb": SettingSpec(
        key="large_file_threshold_mb",
        value_type="int",
        category="quotas_retention",
        default_value=5,
        min_int=1,
        max_int=100,
    ),
    "trash_default_retention_days": SettingSpec(
        key="trash_default_retention_days",
        value_type="int",
        category="quotas_retention",
        default_value=30,
        min_int=7,
        max_int=90,
    ),
    "default_ai_flag_threshold": SettingSpec(
        key="default_ai_flag_threshold",
        value_type="int",
        category="thresholds",
        default_value=70,
        min_int=10,
        max_int=95,
    ),
    "default_similarity_flag_threshold": SettingSpec(
        key="default_similarity_flag_threshold",
        value_type="int",
        category="thresholds",
        default_value=40,
        min_int=10,
        max_int=95,
    ),
    "deepseek_daily_token_budget_per_user": SettingSpec(
        key="deepseek_daily_token_budget_per_user",
        value_type="int",
        category="quotas_retention",
        default_value=50000,
        min_int=10000,
        max_int=5000000,
    ),
    "api_key_rate_limit_per_minute": SettingSpec(
        key="api_key_rate_limit_per_minute",
        value_type="int",
        category="quotas_retention",
        default_value=120,
        min_int=10,
        max_int=1000,
    ),
    "enable_cross_workspace_matching_feature": SettingSpec(
        key="enable_cross_workspace_matching_feature",
        value_type="bool",
        category="thresholds",
        default_value=True,
    ),
    "smtp_from_name": SettingSpec(
        key="smtp_from_name",
        value_type="str",
        category="email",
        default_value="AIDetector",
        max_len=80,
    ),
}


def validate_setting_value(key: str, raw_value: object, *, nginx_max_body_mb: int) -> object:
    """Strictly validate a dynamic setting value against its schema and infrastructure ceiling."""
    spec = SETTINGS_CATALOG.get(key)
    if spec is None:
        raise AppError(
            status_code=HTTPStatus.NOT_FOUND,
            code="SETTING_UNKNOWN_KEY",
            message="Khóa cấu hình không tồn tại.",
            message_key="SETTING_UNKNOWN_KEY",
        )

    if spec.value_type == "bool":
        if not isinstance(raw_value, bool):
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_INVALID_VALUE",
                message="Giá trị cấu hình phải là kiểu boolean.",
                message_key="SETTING_INVALID_VALUE",
            )
        return raw_value

    if spec.value_type == "int":
        if isinstance(raw_value, bool) or not isinstance(raw_value, int):
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_INVALID_VALUE",
                message="Giá trị cấu hình phải là số nguyên.",
                message_key="SETTING_INVALID_VALUE",
            )
        if spec.respect_nginx_ceiling and raw_value > nginx_max_body_mb:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_EXCEEDS_INFRA_LIMIT",
                message=(f"Giới hạn tải lên vượt quá trần Nginx ({nginx_max_body_mb} MB)."),
                message_key="SETTING_EXCEEDS_INFRA_LIMIT",
            )
        if (spec.min_int is not None and raw_value < spec.min_int) or (
            spec.max_int is not None and raw_value > spec.max_int
        ):
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_INVALID_VALUE",
                message="Giá trị số nguyên vượt ngoài phạm vi cho phép.",
                message_key="SETTING_INVALID_VALUE",
            )
        return raw_value

    if spec.value_type == "str":
        if not isinstance(raw_value, str):
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_INVALID_VALUE",
                message="Giá trị cấu hình phải là chuỗi văn bản.",
                message_key="SETTING_INVALID_VALUE",
            )
        cleaned = raw_value.strip()
        if not cleaned or (spec.max_len is not None and len(cleaned) > spec.max_len):
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_INVALID_VALUE",
                message="Độ dài chuỗi cấu hình không hợp lệ.",
                message_key="SETTING_INVALID_VALUE",
            )
        return cleaned

    # string_list
    if not isinstance(raw_value, list):
        raise AppError(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="SETTING_INVALID_VALUE",
            message="Giá trị cấu hình phải là danh sách chuỗi.",
            message_key="SETTING_INVALID_VALUE",
        )
    if spec.max_items is not None and len(raw_value) > spec.max_items:
        raise AppError(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            code="SETTING_INVALID_VALUE",
            message="Số lượng phần tử vượt quá giới hạn cho phép.",
            message_key="SETTING_INVALID_VALUE",
        )
    normalized: list[str] = []
    for item in raw_value:
        if not isinstance(item, str):
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="SETTING_INVALID_VALUE",
                message="Mọi phần tử trong danh sách phải là chuỗi.",
                message_key="SETTING_INVALID_VALUE",
            )
        tok = item.strip().lower()
        if not tok or len(tok) > 64:
            continue
        if key in ("allowed_extensions", "banned_extensions") and not tok.startswith("."):
            tok = f".{tok}"
        if tok not in normalized:
            normalized.append(tok)
    return normalized


class SystemSettingsService:
    """Manage dynamic runtime settings with Redis caching, Pub/Sub invalidation, and audit diffs."""

    def __init__(
        self,
        *,
        settings: Settings,
        audit: AuditService,
        redis: Redis | None = None,
        repo: SystemSettingsRepository | None = None,
    ) -> None:
        self._settings = settings
        self._audit = audit
        self._redis = redis
        self._repo = repo or SystemSettingsRepository()

    def _extract_stored_value(self, key: str, value_json: dict[str, object] | None) -> object:
        spec = SETTINGS_CATALOG[key]
        if not value_json:
            return spec.default_value
        if "value" in value_json:
            return value_json["value"]
        if key == "registration_enabled" and "enabled" in value_json:
            return value_json["enabled"]
        return spec.default_value

    async def list_settings(self, session: AsyncSession) -> SystemSettingsListResponse:
        """Return all dynamic settings merged with defaults and Nginx infrastructure ceiling."""
        persisted = {row.key: row for row in await self._repo.list_all(session)}
        items: list[SystemSettingItemOut] = []
        for key, spec in SETTINGS_CATALOG.items():
            row = persisted.get(key)
            val = (
                self._extract_stored_value(key, dict(row.value_json))
                if row is not None
                else spec.default_value
            )
            items.append(
                SystemSettingItemOut(
                    key=key,
                    value=val,
                    default_value=spec.default_value,
                    value_type=spec.value_type,
                    category=spec.category,
                    updated_by=row.updated_by if row is not None else None,
                    updated_at=row.updated_at if row is not None else None,
                )
            )
        if self._redis is not None:
            try:
                cache_payload = {item.key: item.value for item in items}
                await self._redis.set(
                    SETTINGS_CACHE_KEY,
                    json.dumps(cache_payload),
                    ex=self._settings.settings_cache_ttl_seconds,
                )
            except Exception:
                logger.warning("system_settings_cache_write_failed")
        return SystemSettingsListResponse(
            nginx_max_body_mb=self._settings.nginx_max_body_mb,
            items=items,
        )

    async def update_setting(
        self,
        session: AsyncSession,
        *,
        actor_id: uuid.UUID,
        key: str,
        raw_value: object,
        ctx: RequestContext,
    ) -> SystemSettingItemOut:
        """Validate, persist, and audit a dynamic setting change (caller commits & invalidates)."""
        validated = validate_setting_value(
            key, raw_value, nginx_max_body_mb=self._settings.nginx_max_body_mb
        )
        spec = SETTINGS_CATALOG[key]
        existing = await self._repo.get_row(session, key)
        old_val = (
            self._extract_stored_value(key, dict(existing.value_json))
            if existing is not None
            else spec.default_value
        )

        stored_json: dict[str, object] = {"value": validated}
        if key == "registration_enabled" and isinstance(validated, bool):
            stored_json["enabled"] = validated

        saved = await self._repo.upsert(
            session,
            key=key,
            value_json=stored_json,
            updated_by=actor_id,
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor_id,
                event_type="admin.setting_updated",
                resource_type="system_setting",
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"key": key},
                before_json={key: old_val},
                after_json={key: validated},
            ),
        )
        return SystemSettingItemOut(
            key=key,
            value=validated,
            default_value=spec.default_value,
            value_type=spec.value_type,
            category=spec.category,
            updated_by=saved.updated_by,
            updated_at=saved.updated_at,
        )

    async def invalidate_cache_and_broadcast(self, *, key: str) -> None:
        """Clear Redis cache and publish invalidation event to all backend/worker instances."""
        if self._redis is None:
            return
        try:
            await self._redis.delete(SETTINGS_CACHE_KEY)
            await self._redis.publish(
                SETTINGS_PUBSUB_CHANNEL,
                json.dumps({"key": key}),
            )
        except Exception:
            logger.warning("system_settings_invalidation_failed", key=key)
