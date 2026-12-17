"""POST /api/cab-error/refresh — re-query get_version into cab error snapshot."""
from __future__ import annotations

import io
import unittest
from unittest import mock

import device_bridge as db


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
        with mock.patch.object(db, "_query_cabinet_info", return_value=info) as q:
            handler = self._post()
        q.assert_called_once_with("10.5.5.100")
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
        with mock.patch.object(db, "_query_cabinet_info", return_value=info):
            handler = self._post()
        self.assertEqual(handler._code, 200)
        self.assertTrue(handler._payload.get("hasCabError"))
        self.assertEqual(handler._payload.get("cabErrorCode"), "2")
        self.assertEqual(handler._payload.get("cabErrorMsg"), ["急停", "保護停"])


if __name__ == "__main__":
    unittest.main()
