"""Fake-socket unit tests for cabinet get_version error fields. No real network."""
from __future__ import annotations

import json
import unittest
from unittest import mock

import device_bridge as db

FORBIDDEN_CMDS = (
    "power_on",
    "power_off",
    "enable",
    "disable",
    "jog",
    "get_robot_state_with_write_back",
)


class ScriptedSocket:
    def __init__(self, chunks=None, connect_error=None):
        self.chunks = list(chunks or [])
        self.connect_error = connect_error
        self.sent = []
        self.closed = False
        self.timeout = None
        self.address = None

    def settimeout(self, value):
        self.timeout = value

    def connect(self, address):
        self.address = address
        if self.connect_error is not None:
            raise self.connect_error

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        if not self.chunks:
            return b""
        return self.chunks.pop(0)

    def close(self):
        self.closed = True


def _cmd_names(sent):
    names = []
    for raw in sent:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        names.append(str(payload.get("cmdName", "")))
    return names


class CabinetQueryErrorTests(unittest.TestCase):
    def test_error_code_zero_keeps_original_fields(self):
        reply = {
            "cmdName": "get_version",
            "errorCode": "0",
            "errorMsg": "",
            "version": "1.7.2",
            "robot_id": "RID1",
            "robot_name": "ArmA",
        }
        sock = ScriptedSocket(chunks=[json.dumps(reply).encode("utf-8")])
        with mock.patch.object(db.socket, "socket", return_value=sock):
            info = db._query_cabinet_info("10.5.5.10")
        self.assertEqual(info["errorSource"], "command")
        self.assertEqual(info["errorCode"], "0")
        self.assertEqual(info["errorMsg"], "")
        self.assertTrue(info["selectable"])
        self.assertEqual(info["version"], "1.7.2")
        self.assertEqual(info["robot_id"], "RID1")
        self.assertEqual(_cmd_names(sock.sent), ["get_version"])
        for name in _cmd_names(sock.sent):
            self.assertNotIn(name, FORBIDDEN_CMDS)

    def test_error_msg_list_preserved(self):
        reply = {
            "cmdName": "get_version",
            "errorCode": "8",
            "errorMsg": ["急停", "保護停"],
        }
        sock = ScriptedSocket(chunks=[json.dumps(reply).encode("utf-8")])
        with mock.patch.object(db.socket, "socket", return_value=sock):
            info = db._query_cabinet_info("10.5.5.13")
        self.assertEqual(info["errorSource"], "command")
        self.assertEqual(info["errorCode"], "8")
        self.assertEqual(info["errorMsg"], ["急停", "保護停"])
        self.assertEqual(_cmd_names(sock.sent), ["get_version"])
        for name in _cmd_names(sock.sent):
            self.assertNotIn(name, FORBIDDEN_CMDS)

    def test_nonzero_error_code_is_command_source(self):
        reply = {
            "cmdName": "get_version",
            "errorCode": "3",
            "errorMsg": "權限拒絕，檢查控制源",
        }
        sock = ScriptedSocket(chunks=[json.dumps(reply).encode("utf-8")])
        with mock.patch.object(db.socket, "socket", return_value=sock):
            info = db._query_cabinet_info("10.5.5.11")
        self.assertEqual(info["errorSource"], "command")
        self.assertEqual(info["errorCode"], "3")
        self.assertEqual(info["errorMsg"], "權限拒絕，檢查控制源")
        self.assertTrue(info["selectable"])
        self.assertEqual(info["version"], "")
        self.assertEqual(_cmd_names(sock.sent), ["get_version"])
        for name in _cmd_names(sock.sent):
            self.assertNotIn(name, FORBIDDEN_CMDS)

    def test_connect_failure_is_local_and_not_selectable(self):
        sock = ScriptedSocket(connect_error=OSError("timed out"))
        with mock.patch.object(db.socket, "socket", return_value=sock):
            info = db._query_cabinet_info("10.5.5.12")
        self.assertEqual(info["errorSource"], "local")
        self.assertEqual(info["errorCode"], "")
        self.assertEqual(info["errorMsg"], "timed out")
        self.assertFalse(info["selectable"])
        self.assertEqual(info["ip"], "10.5.5.12")
        self.assertEqual(sock.sent, [])

    def test_gateway_fallback_includes_empty_error_fields(self):
        item = db._cabinet_item("10.5.5.1")
        self.assertEqual(item["errorSource"], "")
        self.assertEqual(item["errorCode"], "")
        self.assertEqual(item["errorMsg"], "")
        self.assertTrue(item["selectable"])


if __name__ == "__main__":
    unittest.main()
