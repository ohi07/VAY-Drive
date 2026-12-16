"""Round-trip a new file against local Compose and remove only that test file."""

import json
import os
import secrets
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

base = "http://127.0.0.1:8080"
client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))


def request(method, path, data=None):
    headers = {"X-VAY-Drive": "1"}
    if isinstance(data, dict):
        data = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    elif data is not None:
        headers["Content-Type"] = "application/octet-stream"
    req = Request(base + path, data=data, headers=headers, method=method)
    with client.open(req, timeout=60) as response:
        return response.read()


def main():
    password = os.getenv("DRIVE_PASSWORD")
    if not password:
        lines = (Path(__file__).resolve().parents[1] / ".env").read_text().splitlines()
        password = next(
            line.split("=", 1)[1]
            for line in lines
            if line.startswith("DRIVE_PASSWORD=")
        )
    request("GET", "/health")
    request("POST", "/api/login", {"password": password})
    try:
        payload = secrets.token_bytes(6 * 1024**2)
        item = json.loads(request("PUT", "/api/files?name=vay-smoke.bin", payload))
        url = "/api/files/" + item["id"]
        try:
            if request("GET", url) != payload:
                raise RuntimeError("Downloaded bytes differ.")
            request("PATCH", url, {"trashed": True})
            try:
                request("GET", url)
            except HTTPError as exc:
                if exc.code != 404:
                    raise
            else:
                raise RuntimeError("Trashed download was allowed.")
            request("PATCH", url, {"trashed": False})
            if request("GET", url) != payload:
                raise RuntimeError("Restored bytes differ.")
        finally:
            current = json.loads(request("GET", "/api/drive"))["files"]
            if any(f["id"] == item["id"] and not f["trashed"] for f in current):
                request("PATCH", url, {"trashed": True})
            request("DELETE", url)
    finally:
        request("POST", "/api/logout")
    print("Passed: 6 MiB upload, download, trash, restore, purge and sign out.")


if __name__ == "__main__":
    main()
