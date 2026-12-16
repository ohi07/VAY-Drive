import os
from dataclasses import dataclass
from pathlib import Path

import redis
from minio import Minio
from urllib3 import PoolManager, Timeout


@dataclass(frozen=True)
class Settings:
    password: str
    database_url: str
    capacity: int = 5 * 1024**3
    max_file: int = 256 * 1024**2
    secure_cookie: bool = False
    legacy_path: Path | None = None

    def __post_init__(self):
        if len(self.password) < 16 or min(self.capacity, self.max_file) < 1:
            raise ValueError(
                "Set a 16+ character drive password and positive storage limits."
            )

    @classmethod
    def load(cls):
        return cls(
            os.environ["DRIVE_PASSWORD"],
            os.environ["DATABASE_URL"],
            int(os.getenv("CAPACITY_MIB", "5120")) * 1024**2,
            int(os.getenv("MAX_FILE_MIB", "256")) * 1024**2,
            os.getenv("SECURE_COOKIE", "0") == "1",
            Path(os.getenv("DRIVE_DB", "/data/drive.sqlite3")),
        )


def connect():
    cache = redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://redis:6379/0"),
        socket_timeout=3,
        socket_connect_timeout=3,
    )
    cache.ping()
    store = Minio(
        endpoint=os.getenv("MINIO_ENDPOINT", "minio:9000"),
        access_key=os.environ["MINIO_ACCESS_KEY"],
        secret_key=os.environ["MINIO_SECRET_KEY"],
        secure=os.getenv("MINIO_TLS", "0") == "1",
        http_client=PoolManager(timeout=Timeout(connect=4, read=60), retries=False),
    )
    bucket = os.getenv("MINIO_BUCKET", "vay-drive")
    if not store.bucket_exists(bucket):
        store.make_bucket(bucket)
    return cache, store, bucket
