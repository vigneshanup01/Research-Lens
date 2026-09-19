"""Object storage (MinIO locally, S3 anywhere else).

Only the key layout is app-visible; everything else goes through this module,
so the PDFs, page renders and figure crops can move to S3 unchanged.
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from researchlens_core.config import Settings, get_settings

# boto3 clients are dynamically generated; typed stubs (mypy-boto3-s3) can be
# added later without touching callers.
S3Client = Any


@lru_cache
def get_s3_client() -> S3Client:
    settings: Settings = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
    )


def document_key(document_id: uuid.UUID, filename: str) -> str:
    return f"documents/{document_id}/source/{filename}"


def page_image_key(document_id: uuid.UUID, page_number: int, *, thumb: bool = False) -> str:
    kind = "thumb" if thumb else "full"
    return f"documents/{document_id}/pages/{page_number:04d}.{kind}.png"


def figure_image_key(document_id: uuid.UUID, figure_id: uuid.UUID) -> str:
    return f"documents/{document_id}/figures/{figure_id}.png"


def table_image_key(document_id: uuid.UUID, table_id: uuid.UUID) -> str:
    return f"documents/{document_id}/tables/{table_id}.png"


def put_bytes(key: str, data: bytes, *, content_type: str = "application/octet-stream") -> str:
    settings = get_settings()
    get_s3_client().put_object(
        Bucket=settings.s3_bucket, Key=key, Body=data, ContentType=content_type
    )
    return key


def get_bytes(key: str) -> bytes:
    settings = get_settings()
    response = get_s3_client().get_object(Bucket=settings.s3_bucket, Key=key)
    body: bytes = response["Body"].read()
    return body


def presigned_url(key: str, *, expires_in: int = 3600) -> str:
    settings = get_settings()
    url: str = get_s3_client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.s3_bucket, "Key": key},
        ExpiresIn=expires_in,
    )
    return url


def ensure_bucket() -> None:
    """Create the bucket if it is missing (compose does this too; idempotent)."""
    settings = get_settings()
    client = get_s3_client()
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError:
        client.create_bucket(Bucket=settings.s3_bucket)


def ping_storage() -> bool:
    """Cheap liveness probe used by /health."""
    try:
        get_s3_client().head_bucket(Bucket=get_settings().s3_bucket)
        return True
    except (ClientError, BotoCoreError):
        return False
