"""Async S3/RustFS storage service with least-privilege credentials and public-host presigning.

Host/endpoint architecture (Nginx `/storage/` proxy):
- Internal S3 operations (`head_object`, `delete_object`, `get_object_stream`, `list_keys`)
  connect directly to `settings.rustfs_internal_endpoint` (`http://rustfs:9000`) on `internal`.
- Presigned URLs are signed with `endpoint_url = <public_scheme>://<public_netloc>` (e.g.,
  `https://localhost`) and path-style addressing so AWS SigV4 signs:
    * `Host: localhost` (preserved by Nginx `proxy_set_header Host $http_host;`)
    * Canonical URI: `/uploads/users/{uid}/{uuid4}` (exact path RustFS sees AFTER Nginx strips
      the `/storage` prefix via `rewrite ^/storage/(.*)$ /$1 break;`).
- The `/storage` path prefix is inserted into the returned public URL so browsers upload/download
  strictly through `https://localhost/storage/uploads/...` without ever exposing `rustfs:9000`.
"""

from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import aioboto3
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import Settings

_SAFE_KEY_PREFIX = "users/"
_SAFE_KEY_PREFIXES = ("users/", "workspaces/")


@dataclass(frozen=True, slots=True)
class PresignedUrl:
    """Generated presigned URL with its expiry timestamp and required signed headers."""

    url: str
    expires_at: datetime
    headers: dict[str, str]


@dataclass(frozen=True, slots=True)
class ObjectHead:
    """Metadata returned from S3 HEAD Object."""

    size: int
    etag: str | None
    content_type: str | None


def validate_object_key(object_key: str) -> str:
    """Reject traversal, absolute paths, null bytes, or keys outside `users/` or `workspaces/`."""
    if not object_key or "\x00" in object_key or "\\" in object_key:
        raise ValueError("Invalid object key")
    if not object_key.startswith(_SAFE_KEY_PREFIXES):
        raise ValueError("Object key must reside under users/ or workspaces/ prefix")
    parts = PurePosixPath(object_key).parts
    if any(part in ("..", ".", "/") for part in parts) or len(parts) < 3:
        raise ValueError("Object key contains unsafe path segment")
    return object_key


def _parse_public_endpoint(public_endpoint: str) -> tuple[str, str]:
    """Split `https://localhost/storage` into (`https://localhost`, `/storage`)."""
    parsed = urlsplit(public_endpoint.rstrip("/"))
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("rustfs_public_endpoint must be a valid HTTP(S) URL")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    prefix = parsed.path.rstrip("/")
    return origin, prefix


def _inject_proxy_prefix(signed_url: str, proxy_prefix: str) -> str:
    """Insert `/storage` prefix before `/<bucket>/<key>` without altering query signature."""
    if not proxy_prefix:
        return signed_url
    parsed = urlsplit(signed_url)
    new_path = f"{proxy_prefix}{parsed.path}"
    return urlunsplit((parsed.scheme, parsed.netloc, new_path, parsed.query, parsed.fragment))


def _safe_attachment_disposition(filename: str) -> str:
    """Build safe RFC 6266 Content-Disposition: attachment header."""
    ascii_fallback = (
        "".join(
            ch if (32 <= ord(ch) < 127 and ch not in '"\\;') else "_" for ch in filename
        ).strip()
        or "download"
    )
    utf8_encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"


