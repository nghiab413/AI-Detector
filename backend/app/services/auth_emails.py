"""Privacy-safe authentication notification builders and device summarization helpers."""

import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import quote

from app.core.i18n import normalize_locale
from app.services.queue import JobQueueService


@dataclass(frozen=True, slots=True)
class OutgoingEmail:
    """Pending localized email dispatched strictly after database transaction commit."""

    to_email: str
    subject: str
    template_name: str
    context: dict[str, object]
    text_fallback: str | None = None
    locale: str = "vi"


def sanitize_user_agent(raw_ua: str | None) -> str | None:
    """Return bounded printable user-agent string (never raw control chars)."""
    if not raw_ua:
        return None
    cleaned = "".join(ch for ch in raw_ua if ch.isprintable()).strip()
    return cleaned[:160] if cleaned else None


def summarize_device(raw_ua: str | None) -> str:
    """Derive a clean human-readable browser + OS label from User-Agent."""
    if not raw_ua:
        return "Unknown device"
    ua = raw_ua.lower()

    if "edg/" in ua or "edge/" in ua:
        browser = "Edge"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "chrome/" in ua and "chromium" not in ua:
        browser = "Chrome"
    elif "safari/" in ua and "chrome/" not in ua:
        browser = "Safari"
    elif "curl/" in ua or "httpx" in ua or "python" in ua:
        browser = "API Client"
    else:
        browser = "Browser"

    if "windows" in ua:
        os_name = "Windows"
    elif "iphone" in ua or "ipad" in ua or "ios" in ua:
        os_name = "iOS"
    elif "android" in ua:
        os_name = "Android"
    elif "mac os" in ua or "macintosh" in ua:
        os_name = "macOS"
    elif "linux" in ua:
        os_name = "Linux"
    else:
        os_name = "Unknown OS"

    return f"{browser} on {os_name}"


def approx_region(ip_address: str | None) -> str | None:
    """Return coarse non-identifying network label without storing or exposing raw IP."""
    if not ip_address:
        return None
    try:
        parsed = ipaddress.ip_address(ip_address.strip())
    except ValueError:
        return None
    if parsed.is_loopback or parsed.is_private:
        return "Private / Local Network"
    return "Public Internet"


def _origin_base(public_origin: str) -> str:
    return public_origin.rstrip("/")


def build_verification_email(
    *,
    to_email: str,
    raw_token: str,
    public_origin: str,
    locale: str | None,
    ttl_hours: int,
) -> OutgoingEmail:
    """Build bilingual verification email without exposing raw tokens in logs."""
    lang = normalize_locale(locale)
    action_url = f"{_origin_base(public_origin)}/verify-email?token={quote(raw_token, safe='')}"
    ttl_minutes = max(1, ttl_hours * 60)
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject="Verify your AIDetector email address",
            template_name="verify_email.html",
            context={"action_url": action_url, "ttl_minutes": ttl_minutes},
            text_fallback=f"Verify your AIDetector email address: {action_url}",
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject="Xác minh địa chỉ email AIDetector",
        template_name="verify_email.html",
        context={"action_url": action_url, "ttl_minutes": ttl_minutes},
        text_fallback=f"Xác minh địa chỉ email AIDetector của bạn: {action_url}",
        locale="vi",
    )


def build_password_reset_email(
    *,
    to_email: str,
    raw_token: str,
    public_origin: str,
    locale: str | None,
    ttl_minutes: int,
) -> OutgoingEmail:
    """Build single-use 15-minute password-reset email."""
    lang = normalize_locale(locale)
    action_url = f"{_origin_base(public_origin)}/reset-password?token={quote(raw_token, safe='')}"
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject="AIDetector password reset request",
            template_name="reset_password.html",
            context={"action_url": action_url, "ttl_minutes": ttl_minutes},
            text_fallback=(
                f"Reset your AIDetector password (valid for {ttl_minutes} min): {action_url}"
            ),
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject="Yêu cầu đặt lại mật khẩu AIDetector",
        template_name="reset_password.html",
        context={"action_url": action_url, "ttl_minutes": ttl_minutes},
        text_fallback=f"Đặt lại mật khẩu AIDetector (hiệu lực {ttl_minutes} phút): {action_url}",
        locale="vi",
    )


