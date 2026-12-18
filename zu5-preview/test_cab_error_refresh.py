"""POST /api/cab-error/refresh — re-query get_version into cab error snapshot."""
from __future__ import annotations

import io
import unittest
from unittest import mock

import json

import device_bridge as db


class _VersionSocket:
    def __init__(self, info):
        reply = {
            "cmdName": "get_version",
            "errorCode": info.get("errorCode"),
            "errorMsg": info.get("errorMsg"),
        }
        self.replies = [json.dumps(reply).encode("utf-8")]
        self.sent = []
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        if not self.replies:
            return b""
        return self.replies.pop(0)

    def close(self):
        return


class FakeHandler(db.Handler):
    def __init__(self, path, body=b"{}"):
        self.path = path
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self._code = None
        self._payload = None

    def send_response(self, code, message=None):
        self._code = code

    def send_header(self, keyword, value):
        return

    def end_headers(self):
        return

    def end_json(self, payload, code=200):
        self._code = code
        self._payload = payload


class CabErrorRefreshTests(unittest.TestCase):
    def setUp(self):
        self.robot = db.RobotLink()
        self._prev = db.ROBOT
        db.ROBOT = self.robot

    def tearDown(self):
        db.ROBOT = self._prev

    def _post(self):
        handler = FakeHandler("/api/cab-error/refresh", b"{}")
        handler.do_POST()
        return handler

    def test_not_linked_returns_400(self):
        self.robot.ip = ""
        self.robot.command = None
        handler = self._post()
        self.assertEqual(handler._code, 400)
        self.assertFalse(handler._payload.get("ok"))
        self.assertIn("未連接", handler._payload.get("message", ""))

    def test_refresh_applies_and_returns_fields_no_error(self):
        self.robot.ip = "10.5.5.100"
        self.robot.command = object()
        info = {
            "ip": "10.5.5.100",
            "errorSource": "command",
            "errorCode": "0",
            "errorMsg": "",
            "selectable": True,
        }
        command = _VersionSocket(info)
        self.robot.command = command
        handler = self._post()
        self.assertEqual(handler._code, 200)
        self.assertTrue(handler._payload.get("ok"))
        self.assertFalse(handler._payload.get("hasCabError"))
        self.assertEqual(handler._payload.get("cabErrorSource"), "command")
        self.assertEqual(handler._payload.get("cabErrorCode"), "0")
        self.assertEqual(handler._payload.get("cabErrorMsg"), "")
        self.assertEqual(self.robot.cab_error_code, "0")

    def test_refresh_has_error_array_msg(self):
        self.robot.ip = "10.5.5.100"
        self.robot.command = object()
        info = {
            "ip": "10.5.5.100",
            "errorSource": "command",
            "errorCode": "2",
            "errorMsg": ["急停", "保護停"],
            "selectable": True,
        }
        command = _VersionSocket(info)
        self.robot.command = command
        handler = self._post()
        self.assertEqual(handler._code, 200)
        self.assertTrue(handler._payload.get("hasCabError"))
        self.assertEqual(handler._payload.get("cabErrorCode"), "2")
        self.assertEqual(handler._payload.get("cabErrorMsg"), ["急停", "保護停"])


if __name__ == "__main__":
    unittest.main()
