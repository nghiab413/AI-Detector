"""One-shot RustFS initializer: creates private `uploads` bucket and least-privilege app key.

Runs ONLY with root credentials inside the `rustfs-init` container (never exposed to backend).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.exceptions import ClientError

ENDPOINT = os.getenv("RUSTFS_INTERNAL_ENDPOINT", "http://rustfs:9000").rstrip("/")
BUCKET = os.getenv("RUSTFS_BUCKET", "uploads")
REGION = os.getenv("RUSTFS_REGION", "us-east-1")
FILE_TTL_DAYS = int(os.getenv("FILE_TTL_DAYS", "30"))


def _read_secret(name: str) -> str:
    secret_path = Path("/run/secrets") / name
    if secret_path.is_file():
        return secret_path.read_text(encoding="utf-8").strip()
    env_val = os.getenv(name.upper(), "").strip()
    if not env_val:
        raise RuntimeError(f"Missing required secret: {name}")
    return env_val


def _make_s3_client(access_key: str, secret_key: str) -> object:
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=REGION,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _ensure_private_bucket(root_access: str, root_secret: str) -> None:
    s3 = _make_s3_client(root_access, root_secret)
    try:
        s3.head_bucket(Bucket=BUCKET)  # type: ignore[attr-defined]
        print(f"[rustfs-init] Bucket '{BUCKET}' already exists.")
    except ClientError:
        s3.create_bucket(Bucket=BUCKET)  # type: ignore[attr-defined]
        print(f"[rustfs-init] Created private bucket '{BUCKET}'.")

    # Guarantee no public-read bucket policy is attached.
    try:
        s3.delete_bucket_policy(Bucket=BUCKET)  # type: ignore[attr-defined]
    except ClientError:
        pass

    # Configure optional lifecycle expiration for users/ prefix (best effort).
    try:
        s3.put_bucket_lifecycle_configuration(  # type: ignore[attr-defined]
            Bucket=BUCKET,
            LifecycleConfiguration={
                "Rules": [
                    {
                        "ID": "expire-user-uploads",
                        "Status": "Enabled",
                        "Filter": {"Prefix": "users/"},
                        "Expiration": {"Days": FILE_TTL_DAYS},
                    }
                ]
            },
        )
        print(f"[rustfs-init] Configured lifecycle TTL={FILE_TTL_DAYS}d on '{BUCKET}/users/'.")
    except ClientError as exc:
        print(f"[rustfs-init] Lifecycle rule skipped ({exc.response.get('Error', {}).get('Code')}).")


def _app_credentials_work(app_access: str, app_secret: str) -> bool:
    s3 = _make_s3_client(app_access, app_secret)
    try:
        s3.list_objects_v2(Bucket=BUCKET, Prefix="users/", MaxKeys=1)  # type: ignore[attr-defined]
        s3.list_objects_v2(Bucket=BUCKET, Prefix="workspaces/", MaxKeys=1)  # type: ignore[attr-defined]
        probe_key = "workspaces/_healthcheck/probe"
        s3.put_object(Bucket=BUCKET, Key=probe_key, Body=b"ok")  # type: ignore[attr-defined]
        s3.delete_object(Bucket=BUCKET, Key=probe_key)  # type: ignore[attr-defined]
        return True
    except ClientError:
        return False


def _signed_admin_request(
    *,
    method: str,
    path: str,
    root_access: str,
    root_secret: str,
    body: bytes,
) -> httpx.Response:
    url = f"{ENDPOINT}{path}"
    headers = {
        "Content-Type": "application/json",
        "x-amz-content-sha256": hashlib.sha256(body).hexdigest(),
    }
    aws_req = AWSRequest(method=method, url=url, data=body, headers=headers)
    creds = Credentials(access_key=root_access, secret_key=root_secret)
    SigV4Auth(creds, "s3", REGION).add_auth(aws_req)
    prepared = aws_req.prepare()
    with httpx.Client(timeout=10.0) as client:
        return client.request(method, url, content=body, headers=dict(prepared.headers))


def _ensure_least_privilege_account(
    *,
    root_access: str,
    root_secret: str,
    app_access: str,
    app_secret: str,
) -> None:
    if _app_credentials_work(app_access, app_secret):
        print("[rustfs-init] Least-privilege app credentials already active.")
        return

    policy_doc = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "ListScopedPrefixesOnly",
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": [f"arn:aws:s3:::{BUCKET}"],
                "Condition": {"StringLike": {"s3:prefix": ["users/*", "workspaces/*"]}},
            },
            {
                "Sid": "ObjectRWUploadsScopedPrefixesOnly",
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
                "Resource": [
                    f"arn:aws:s3:::{BUCKET}/users/*",
                    f"arn:aws:s3:::{BUCKET}/workspaces/*",
                ],
            },
        ],
    }

    payload = json.dumps(
        {
            "targetUser": root_access,
            "accessKey": app_access,
            "secretKey": app_secret,
            "name": "aidetector-backend-app",
            "description": "Least-privilege uploads/users/* & workspaces/* service account",
            "policy": json.dumps(policy_doc),
        }
    ).encode("utf-8")

    update_payload = json.dumps(
        {
            "newSecretKey": app_secret,
            "newName": "aidetector-backend-app",
            "newDescription": "Least-privilege uploads/users/* & workspaces/* service account",
            "newPolicy": json.dumps(policy_doc),
        }
    ).encode("utf-8")

    succeeded = False
    for method, admin_path, req_body in (
        ("POST", f"/rustfs/admin/v3/update-service-account?accessKey={app_access}", update_payload),
        ("PUT", "/rustfs/admin/v3/add-service-account", payload),
        ("PUT", "/minio/admin/v3/add-service-account", payload),
    ):
        resp = _signed_admin_request(
            method=method,
            path=admin_path,
            root_access=root_access,
            root_secret=root_secret,
            body=req_body,
        )
        if resp.status_code in (200, 201, 204):
            print(f"[rustfs-init] Applied least-privilege service account via {method} {admin_path}.")
            succeeded = True
            break
        print(f"[rustfs-init] Attempt {admin_path} returned {resp.status_code}: {resp.text[:200]}")

    if not succeeded or not _app_credentials_work(app_access, app_secret):
        # Fallback: delete old service account & re-create cleanly with updated policy.
        for del_path in (
            f"/rustfs/admin/v3/delete-service-account?accessKey={app_access}",
            f"/minio/admin/v3/delete-service-account?accessKey={app_access}",
        ):
            _signed_admin_request(
                method="DELETE",
                path=del_path,
                root_access=root_access,
                root_secret=root_secret,
                body=b"",
            )
        for add_path in (
            "/rustfs/admin/v3/add-service-account",
            "/minio/admin/v3/add-service-account",
        ):
            r_add = _signed_admin_request(
                method="PUT",
                path=add_path,
                root_access=root_access,
                root_secret=root_secret,
                body=payload,
            )
            if r_add.status_code in (200, 201, 204):
                break

    if not _app_credentials_work(app_access, app_secret):
        raise RuntimeError(
            "Failed to provision or verify least-privilege RustFS app credentials."
        )
    print("[rustfs-init] Verified least-privilege app credentials on bucket 'uploads'.")


def main() -> int:
    root_access = _read_secret("rustfs_root_user")
    root_secret = _read_secret("rustfs_root_password")
    app_access = _read_secret("rustfs_app_access_key")
    app_secret = _read_secret("rustfs_app_secret_key")

    _ensure_private_bucket(root_access, root_secret)
    _ensure_least_privilege_account(
        root_access=root_access,
        root_secret=root_secret,
        app_access=app_access,
        app_secret=app_secret,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