class StorageService:
    """Least-privilege RustFS/S3 client for presigned URLs and internal object operations."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.rustfs_bucket
        self._region = settings.rustfs_region
        self._internal_endpoint = settings.rustfs_internal_endpoint.rstrip("/")
        self._public_origin, self._proxy_prefix = _parse_public_endpoint(
            settings.rustfs_public_endpoint
        )
        self._access_key = settings.rustfs_app_access_key.get_secret_value()
        self._secret_key = settings.rustfs_app_secret_key.get_secret_value()
        self._max_put_ttl = settings.presign_put_ttl_seconds
        self._max_get_ttl = settings.presign_get_ttl_seconds
        self._s3_config = Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=30,
        )
        self._session = aioboto3.Session(
            aws_access_key_id=self._access_key,
            aws_secret_access_key=self._secret_key,
            region_name=self._region,
        )
        # Sync botocore client used strictly for offline local SigV4 URL signing (no network I/O).
        self._signer = boto3.client(
            "s3",
            endpoint_url=self._public_origin,
            aws_access_key_id=self._access_key,
            aws_secret_access_key=self._secret_key,
            region_name=self._region,
            config=self._s3_config,
        )

    def _internal_client(self) -> Any:  # aioboto3 async context manager has no static stub type
        return self._session.client(
            "s3",
            endpoint_url=self._internal_endpoint,
            config=self._s3_config,
        )

    def create_presigned_put(
        self,
        *,
        object_key: str,
        content_type: str,
        content_length: int,
        expires_in: int | None = None,
    ) -> PresignedUrl:
        """Generate a short-lived presigned PUT bound to Content-Type and exact Content-Length."""
        safe_key = validate_object_key(object_key)
        ttl = min(expires_in or self._max_put_ttl, self._max_put_ttl)
        if ttl <= 0:
            raise ValueError("expires_in must be positive")

        signed = str(
            self._signer.generate_presigned_url(
                ClientMethod="put_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": safe_key,
                    "ContentType": content_type,
                    "ContentLength": content_length,
                },
                ExpiresIn=ttl,
                HttpMethod="PUT",
            )
        )
        public_url = _inject_proxy_prefix(signed, self._proxy_prefix)
        return PresignedUrl(
            url=public_url,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
            headers={"Content-Type": content_type, "Content-Length": str(content_length)},
        )

    def create_presigned_get(
        self,
        *,
        object_key: str,
        download_filename: str,
        content_type: str,
        expires_in: int | None = None,
    ) -> PresignedUrl:
        """Generate a short-lived presigned GET forcing attachment download and fixed MIME."""
        safe_key = validate_object_key(object_key)
        ttl = min(expires_in or self._max_get_ttl, self._max_get_ttl)
        if ttl <= 0:
            raise ValueError("expires_in must be positive")

        signed = str(
            self._signer.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": safe_key,
                    "ResponseContentDisposition": _safe_attachment_disposition(download_filename),
                    "ResponseContentType": content_type,
                },
                ExpiresIn=ttl,
                HttpMethod="GET",
            )
        )
        public_url = _inject_proxy_prefix(signed, self._proxy_prefix)
        return PresignedUrl(
            url=public_url,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
            headers={},
        )

    async def head_object(self, object_key: str) -> ObjectHead | None:
        """Fetch object metadata from RustFS, returning None if the object does not exist."""
        safe_key = validate_object_key(object_key)
        async with self._internal_client() as client:
            try:
                resp = await client.head_object(Bucket=self._bucket, Key=safe_key)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in ("404", "NoSuchKey", "NotFound"):
                    return None
                raise
        etag_raw = resp.get("ETag")
        etag = str(etag_raw).strip('"') if etag_raw is not None else None
        ctype = resp.get("ContentType")
        return ObjectHead(
            size=int(resp.get("ContentLength", 0)),
            etag=etag,
            content_type=str(ctype) if ctype is not None else None,
        )

    async def delete_object(self, object_key: str) -> None:
        """Delete a single object under users/ prefix (idempotent if already absent)."""
        safe_key = validate_object_key(object_key)
        async with self._internal_client() as client:
            try:
                await client.delete_object(Bucket=self._bucket, Key=safe_key)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code not in ("404", "NoSuchKey", "NotFound"):
                    raise

    async def delete_objects(self, keys: Iterable[str]) -> int:
        """Delete each valid non-empty object key idempotently under users/ or workspaces/."""
        removed = 0
        for raw_key in keys:
            if not raw_key:
                continue
            await self.delete_object(raw_key)
            removed += 1
        return removed

    async def copy_object(self, *, source_key: str, dest_key: str) -> None:
        """Copy an existing object server-side inside the private bucket without sharing keys."""
        safe_src = validate_object_key(source_key)
        safe_dst = validate_object_key(dest_key)
        async with self._internal_client() as client:
            await client.copy_object(
                Bucket=self._bucket,
                CopySource={"Bucket": self._bucket, "Key": safe_src},
                Key=safe_dst,
            )

    async def list_keys(self, prefix: str = _SAFE_KEY_PREFIX) -> list[str]:
        """List all object keys under a prefix within `users/` or `workspaces/`."""
        if not prefix.startswith(_SAFE_KEY_PREFIXES) or ".." in prefix:
            raise ValueError("Prefix must reside under users/ or workspaces/")
        keys: list[str] = []
        continuation: str | None = None
        async with self._internal_client() as client:
            while True:
                kwargs: dict[str, object] = {"Bucket": self._bucket, "Prefix": prefix}
                if continuation:
                    kwargs["ContinuationToken"] = continuation
                resp = await client.list_objects_v2(**kwargs)
                for item in resp.get("Contents", []):
                    key = str(item["Key"])
                    if key.startswith(_SAFE_KEY_PREFIXES):
                        keys.append(key)
                if not resp.get("IsTruncated"):
                    break
                continuation = str(resp["NextContinuationToken"])
        return keys

    async def delete_prefix(self, prefix: str) -> int:
        """Delete every object under a user-scoped prefix (e.g., `users/{user_id}/`)."""
        keys = await self.list_keys(prefix)
        for key in keys:
            await self.delete_object(key)
        return len(keys)

    async def get_object_stream(
        self, object_key: str, *, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        """Stream an object's bytes asynchronously in bounded chunks."""
        safe_key = validate_object_key(object_key)
        async with self._internal_client() as client:
            resp = await client.get_object(Bucket=self._bucket, Key=safe_key)
            body = resp["Body"]
            while True:
                chunk = await body.read(chunk_size)
                if not chunk:
                    break
                yield bytes(chunk)

    async def get_bytes(self, object_key: str, *, max_bytes: int = 20_000_000) -> bytes:
        """Read an internal bucket object cleanly up to `max_bytes`."""
        buf = bytearray()
        async for chunk in self.get_object_stream(object_key):
            if len(buf) + len(chunk) > max_bytes:
                raise ValueError("Object exceeds configured in-memory read limit.")
            buf.extend(chunk)
        return bytes(buf)

    async def put_bytes(
        self,
        *,
        object_key: str,
        data: bytes,
        content_type: str,
    ) -> None:
        """Upload internal derived bytes (e.g., forensics heatmap) under `users/`."""
        safe_key = validate_object_key(object_key)
        async with self._internal_client() as client:
            await client.put_object(
                Bucket=self._bucket,
                Key=safe_key,
                Body=data,
                ContentType=content_type,
            )
