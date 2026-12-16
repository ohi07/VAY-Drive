"""Generate independent credentials once. No existing configuration is replaced."""

import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
try:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    raise SystemExit(".env already exists. Your credentials are unchanged.")

with os.fdopen(fd, "w", encoding="utf-8") as output:
    output.write(
        f"DRIVE_PASSWORD={secrets.token_urlsafe(24)}\n"
        f"MINIO_ACCESS_KEY={secrets.token_hex(10)}\n"
        f"MINIO_SECRET_KEY={secrets.token_hex(24)}\n"
        "MAX_FILE_MIB=256\nCAPACITY_MIB=5120\nSECURE_COOKIE=0\n"
    )
print("Created .env. Use its DRIVE_PASSWORD value to sign in. Keep this file private.")