def build_password_changed_email(
    *,
    to_email: str,
    public_origin: str,
    locale: str | None,
) -> OutgoingEmail:
    """Build security alert confirming account password was changed."""
    lang = normalize_locale(locale)
    action_url = f"{_origin_base(public_origin)}/settings"
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject="Your AIDetector password was changed",
            template_name="notification.html",
            context={
                "heading": "Password changed successfully",
                "body": (
                    "The password for your AIDetector account was just updated. If this was "
                    "not you, reset your password immediately and review active sessions."
                ),
                "action_url": action_url,
                "action_label": "Review security settings",
                "note": "All other active sessions were revoked automatically.",
            },
            text_fallback="Your AIDetector password was just changed.",
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject="Mật khẩu tài khoản AIDetector đã được thay đổi",
        template_name="notification.html",
        context={
            "heading": "Mật khẩu đã được thay đổi",
            "body": (
                "Mật khẩu cho tài khoản AIDetector của bạn vừa được cập nhật. "
                "Nếu bạn không thực hiện thao tác này, hãy đặt lại mật khẩu và kiểm tra phiên ngay."
            ),
            "action_url": action_url,
            "action_label": "Kiểm tra bảo mật tài khoản",
            "note": "Các phiên đăng nhập cũ khác đã được thu hồi tự động.",
        },
        text_fallback="Mật khẩu tài khoản AIDetector của bạn vừa được thay đổi.",
        locale="vi",
    )


def build_new_device_login_email(
    *,
    to_email: str,
    device_summary: str,
    region_approx: str | None,
    public_origin: str,
    locale: str | None,
) -> OutgoingEmail:
    """Build security alert notifying user of sign-in from a previously unseen device."""
    lang = normalize_locale(locale)
    action_url = f"{_origin_base(public_origin)}/settings"
    region_part = f" ({region_approx})" if region_approx else ""
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject="New device sign-in on your AIDetector account",
            template_name="notification.html",
            context={
                "heading": "Sign-in from a new device detected",
                "body": (
                    f"A successful sign-in was recorded from {device_summary}{region_part}. "
                    "If this was you, no action is needed."
                ),
                "action_url": action_url,
                "action_label": "Inspect login activity",
                "note": "If you do not recognize this device, change your password right away.",
            },
            text_fallback=f"New sign-in detected from {device_summary}{region_part}.",
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject="Cảnh báo đăng nhập từ thiết bị mới trên AIDetector",
        template_name="notification.html",
        context={
            "heading": "Phát hiện đăng nhập từ thiết bị mới",
            "body": (
                "Hệ thống ghi nhận một lượt đăng nhập thành công từ "
                f"{device_summary}{region_part}. Nếu đây là bạn, bạn có thể bỏ qua thông báo này."
            ),
            "action_url": action_url,
            "action_label": "Xem nhật ký đăng nhập",
            "note": "Nếu không phải bạn, hãy đổi mật khẩu và thu hồi phiên ngay lập tức.",
        },
        text_fallback=f"Phát hiện đăng nhập từ thiết bị mới: {device_summary}{region_part}.",
        locale="vi",
    )


async def dispatch_outgoing_emails(
    queue: JobQueueService | None,
    emails: Sequence[OutgoingEmail],
) -> None:
    """Enqueue pending emails onto the `default` worker queue after DB commit."""
    if queue is None or not emails:
        return
    for item in emails:
        await queue.enqueue_email(
            to_email=item.to_email,
            subject=item.subject,
            template_name=item.template_name,
            context=item.context,
            text_fallback=item.text_fallback,
            locale=item.locale,
        )


def _strip_crlf(raw: str) -> str:
    return " ".join(raw.replace("\r", " ").replace("\n", " ").split())


def build_workspace_invite_email(
    *,
    to_email: str,
    workspace_name: str,
    inviter_name: str,
    role: str,
    raw_token: str,
    public_origin: str,
    locale: str | None,
    ttl_days: int,
) -> OutgoingEmail:
    """Build autoescaped bilingual email invitation for joining a workspace."""
    lang = normalize_locale(locale)
    action_url = (
        f"{_origin_base(public_origin)}/workspaces/accept-invite?token={quote(raw_token, safe='')}"
    )
    safe_ws_subject = _strip_crlf(workspace_name)[:80]
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject=f"Invitation to join {safe_ws_subject} on AIDetector",
            template_name="notification.html",
            context={
                "heading": f"You are invited to {workspace_name}",
                "body": (
                    f"{inviter_name} invited you to join workspace {workspace_name} "
                    f"with the {role} role."
                ),
                "action_url": action_url,
                "action_label": "Accept invitation",
                "note": f"This single-use invitation link expires in {ttl_days} days.",
            },
            text_fallback=f"Join {safe_ws_subject} on AIDetector ({role}): {action_url}",
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject=f"Lời mời tham gia {safe_ws_subject} trên AIDetector",
        template_name="notification.html",
        context={
            "heading": f"Bạn được mời tham gia {workspace_name}",
            "body": (
                f"{inviter_name} đã mời bạn tham gia không gian làm việc "
                f"{workspace_name} với vai trò {role}."
            ),
            "action_url": action_url,
            "action_label": "Chấp nhận lời mời",
            "note": f"Liên kết mời chỉ sử dụng một lần và có hiệu lực trong {ttl_days} ngày.",
        },
        text_fallback=f"Tham gia {safe_ws_subject} trên AIDetector ({role}): {action_url}",
        locale="vi",
    )


