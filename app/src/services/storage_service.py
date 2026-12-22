import asyncio
import logging
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path
from threading import Lock

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from config import settings


class StorageBackend(ABC):
    @abstractmethod
    async def put(self, key: str, data: bytes, mime: str) -> None: ...
    @abstractmethod
    async def get(self, key: str) -> bytes: ...
    @abstractmethod
    async def delete(self, key: str) -> None: ...


def check_key(key):
    if ":" in key or "\\" in key or any(s in ("", ".", "..") for s in key.split("/")):
        raise ValueError("Invalid object key")
    return key


class LocalStorage(StorageBackend):
    def __init__(self, root):
        self.root = Path(root).resolve()

    def target(self, key):
        path = (self.root / check_key(key)).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Object outside storage root")
        return path

    async def put(self, key, data, mime):
        def write():
            path = self.target(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as photo:
                try:
                    photo.write(data)
                    photo.flush()
                except OSError:
                    try:
                        photo.close()
                        path.unlink(missing_ok=True)
                    except OSError:
                        logging.getLogger(__name__).warning("Failed to clean up a partial selfie")
                    raise

        await asyncio.to_thread(write)

    async def get(self, key):
        return await asyncio.to_thread(lambda: self.target(key).read_bytes())

    async def delete(self, key):
        await asyncio.to_thread(lambda: self.target(key).unlink(missing_ok=True))


class S3Storage(StorageBackend):
    def __init__(self, cfg):
        self.bucket = cfg.s3_bucket
        self.prefix = cfg.s3_key_prefix.strip("/")
        self.ttl = cfg.s3_presigned_expires_sec
        self.client = boto3.client(
            "s3",
            endpoint_url=cfg.s3_endpoint_url or None,
            region_name=cfg.s3_region,
            aws_access_key_id=cfg.s3_access_key_id or None,
            aws_secret_access_key=cfg.s3_secret_access_key or None,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": cfg.s3_addressing_style},
                connect_timeout=4,
                read_timeout=10,
                retries={"max_attempts": 2},
            ),
        )

    def params(self, key):
        return {"Bucket": self.bucket, "Key": "/".join(filter(None, [self.prefix, check_key(key)]))}

    async def put(self, key, data, mime):
        await asyncio.to_thread(
            self.client.put_object, **self.params(key), Body=data, ContentType=mime
        )

    async def get(self, key):
        def read():
            try:
                stream = self.client.get_object(**self.params(key))["Body"]
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                if code in ("NoSuchKey", "404", "NotFound") or status == 404:
                    raise FileNotFoundError(key) from exc
                raise
            try:
                return stream.read()
            finally:
                stream.close()

        return await asyncio.to_thread(read)

    async def delete(self, key):
        await asyncio.to_thread(self.client.delete_object, **self.params(key))

    async def presign(self, key):
        return await asyncio.to_thread(
            self.client.generate_presigned_url,
            "get_object",
            Params=self.params(key),
            ExpiresIn=self.ttl,
        )


_init_lock = Lock()


def backend(driver):
    with _init_lock:
        return _backend(driver)


@lru_cache
def _backend(driver):
    if driver == "local":
        return LocalStorage(settings().local_storage_dir)
    if driver == "s3":
        return S3Storage(settings())
    raise ValueError("Unknown storage driver")


backend.cache_clear = _backend.cache_clear
