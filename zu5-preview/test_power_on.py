"""Fake-socket unit tests for power_on / power_off guards. No real network / robot."""
from __future__ import annotations

import io
import json
import os
import socket
import time
import unittest
from unittest import mock

import device_bridge as db

FORBIDDEN_ON_POWER_ON = (
    "enable",
    "disable",
    "jog",
    "get_robot_state",
    "get_robot_state_with_write_back",
    "power_off",
)

FORBIDDEN_ON_POWER_OFF = (
    "enable",
    "disable",
    "jog",
    "get_robot_state",
    "get_robot_state_with_write_back",
    "power_on",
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
        self.drain_reads = 0

    def settimeout(self, value):
        self.timeout = value
        self.timeouts.append(value)

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        if self.timeout == 0:
            # Non-blocking drain path.
            self.drain_reads += 1
            if self.replies:
                return self.replies.pop(0)
            raise BlockingIOError("no data")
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


class PowerOnGuardTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("BRIDGE_ALLOW_POWER", None)
        self.robot = db.RobotLink()
        self.main = ScriptedSocket()
        self.ephemeral = ScriptedSocket()
        self.command = self.ephemeral  # tests that inspect .sent look at power socket
        self.robot.command = self.main
        self.robot.ip = "10.5.5.100"
        self.robot.powered = 0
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
        os.environ.pop("BRIDGE_ALLOW_POWER", None)

    def _power(self, action="on"):
        body = json.dumps({"action": action}).encode("utf-8")
        handler = FakeHandler("/api/power", body)
        handler.do_POST()
        return handler

    def _good_cab(self):
        return {
            "errorSource": "command",
            "errorCode": "0",
            "errorMsg": "",
            "ip": "10.5.5.100",
            "selectable": True,
        }

    def _patch_ephemeral_socket(self):
        """Power cmds open a fresh socket; point it at the scripted ephemeral fake."""
        return mock.patch.object(db.socket, "socket", return_value=self.ephemeral)

    def test_no_env_gate_power_read_only_false(self):
        snap = self.robot.snapshot()
        self.assertFalse(snap.get("power_read_only"))
        reply = json.dumps(
            {"cmdName": "power_on", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 200)
        self.assertEqual(handler._payload.get("errorCode"), "0")
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertFalse(self.main.closed)

    def test_not_connected_allow_false_no_send(self):
        self.robot.command = None
        handler = self._power("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("未連接", handler._payload.get("message", ""))

    def test_connected_without_ack_still_sends_when_no_cab_error(self):
        """無 hasCabError 時不要求 cab_error_acknowledged；可直接送 power_on。"""
        self.robot.cab_error_acknowledged = False
        reply = json.dumps(
            {"cmdName": "power_on", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 200)
        self.assertEqual(_cmds(self.ephemeral.sent), ["power_on"])
        self.assertNotIn("離開", handler._payload.get("message", ""))

    def test_connected_left_allow_true_sends_power_on(self):
        reply = json.dumps(
            {"cmdName": "power_on", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 200)
        self.assertEqual(_cmds(self.ephemeral.sent), ["power_on"])
        _assert_no_forbidden(self.ephemeral.sent, FORBIDDEN_ON_POWER_ON)
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertEqual(handler._payload.get("errorCode"), "0")
        self.assertFalse(self.main.closed)

    def test_power_on_fail_keeps_powered_off(self):
        reply = json.dumps(
            {"cmdName": "power_on", "errorCode": "3", "errorMsg": "fail"}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(_cmds(self.ephemeral.sent), ["power_on"])
        self.assertFalse(handler._payload.get("powered") in (1, True, "1"))
        self.assertEqual(handler._payload.get("errorCode"), "3")

    def test_estop_allow_false_no_send(self):
        self.robot.estop = 1
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            handler = self._power("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("急停", handler._payload.get("message", ""))

    def test_has_error_no_send(self):
        bad = {
            "errorSource": "command",
            "errorCode": "3",
            "errorMsg": "權限拒絕",
            "ip": "10.5.5.100",
            "selectable": True,
        }
        with mock.patch.object(db, "_query_cabinet_info", return_value=bad):
            handler = self._power("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("錯誤", handler._payload.get("message", ""))

    def test_already_powered_no_send(self):
        self.robot.powered = 1
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            handler = self._power("on")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("已上電", handler._payload.get("message", ""))

    def test_power_off_success(self):
        self.robot.powered = 1
        reply = json.dumps(
            {"cmdName": "power_off", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("off")
        self.assertEqual(handler._code, 200)
        self.assertEqual(_cmds(self.ephemeral.sent), ["power_off"])
        _assert_no_forbidden(self.ephemeral.sent, FORBIDDEN_ON_POWER_OFF)
        self.assertFalse(handler._payload.get("powered") in (1, True, "1"))
        self.assertEqual(handler._payload.get("errorCode"), "0")

    def test_power_off_fail_keeps_powered_on(self):
        self.robot.powered = 1
        reply = json.dumps(
            {"cmdName": "power_off", "errorCode": "5", "errorMsg": "busy"}
        ).encode("utf-8")
        self.ephemeral.replies = [reply]
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("off")
        self.assertEqual(handler._code, 400)
        self.assertEqual(_cmds(self.ephemeral.sent), ["power_off"])
        self.assertTrue(handler._payload.get("powered") in (1, True, "1"))
        self.assertEqual(handler._payload.get("errorCode"), "5")

    def test_power_off_estop_no_send(self):
        self.robot.powered = 1
        self.robot.estop = 1
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            handler = self._power("off")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("急停", handler._payload.get("message", ""))

    def test_power_off_not_powered_no_send(self):
        self.robot.powered = 0
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            handler = self._power("off")
        self.assertEqual(handler._code, 400)
        self.assertEqual(self.ephemeral.sent, [])
        self.assertIn("未上電", handler._payload.get("message", ""))

    def test_ack_sets_flag_without_controller_send(self):
        self.robot.cab_error_acknowledged = False
        handler = FakeHandler("/api/cab-error/ack", b"{}")
        handler.do_POST()
        self.assertEqual(handler._code, 200)
        self.assertTrue(handler._payload.get("cabErrorAcknowledged"))
        self.assertEqual(self.ephemeral.sent, [])

    def test_cabinet_has_error_matches_js_rules(self):
        self.assertFalse(db.cabinet_has_error({"errorSource": "command", "errorCode": "0", "errorMsg": ""}))
        self.assertTrue(db.cabinet_has_error({"errorSource": "command", "errorCode": "3", "errorMsg": ""}))
        self.assertTrue(db.cabinet_has_error({"errorSource": "command", "errorCode": "0", "errorMsg": "x"}))
        self.assertTrue(db.cabinet_has_error({"errorSource": "local", "errorCode": "", "errorMsg": ""}))

    def test_apply_status_unpowered_not_fault(self):
        """未上電／未使能只寫 message，不可 fault（否則連線後誤示危險）。"""
        self.robot.powered = 1
        self.robot.enabled = 1
        self.robot.estop = 0
        self.robot.fault = False
        self.robot.apply_status({
            "powered_on": 0,
            "enabled": 0,
            "emergency_stop": 0,
            "joint_actual_position": [0, 0, 0, 0, 0, 0],
        })
        self.assertEqual(self.robot.powered, 0)
        self.assertEqual(self.robot.enabled, 0)
        self.assertFalse(self.robot.fault)
        self.assertIn("未上電", self.robot.message)
        self.assertIn("未使能", self.robot.message)
        self.assertTrue(self.robot.command is self.main)

    def test_apply_status_estop_is_fault(self):
        self.robot.apply_status({
            "powered_on": 1,
            "enabled": 1,
            "emergency_stop": 1,
        })
        self.assertTrue(self.robot.fault)
        self.assertIn("急停", self.robot.message)

    def test_power_on_slow_reply_success_still_connected(self):
        """Simulate delayed controller reply; still under 30s timeout."""
        reply = json.dumps(
            {
                "cmdName": "power_on",
                "errorCode": "0",
                "errorMsg": "",
                "power status": "True",
            }
        ).encode("utf-8")
        self.ephemeral = ScriptedSocket(replies=[reply], recv_delay=0.05)
        self.command = self.ephemeral
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 200)
        self.assertTrue(handler._payload.get("connected"))
        self.assertIs(self.robot.command, self.main)
        self.assertFalse(self.main.closed)
        self.assertIn(db.POWER_ON_RECV_TIMEOUT_SEC, self.ephemeral.timeouts)
        self.assertIn("power status=", handler._payload.get("message", ""))
        self.assertEqual(handler._payload.get("errorCode"), "0")

    def test_power_on_timeout_keeps_main_link(self):
        self.ephemeral = ScriptedSocket(recv_error=socket.timeout("timed out"))
        self.command = self.ephemeral
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 400)
        self.assertIn("上電逾時", handler._payload.get("message", ""))
        self.assertNotIn("連線已中斷", handler._payload.get("message", ""))
        self.assertTrue(handler._payload.get("connected"))
        self.assertIs(self.robot.command, self.main)
        self.assertFalse(self.main.closed)

        # Main-socket drain path still works for ordinary transact leftovers.
        self.robot.command_needs_drain = True
        late = json.dumps(
            {"cmdName": "power_on", "errorCode": "0", "errorMsg": ""}
        ).encode("utf-8")
        next_reply = json.dumps(
            {"cmdName": "get_joint_pos", "errorCode": "0", "joint_pos": [0, 0, 0, 0, 0, 0]}
        ).encode("utf-8")
        self.main.replies = [late]

        def sendall_then_queue(data):
            self.main.sent.append(bytes(data))
            self.main.replies.append(next_reply)

        self.main.sendall = sendall_then_queue  # type: ignore[method-assign]
        got = self.robot.transact({"cmdName": "get_joint_pos"})
        self.assertEqual(got.get("cmdName"), "get_joint_pos")
        self.assertGreaterEqual(self.main.drain_reads, 1)
        self.assertFalse(self.robot.command_needs_drain)

    def test_power_on_oserror_keeps_main_link(self):
        self.ephemeral = ScriptedSocket(recv_error=OSError("reset"))
        self.command = self.ephemeral
        with mock.patch.object(db, "_query_cabinet_info", return_value=self._good_cab()):
            with self._patch_ephemeral_socket():
                handler = self._power("on")
        self.assertEqual(handler._code, 500)
        self.assertIn("上電通訊失敗", handler._payload.get("message", ""))
        self.assertNotIn("連線已中斷", handler._payload.get("message", ""))
        self.assertTrue(handler._payload.get("connected"))
        self.assertIs(self.robot.command, self.main)
        self.assertFalse(self.main.closed)


if __name__ == "__main__":
    unittest.main()