def build_workspace_joined_email(
    *,
    to_email: str,
    workspace_name: str,
    workspace_id: str,
    role: str,
    public_origin: str,
    locale: str | None,
) -> OutgoingEmail:
    """Build confirmation email when user joins a workspace."""
    lang = normalize_locale(locale)
    action_url = f"{_origin_base(public_origin)}/workspaces/{quote(workspace_id, safe='')}"
    safe_ws_subject = _strip_crlf(workspace_name)[:80]
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject=f"Joined workspace: {safe_ws_subject}",
            template_name="notification.html",
            context={
                "heading": f"Welcome to {workspace_name}",
                "body": f"You joined {workspace_name} with the {role} role.",
                "action_url": action_url,
                "action_label": "Open workspace",
                "note": "Workspace permissions follow your assigned role.",
            },
            text_fallback=f"You joined {safe_ws_subject} ({role}): {action_url}",
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject=f"Đã tham gia không gian làm việc: {safe_ws_subject}",
        template_name="notification.html",
        context={
            "heading": f"Chào mừng tới {workspace_name}",
            "body": f"Bạn đã tham gia không gian làm việc {workspace_name} với vai trò {role}.",
            "action_url": action_url,
            "action_label": "Mở không gian làm việc",
            "note": "Quyền hạn trong không gian làm việc tuân theo vai trò được cấp.",
        },
        text_fallback=f"Bạn đã tham gia {safe_ws_subject} ({role}): {action_url}",
        locale="vi",
    )


def build_campaign_schedule_email(
    *,
    to_email: str,
    workspace_name: str,
    campaign_title: str,
    workspace_id: str,
    campaign_id: str,
    deadline_display: str,
    public_origin: str,
    locale: str | None,
) -> OutgoingEmail:
    """Build bilingual notification email when an open/closed campaign schedule changes."""
    lang = normalize_locale(locale)
    action_url = (
        f"{_origin_base(public_origin)}/workspaces/"
        f"{quote(workspace_id, safe='')}/campaigns/{quote(campaign_id, safe='')}"
    )
    safe_title = _strip_crlf(campaign_title)[:80]
    safe_ws = _strip_crlf(workspace_name)[:60]
    if lang == "en":
        return OutgoingEmail(
            to_email=to_email,
            subject=f"Campaign deadline updated: {safe_title}",
            template_name="notification.html",
            context={
                "heading": f"Schedule updated for {campaign_title}",
                "body": (
                    f"In workspace {safe_ws}, the submission deadline for "
                    f"{campaign_title} has been updated to {deadline_display}."
                ),
                "action_url": action_url,
                "action_label": "View campaign",
                "note": "Check the Calendar view for full submission window timing.",
            },
            text_fallback=(
                f"Campaign {safe_title} ({safe_ws}) deadline updated to "
                f"{deadline_display}: {action_url}"
            ),
            locale="en",
        )
    return OutgoingEmail(
        to_email=to_email,
        subject=f"Cập nhật hạn nộp đợt thu nhận: {safe_title}",
        template_name="notification.html",
        context={
            "heading": f"Lịch đợt thu nhận đã thay đổi: {campaign_title}",
            "body": (
                f"Trong không gian {safe_ws}, hạn nộp của đợt {campaign_title} "
                f"đã được cập nhật thành {deadline_display}."
            ),
            "action_url": action_url,
            "action_label": "Xem chi tiết đợt thu nhận",
            "note": "Vui lòng kiểm tra màn hình Lịch để nắm đầy đủ khung thời gian mở - đóng.",
        },
        text_fallback=(
            f"Đợt thu nhận {safe_title} ({safe_ws}) đổi hạn nộp thành "
            f"{deadline_display}: {action_url}"
        ),
        locale="vi",
    )
