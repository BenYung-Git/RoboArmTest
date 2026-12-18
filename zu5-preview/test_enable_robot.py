"""Fake-socket unit tests for enable_robot guards. No real network / robot."""
from __future__ import annotations

import io
import json
import os
import unittest
from unittest import mock

import device_bridge as db

FORBIDDEN_ON_ENABLE = (
    "disable",
    "jog",
    "get_robot_state",
    "get_robot_state_with_write_back",
    "power_on",
    "power_off",
)


class ScriptedSocket:
    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.sent = []
        self.closed = False
        self.timeout = None
        self.timeouts = []
        self.address = None

    def settimeout(self, value):
        self.timeout = value
        self.timeouts.append(value)

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        if not self.replies:
            return b""
        return self.replies.pop(0)

    def close(self):
        self.closed = True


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


def _cmds(sent):
    names = []
    for raw in sent:
        try:
            names.append(str(json.loads(raw.decode("utf-8")).get("cmdName", "")))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    return names


def _assert_no_forbidden(sent, forbidden):
    for name in _cmds(sent):
        for token in forbidden:
            if token in name:
                raise AssertionError("forbidden command sent: %s" % name)


class EnableRobotGuardTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("BRIDGE_ALLOW_POWER", None)
        self.robot = db.RobotLink()
        self.main = ScriptedSocket()
        self.ephemeral = ScriptedSocket()
        self.robot.command = self.main
        self.robot.ip = "10.5.5.100"
        self.robot.powered = 1
        self.robot.enabled = 0
        self.robot.estop = 0
        self.robot.cab_error_acknowledged = True
        self.robot.apply_cab_error_item({
            "errorSource": "command",
            "errorCode": "0",
            "errorMsg": "",
        })
        self.old = db.ROBOT
        db.ROBOT = self.robot

    def tearDown(self):
        db.ROBOT = self.old

    def _enable(self, action="on"):
        body = json.dumps({"action": action}).encode("utf-8")
        handler = FakeHandler("/api/enable", body)
        handler.do_POST()
        return handler

    def _version_ok(self):
        return json.dumps(
            {"cmdName": "get_version", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")

    def test_enable_success(self):
        reply = json.dumps(
            {"cmdName": "enable_robot", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.main.replies = [self._version_ok(), reply]
        handler = self._enable("on")
        self.assertEqual(handler._code, 200)
        self.assertEqual(handler._payload.get("errorCode"), "0")
        self.assertTrue(handler._payload.get("enabled") in (1, True, "1"))
        self.assertEqual(_cmds(self.main.sent), ["get_version", "enable_robot"])
        _assert_no_forbidden(self.main.sent, FORBIDDEN_ON_ENABLE)
        self.assertFalse(self.main.closed)

    def test_not_powered_no_send(self):
        self.robot.powered = 0
        self.main.replies = [self._version_ok()]
        handler = self._enable("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(_cmds(self.main.sent), ["get_version"])
        self.assertIn("上電", handler._payload.get("message", ""))

    def test_already_enabled_no_send(self):
        self.robot.enabled = 1
        self.main.replies = [self._version_ok()]
        handler = self._enable("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(_cmds(self.main.sent), ["get_version"])
        self.assertIn("已使能", handler._payload.get("message", ""))

    def test_estop_no_send(self):
        self.robot.estop = 1
        self.main.replies = [self._version_ok()]
        handler = self._enable("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(_cmds(self.main.sent), ["get_version"])

    def test_enable_off_rejected_use_disable_api(self):
        self.robot.enabled = 1
        handler = self._enable("off")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.main.sent, [])
        self.assertIn("/api/disable", handler._payload.get("message", ""))

    def test_enable_oserror_retries_then_disconnects(self):
        self.main.replies = [self._version_ok()]

        def recv_then_reset(size):
            if self.main.replies:
                return self.main.replies.pop(0)
            raise OSError("reset")

        self.main.recv = recv_then_reset  # type: ignore[method-assign]
        retry = ScriptedSocket()
        retry.recv = lambda size: (_ for _ in ()).throw(OSError("reset"))  # type: ignore[method-assign]
        with mock.patch.object(db.socket, "socket", return_value=retry):
            handler = self._enable("on")
        self.assertEqual(handler._code, 400)
        self.assertTrue(handler._payload.get("fault"))
        self.assertIn("連線已中斷", handler._payload.get("message", ""))
        self.assertIsNone(self.robot.command)


if __name__ == "__main__":
    unittest.main()
