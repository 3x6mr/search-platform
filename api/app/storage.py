"""Object storage (Cloudflare R2 through its S3-compatible API).

The API never carries file bytes: the browser PUTs parts straight to R2 with
short-lived presigned URLs, and downloads use short-lived presigned GETs.
"""

from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Protocol

import boto3
from botocore.config import Config
from fastapi import Depends, HTTPException, status

from app.config import get_settings

PRESIGN_PUT_SECONDS = 15 * 60
PRESIGN_GET_SECONDS = 5 * 60


@dataclass(frozen=True)
class Part:
    number: int
    etag: str
    size: int


class Storage(Protocol):
    def create_multipart(self, key: str, content_type: str) -> str: ...
    def presign_part(self, key: str, upload_id: str, part_number: int) -> str: ...
    def list_parts(self, key: str, upload_id: str) -> list[Part]: ...
    def complete_multipart(self, key: str, upload_id: str, parts: list[Part]) -> None: ...
    def abort_multipart(self, key: str, upload_id: str) -> None: ...
    def object_size(self, key: str) -> int | None: ...
    def delete_object(self, key: str) -> None: ...
    def download(self, key: str, dest: str) -> None: ...
    def upload(self, key: str, src: str, content_type: str) -> None: ...
    def presign_get(self, key: str, filename: str) -> str: ...


class R2Storage:
    def __init__(self, account_id: str, access_key: str, secret_key: str, bucket: str) -> None:
        if not all([account_id, access_key, secret_key, bucket]):
            raise RuntimeError("R2 is not configured (R2_* environment variables)")
        self.bucket = bucket
        self.s3 = boto3.client(
            "s3",
            endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="auto",
            config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
        )

    def create_multipart(self, key: str, content_type: str) -> str:
        res = self.s3.create_multipart_upload(Bucket=self.bucket, Key=key, ContentType=content_type)
        return res["UploadId"]

    def presign_part(self, key: str, upload_id: str, part_number: int) -> str:
        return self.s3.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=PRESIGN_PUT_SECONDS,
        )

    def list_parts(self, key: str, upload_id: str) -> list[Part]:
        parts: list[Part] = []
        marker = 0
        while True:
            res = self.s3.list_parts(
                Bucket=self.bucket, Key=key, UploadId=upload_id, PartNumberMarker=marker
            )
            parts += [
                Part(number=p["PartNumber"], etag=p["ETag"], size=p["Size"])
                for p in res.get("Parts", [])
            ]
            if not res.get("IsTruncated"):
                return parts
            marker = res["NextPartNumberMarker"]

    def complete_multipart(self, key: str, upload_id: str, parts: list[Part]) -> None:
        self.s3.complete_multipart_upload(
            Bucket=self.bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={"Parts": [{"PartNumber": p.number, "ETag": p.etag} for p in parts]},
        )

    def abort_multipart(self, key: str, upload_id: str) -> None:
        self.s3.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=upload_id)

    def object_size(self, key: str) -> int | None:
        try:
            return self.s3.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except self.s3.exceptions.ClientError as exc:
            if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def delete_object(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)

    def download(self, key: str, dest: str) -> None:
        self.s3.download_file(self.bucket, key, dest)

    def upload(self, key: str, src: str, content_type: str) -> None:
        self.s3.upload_file(src, self.bucket, key, ExtraArgs={"ContentType": content_type})

    def presign_get(self, key: str, filename: str) -> str:
        safe = filename.replace('"', "")
        return self.s3.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ResponseContentDisposition": f'inline; filename="{safe}"',
            },
            ExpiresIn=PRESIGN_GET_SECONDS,
        )


@lru_cache
def _r2() -> R2Storage:
    s = get_settings()
    return R2Storage(s.r2_account_id, s.r2_access_key_id, s.r2_secret_access_key, s.r2_bucket)


def get_storage() -> Storage:
    try:
        return _r2()
    except RuntimeError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "File storage is not configured yet."
        ) from exc


StorageDep = Annotated[Storage, Depends(get_storage)]
