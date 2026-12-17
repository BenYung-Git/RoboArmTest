"""Fake-socket unit tests for disable_robot (下使能). No real network / robot."""
from __future__ import annotations

import io
import json
import os
import socket
import time
import unittest
from unittest import mock

import device_bridge as db

FORBIDDEN_ON_DISABLE = (
    "enable_robot",
    "jog",
    "get_robot_state",
    "get_robot_state_with_write_back",
    "power_on",
    "power_off",
)


class ScriptedSocket:
    def __init__(self, replies=None, recv_delay=0.0, recv_error=None):
        self.replies = list(replies or [])
        self.sent = []
        self.closed = False
        self.timeout = None
        self.timeouts = []
        self.address = None
        self.recv_delay = float(recv_delay)
        self.recv_error = recv_error

    def settimeout(self, value):
        self.timeout = value
        self.timeouts.append(value)

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        if self.recv_error is not None:
            raise self.recv_error
        if self.recv_delay > 0:
            time.sleep(self.recv_delay)
            self.recv_delay = 0.0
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


class DisableRobotGuardTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("BRIDGE_ALLOW_POWER", None)
        self.robot = db.RobotLink()
        self.main = ScriptedSocket()
        self.ephemeral = ScriptedSocket()
        self.robot.command = self.main
        self.robot.ip = "10.5.5.100"
        self.robot.powered = 1
        self.robot.enabled = 1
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

    def _disable(self):
        handler = FakeHandler("/api/disable", b"{}")
        handler.do_POST()
        return handler

    def _patch_ephemeral_socket(self):
        return mock.patch.object(db.socket, "socket", return_value=self.ephemeral)

    def test_disable_success(self):
        reply = json.dumps(
            {
                "cmdName": "disable_robot",
                "errorCode": "0",
                "errorMsg": "",
                "enabled status": "False",
            }
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with self._patch_ephemeral_socket():
            handler = self._disable()
        self.assertEqual(handler._code, 200)
        self.assertEqual(handler._payload.get("errorCode"), "0")
        self.assertTrue(handler._payload.get("enabled") in (0, False, "0"))
        # 斷能不得一併退回上電。
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertEqual(_cmds(self.ephemeral.sent), ["disable_robot"])
        _assert_no_forbidden(self.ephemeral.sent, FORBIDDEN_ON_DISABLE)
        self.assertIn("enabled status=", handler._payload.get("message", ""))
        self.assertFalse(self.main.closed)
        self.assertIs(self.robot.command, self.main)

    def test_disable_slow_reply_success(self):
        reply = json.dumps(
            {"cmdName": "disable_robot", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.ephemeral = ScriptedSocket(replies=[reply], recv_delay=0.05)
        with self._patch_ephemeral_socket():
            handler = self._disable()
        self.assertEqual(handler._code, 200)
        self.assertEqual(handler._payload.get("errorCode"), "0")
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertTrue(handler._payload.get("enabled") in (0, False, "0"))
        self.assertIn(db.DISABLE_ROBOT_RECV_TIMEOUT_SEC, self.ephemeral.timeouts)
        self.assertFalse(self.main.closed)

    def test_disable_timeout_keeps_main_link(self):
        self.ephemeral = ScriptedSocket(recv_error=socket.timeout("timed out"))
        with self._patch_ephemeral_socket():
            handler = self._disable()
        self.assertEqual(handler._code, 400)
        self.assertIn("下使能逾時，未收到控制器回覆", handler._payload.get("message", ""))
        self.assertTrue(handler._payload.get("connected"))
        self.assertTrue(handler._payload.get("enabled") in (1, True, "1"))
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertIs(self.robot.command, self.main)
        self.assertFalse(self.main.closed)

    def test_disable_oserror_keeps_main_link(self):
        self.ephemeral = ScriptedSocket(recv_error=OSError("reset"))
        with self._patch_ephemeral_socket():
            handler = self._disable()
        self.assertEqual(handler._code, 500)
        self.assertIn("下使能通訊失敗（主連線仍保留）", handler._payload.get("message", ""))
        self.assertTrue(handler._payload.get("connected"))
        self.assertIs(self.robot.command, self.main)
        self.assertFalse(self.main.closed)

    def test_disable_error_code_nonzero(self):
        reply = json.dumps(
            {"cmdName": "disable_robot", "errorCode": "5", "errorMsg": "busy"}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with self._patch_ephemeral_socket():
            handler = self._disable()
        self.assertEqual(handler._code, 400)
        self.assertEqual(handler._payload.get("errorCode"), "5")
        self.assertTrue(handler._payload.get("fault"))
        self.assertTrue(handler._payload.get("enabled") in (1, True, "1"))
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertFalse(self.main.closed)

    def test_disable_json_decode_error_keeps_main_link(self):
        # Balanced braces so take_json extracts a frame; json.loads then fails.
        self.ephemeral.replies = [b"{@@@}"]
        with self._patch_ephemeral_socket():
            handler = self._disable()
        self.assertEqual(handler._code, 400)
        self.assertIn("回覆解析失敗", handler._payload.get("message", ""))
        self.assertTrue(handler._payload.get("connected"))
        self.assertTrue(handler._payload.get("enabled") in (1, True, "1"))
        self.assertIs(self.robot.command, self.main)
        self.assertFalse(self.main.closed)

    def test_not_enabled_no_send(self):
        self.robot.enabled = 0
        handler = self._disable()
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("未使能", handler._payload.get("message", ""))

    def test_disable_skips_cab_error_and_estop_gate(self):
        """下使能不再查柜錯／急停閘門；有主連線且已使能即送指令。"""
        self.robot.estop = 1
        self.robot.apply_cab_error_item({
            "errorSource": "command",
            "errorCode": "3",
            "errorMsg": "fault",
        })
        reply = json.dumps(
            {"cmdName": "disable_robot", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info") as query_cab:
            with self._patch_ephemeral_socket():
                handler = self._disable()
        query_cab.assert_not_called()
        self.assertEqual(handler._code, 200)
        self.assertTrue(handler._payload.get("enabled") in (0, False, "0"))
        self.assertEqual(_cmds(self.ephemeral.sent), ["disable_robot"])

    def test_not_connected_no_send(self):
        self.robot.command = None
        self.robot.ip = ""
        handler = self._disable()
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("未連接", handler._payload.get("message", ""))
        self.assertTrue(handler._payload.get("fault"))


if __name__ == "__main__":
    unittest.main()
