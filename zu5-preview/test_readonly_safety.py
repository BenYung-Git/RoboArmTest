"""Fake-socket unit tests for read-only bridge safety. No real network."""
from __future__ import annotations

import io
import json
import unittest
from unittest import mock

import device_bridge as db


class FakeSocket:
    def __init__(self):
        self.sent = []
        self.closed = False
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        return b""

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
        body = json.dumps(payload).encode("utf-8")
        self.wfile.write(body)


class ReadOnlySafetyTests(unittest.TestCase):
    def test_snapshot_includes_read_only_true(self):
        robot = db.RobotLink()
        snap = robot.snapshot()
        self.assertTrue(snap["read_only"])
        self.assertFalse(snap["connected"])

    def test_disconnect_closes_sockets_without_send(self):
        robot = db.RobotLink()
        command = FakeSocket()
        status = FakeSocket()
        robot.command = command
        robot.status = status
        robot.ip = "10.5.5.100"
        snap = robot.disconnect()
        self.assertEqual(command.sent, [])
        self.assertEqual(status.sent, [])
        self.assertTrue(command.closed)
        self.assertTrue(status.closed)
        self.assertIsNone(robot.command)
        self.assertIsNone(robot.status)
        self.assertFalse(snap["connected"])
        self.assertTrue(snap["read_only"])

    def test_api_jog_rejects_j2_and_j3(self):
        robot = db.RobotLink()
        command = FakeSocket()
        robot.command = command
        robot.ip = "10.5.5.100"
        old = db.ROBOT
        db.ROBOT = robot
        try:
            with mock.patch.object(robot, "jog", wraps=robot.jog) as jog_mock:
                with mock.patch.object(robot, "send", wraps=robot.send) as send_mock:
                    for joint in (1, 2):
                        body = json.dumps({"joint": joint, "direction": 1}).encode("utf-8")
                        handler = FakeHandler("/api/jog", body)
                        handler.do_POST()
                        self.assertEqual(handler._code, 403, joint)
                        self.assertEqual(handler._payload.get("message"), "J2/J3 已鎖定")
                        self.assertEqual(command.sent, [])
                    jog_mock.assert_not_called()
                    send_mock.assert_not_called()
        finally:
            db.ROBOT = old

    def test_api_jog_allows_j1_j4_j5_and_j6(self):
        robot = db.RobotLink()
        command = FakeSocket()
        robot.command = command
        robot.ip = "10.5.5.100"
        old = db.ROBOT
        db.ROBOT = robot
        try:
            for joint in (0, 3, 4, 5):
                with mock.patch.object(robot, "jog", return_value=robot.snapshot()) as jog_mock:
                    body = json.dumps({"joint": joint, "direction": 1}).encode("utf-8")
                    handler = FakeHandler("/api/jog", body)
                    handler.do_POST()
                    self.assertEqual(handler._code, 200, joint)
                    jog_mock.assert_called_once_with(joint, 1)
        finally:
            db.ROBOT = old

    def test_api_stop_allows_j1_j4_j5_and_j6(self):
        robot = db.RobotLink()
        command = FakeSocket()
        robot.command = command
        robot.ip = "10.5.5.100"
        old = db.ROBOT
        db.ROBOT = robot
        try:
            for joint in (0, 3, 4, 5):
                with mock.patch.object(robot, "stop", return_value=robot.snapshot()) as stop_mock:
                    body = json.dumps({"joint": joint}).encode("utf-8")
                    handler = FakeHandler("/api/stop", body)
                    handler.do_POST()
                    self.assertEqual(handler._code, 200, joint)
                    stop_mock.assert_called_once_with(joint)
        finally:
            db.ROBOT = old

    def test_api_disconnect_closes_without_send(self):
        robot = db.RobotLink()
        command = FakeSocket()
        robot.command = command
        robot.ip = "10.5.5.100"
        old = db.ROBOT
        db.ROBOT = robot
        try:
            handler = FakeHandler("/api/disconnect", b"{}")
            handler.do_POST()
            self.assertEqual(handler._code, 200)
            self.assertFalse(handler._payload.get("connected"))
            self.assertTrue(handler._payload.get("read_only"))
            self.assertEqual(command.sent, [])
            self.assertTrue(command.closed)
        finally:
            db.ROBOT = old


if __name__ == "__main__":
    unittest.main()
