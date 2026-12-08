"""Layer 4: SQLAlchemy repositories (sole DB query layer; scope-enforced, never commits)."""

from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.audit_repository import AuditRepository
from app.repositories.auth_token_repository import AuthTokenRepository
from app.repositories.base import ScopedRepository, ScopeViolationError
from app.repositories.campaign_repository import CampaignRepository
from app.repositories.chat_repository import ChatRepository
from app.repositories.document_repository import (
    DocumentRepository,
    FolderRepository,
    TagRepository,
)
from app.repositories.file_repository import FileRepository
from app.repositories.job_repository import JobRepository
from app.repositories.login_event_repository import LoginEventRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.oauth_identity_repository import OAuthIdentityRepository
from app.repositories.reference_repository import ReferenceRepository
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.similarity_repository import SimilarityRepository
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.repositories.user_repository import UserRepository
from app.repositories.workspace_access_repository import WorkspaceAccessRepository
from app.repositories.workspace_repository import WorkspaceRepository

__all__ = [
    "AnalysisRepository",
    "AuditRepository",
    "AuthTokenRepository",
    "CampaignRepository",
    "ChatRepository",
    "DocumentRepository",
    "FileRepository",
    "FolderRepository",
    "JobRepository",
    "LoginEventRepository",
    "NotificationRepository",
    "OAuthIdentityRepository",
    "ReferenceRepository",
    "RefreshTokenRepository",
    "ScopeViolationError",
    "ScopedRepository",
    "SimilarityRepository",
    "SystemSettingsRepository",
    "TagRepository",
    "UserRepository",
    "WorkspaceAccessRepository",
    "WorkspaceRepository",
]
