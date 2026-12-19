"""S3 client settings shared by the photo API and cleanup jobs."""

import os
from functools import lru_cache

import boto3
from botocore.config import Config


@lru_cache(maxsize=1)
def photo_s3_client():
    return boto3.client(
        "s3",
        region_name=os.environ.get("AWS_DEFAULT_REGION") or None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
            connect_timeout=3,
            read_timeout=15,
            retries={"mode": "standard", "total_max_attempts": 2},
        ),
    )


@lru_cache(maxsize=1)
def immediate_photo_s3_client():
    """Short limits for cleanup inside an API response; the timer retries what times out."""
    return boto3.client(
        "s3",
        region_name=os.environ.get("AWS_DEFAULT_REGION") or None,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
            connect_timeout=2,
            read_timeout=5,
            retries={"mode": "standard", "total_max_attempts": 1},
        ),
    )
