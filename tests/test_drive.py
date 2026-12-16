import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

import fakeredis
from fastapi.testclient import TestClient
from urllib3.exceptions import HTTPError

from drive.backend import Settings
from drive.main import COOKIE, create_app, session_key


class Body(io.BytesIO):
    def release_conn(self):
        pass


class Store:
    def __init__(self):
        self.data = {}

    def put_object(self, bucket, key, source, length, **kwargs):
        self.data[key] = source.read(length)

    def get_object(self, bucket, key):
        return Body(self.data[key])

    def remove_object(self, bucket, key):
        self.data.pop(key, None)

    def bucket_exists(self, bucket):
        return True


class DriveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Settings(
            "long-test-password", Path(tmp.name) / "test.db", capacity=10, max_file=8
        )
        self.cache = fakeredis.FakeRedis()
        self.store = Store()
        self.services = (self.cache, self.store, "test")
        self.app = create_app(self.config, self.services)
        self.client = self.enterContext(
            TestClient(self.app, headers={"X-VAY-Drive": "1"})
        )
        self.login()

    def login(self):
        response = self.client.post(
            "/api/login", json={"password": self.config.password}
        )
        self.assertEqual(response.status_code, 204)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("samesite=strict", response.headers["set-cookie"].lower())

    def put(self, name="a.txt", data=b"hello", **params):
        return self.client.put(
            "/api/files", params={"name": name, **params}, content=data
        )

    def snapshot(self):
        return self.client.get("/api/drive").json()

    def test_logout_revokes_cookie(self):
        token = self.client.cookies[COOKIE]
        self.assertGreater(self.cache.ttl(session_key(token)), 0)
        self.assertEqual(self.client.post("/api/logout").status_code, 204)
        self.client.cookies.set(COOKIE, token)
        self.assertEqual(self.client.get("/api/drive").status_code, 401)
        self.assertEqual(self.put().status_code, 401)
        self.assertFalse(self.store.data)

    def test_expired_session(self):
        self.cache.flushall()
        self.assertEqual(self.client.get("/api/drive").status_code, 401)

    def test_login_throttle(self):
        for _ in range(8):
            self.assertEqual(
                self.client.post("/api/login", json={"password": "bad"}).status_code,
                401,
            )
        self.assertEqual(
            self.client.post("/api/login", json={"password": "bad"}).status_code, 429
        )

    def test_cross_origin_form_blocked(self):
        self.client.headers.pop("X-VAY-Drive")
        self.assertEqual(self.client.post("/api/logout").status_code, 403)
        self.assertEqual(self.put().status_code, 403)

    def test_roundtrip_and_duplicate_names(self):
        item = self.put("ছবি +.txt").json()
        other = self.put("ছবি +.txt", b"").json()
        self.assertNotEqual(item["id"], other["id"])
        response = self.client.get("/api/files/" + item["id"])
        self.assertEqual(response.content, b"hello")
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get("/api/files/" + other["id"]).content, b"")
        self.assertEqual(self.snapshot()["used"], 5)

    def test_trash_restore_and_purge(self):
        url = "/api/files/" + self.put().json()["id"]
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.client.patch(url, json={"trashed": True})
        self.assertEqual(self.snapshot()["used"], 5)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.patch(url, json={"name": "new"}).status_code, 409)
        self.client.patch(url, json={"trashed": False})
        self.assertEqual(self.client.get(url).content, b"hello")
        self.client.patch(url, json={"trashed": True})
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(self.store.data)
        self.assertEqual(self.snapshot()["used"], 0)

    def test_folders_and_moving(self):
        folder = self.client.post("/api/folders", json={"name": "Work"}).json()["id"]
        self.assertEqual(
            self.client.post("/api/folders", json={"name": "work"}).status_code, 409
        )
        url = "/api/files/" + self.put(folder=folder).json()["id"]
        self.assertEqual(self.client.delete("/api/folders/" + folder).status_code, 409)
        updated = self.client.patch(
            url, json={"name": "result", "starred": True, "folder": None}
        ).json()
        self.assertEqual(updated["name"], "result")
        self.assertTrue(updated["starred"])
        self.assertIsNone(updated["folder"])
        self.assertEqual(self.client.delete("/api/folders/" + folder).status_code, 204)
        self.assertEqual(self.put(folder=folder).status_code, 404)

    def test_invalid_names_and_changes(self):
        for name in ("..", "../secret", "a\\b", "a\nb", "  ", "x" * 241):
            self.assertEqual(self.put(name).status_code, 422)
        url = "/api/files/" + self.put().json()["id"]
        for value in (
            {"size": 0},
            {"name": None},
            {"starred": "no"},
            {"name": "../file"},
            {},
        ):
            self.assertEqual(self.client.patch(url, json=value).status_code, 422)

    def test_limits(self):
        self.assertEqual(self.put(data=b"x" * 9).status_code, 413)
        self.assertEqual(self.put(data=b"x" * 8).status_code, 201)
        self.assertEqual(self.put().status_code, 413)
        self.assertEqual(len(self.store.data), 1)

    def test_concurrent_uploads(self):
        entered = Barrier(2, timeout=5)
        put = self.store.put_object

        def synchronized_put(*args, **kwargs):
            put(*args, **kwargs)
            entered.wait()

        self.store.put_object = synchronized_put
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(lambda _: self.put(data=b"123456").status_code, range(2))
            )
        self.assertEqual(sorted(results), [201, 413])
        self.assertEqual(len(self.store.data), 1)
        self.assertEqual(self.snapshot()["used"], 6)

    def test_failed_object_write(self):
        self.store.put_object = Mock(side_effect=HTTPError())
        self.assertEqual(self.put().status_code, 503)
        self.assertFalse(self.snapshot()["files"])

    def test_failed_purge_retains_metadata(self):
        url = "/api/files/" + self.put().json()["id"]
        self.client.patch(url, json={"trashed": True})
        self.store.remove_object = Mock(side_effect=HTTPError())
        self.assertEqual(self.client.delete(url).status_code, 503)
        self.assertEqual(self.snapshot()["used"], 5)

    def test_restart(self):
        self.put()
        with TestClient(
            create_app(self.config, self.services), cookies=self.client.cookies
        ) as other:
            self.assertEqual(other.get("/api/drive").json(), self.snapshot())
