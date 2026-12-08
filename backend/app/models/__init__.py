"""Re-export all ORM models so Alembic metadata discovery sees every table."""

from app.models.analysis import Analysis, AnalysisSignal, RevisionSuggestion
from app.models.audit_log import AuditLog
from app.models.auth_v2 import (
    EmailVerificationToken,
    LoginEvent,
    PasswordResetToken,
    SystemSetting,
)
from app.models.campaign import Campaign, Notification
from app.models.chat import ChatMessage, ChatSession
from app.models.document import Document, DocumentTag, DocumentVersion, Folder, Tag
from app.models.file import FileRecord
from app.models.job import Job
from app.models.oauth_identity import OAuthIdentity
from app.models.refresh_token import RefreshToken
from app.models.review import (
    Appeal,
    AppealAttachment,
    Review,
    ReviewNote,
    ReviewNoteRevision,
    ReviewNoteTemplate,
)
from app.models.similarity import (
    DocumentFingerprint,
    ReferenceDocument,
    SimilarityMatch,
    SimilarityResult,
)
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceInvite, WorkspaceMember

__all__ = [
    "Analysis",
    "AnalysisSignal",
    "Appeal",
    "AppealAttachment",
    "AuditLog",
    "Campaign",
    "ChatMessage",
    "ChatSession",
    "Document",
    "DocumentFingerprint",
    "DocumentTag",
    "DocumentVersion",
    "EmailVerificationToken",
    "FileRecord",
    "Folder",
    "Job",
    "LoginEvent",
    "Notification",
    "OAuthIdentity",
    "PasswordResetToken",
    "ReferenceDocument",
    "RefreshToken",
    "Review",
    "ReviewNote",
    "ReviewNoteRevision",
    "ReviewNoteTemplate",
    "RevisionSuggestion",
    "SimilarityMatch",
    "SimilarityResult",
    "SystemSetting",
    "Tag",
    "User",
    "Workspace",
    "WorkspaceInvite",
    "WorkspaceMember",
]
