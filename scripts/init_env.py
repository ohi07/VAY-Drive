"""Generate independent credentials once. No existing configuration is replaced."""

import argparse
import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".env"
parser = argparse.ArgumentParser()
parser.add_argument(
    "--upgrade", action="store_true", help="Add a PostgreSQL password to a v0.1 .env"
)
if parser.parse_args().upgrade:
    if not path.is_file():
        raise SystemExit("An upgrade requires your existing .env file.")
    keys = {
        line.partition("=")[0].strip()
        for line in path.read_text(encoding="utf-8-sig").splitlines()
    }
    if not {"DRIVE_PASSWORD", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY"} <= keys:
        raise SystemExit(
            "Missing original drive or storage credentials. Restore the v0.1 .env first."
        )
    if "POSTGRES_PASSWORD" not in keys:
        with path.open("a", encoding="utf-8") as output:
            output.write(f"\nPOSTGRES_PASSWORD={secrets.token_hex(24)}\n")
    print("PostgreSQL is configured. Existing credentials were preserved.")
    raise SystemExit(0)

try:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    raise SystemExit(".env already exists. Your credentials are unchanged.")

with os.fdopen(fd, "w", encoding="utf-8") as output:
    output.write(
        f"POSTGRES_PASSWORD={secrets.token_hex(24)}\n"
        f"DRIVE_PASSWORD={secrets.token_urlsafe(24)}\n"
        f"MINIO_ACCESS_KEY={secrets.token_hex(10)}\n"
        f"MINIO_SECRET_KEY={secrets.token_hex(24)}\n"
        "MAX_FILE_MIB=256\nCAPACITY_MIB=5120\nSECURE_COOKIE=0\n"
    )
print("Created .env. Use its DRIVE_PASSWORD value to sign in. Keep this file private.")
