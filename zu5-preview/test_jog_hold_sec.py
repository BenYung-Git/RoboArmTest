"""Jog holdSec clamp and watchdog timeout. Fake sockets only."""
from __future__ import annotations

import io
import json
import unittest
from unittest import mock

import device_bridge as db


class ScriptedSocket:
    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.sent = []
        self.closed = False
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
        self.closed = True


class FakeHandler(db.Handler):
    def __init__(self, path, body=b"{}"):
        self.path = path
        self.headers = {"Content-Length": str(len(body))}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self._code = None
        self._payload = None

    def end_json(self, payload, code=200):
        self._code = code
        self._payload = payload


def _reply(cmd):
    return json.dumps({"cmdName": cmd, "errorCode": "0", "errorMsg": ""}).encode("utf-8")


class JogHoldSecTests(unittest.TestCase):
    def setUp(self):
        self.robot = db.RobotLink()
        self.main = ScriptedSocket()
        self.robot.command = self.main
        self.robot.ip = "10.5.5.100"
        self.robot.joints = [0, 0, 0, 0, 0, 0]
        self.robot._jog_watch_stop.set()
        self.old = db.ROBOT
        db.ROBOT = self.robot

    def tearDown(self):
        db.ROBOT = self.old

    def _start_jog(self, hold_sec=None):
        self.main.replies = [_reply("jog")]
        if hold_sec is None:
            return self.robot.api_jog(4, 1)
        return self.robot.api_jog(4, 1, hold_sec)

    def test_missing_hold_sec_uses_fallback(self):
        self._start_jog()
        self.assertEqual(self.robot._jog_hold_sec, float(db.JOG_MAX_HOLD_SEC))

    def test_handler_missing_hold_sec_uses_fallback(self):
        self.main.replies = [_reply("jog")]
        body = json.dumps({"joint": 4, "direction": 1}).encode("utf-8")
        handler = FakeHandler("/api/jog", body)
        handler.do_POST()
        self.assertEqual(handler._code, 200)
        self.assertEqual(self.robot._jog_hold_sec, float(db.JOG_MAX_HOLD_SEC))

    def test_handler_passes_hold_sec(self):
        self.main.replies = [_reply("jog")]
        body = json.dumps({"joint": 4, "direction": 1, "holdSec": 1}).encode("utf-8")
        handler = FakeHandler("/api/jog", body)
        handler.do_POST()
        self.assertEqual(handler._code, 200)
        self.assertEqual(self.robot._jog_hold_sec, 1.0)

    def test_hold_sec_clamp(self):
        cases = (
            (1, 1.0),
            (60, 60.0),
            (0, 1.0),
            (999, 60.0),
            ("abc", float(db.JOG_MAX_HOLD_SEC)),
        )
        for raw, expected in cases:
            self.main.sent = []
            self._start_jog(raw)
            self.assertEqual(self.robot._jog_hold_sec, expected, raw)
            self.main.replies = [_reply("jog")]
            self.robot.api_stop(4)

    def test_short_press_not_stopped_by_watchdog(self):
        self._start_jog(1)
        self.robot._jog_watch_tick()
        self.assertEqual(self.robot._jog_joint, 4)
        stop_cmds = [
            json.loads(raw.decode("utf-8"))
            for raw in self.main.sent
            if json.loads(raw.decode("utf-8")).get("jog_mode") == 0
        ]
        self.assertEqual(stop_cmds, [])

    def test_watchdog_stops_only_after_hold_plus_grace(self):
        hold_sec = 1
        self._start_jog(hold_sec)
        limit = float(hold_sec) + db.JOG_HOLD_GRACE_SEC
        started = self.robot._jog_started_at
        beat = self.robot._jog_last_heartbeat
        with mock.patch.object(db.time, "monotonic", return_value=started + limit - 0.01):
            self.robot._jog_watch_tick()
        self.assertEqual(self.robot._jog_joint, 4)
        self.main.replies = [_reply("jog")]
        with mock.patch.object(db.time, "monotonic", return_value=beat + limit):
            self.robot._jog_watch_tick()
        self.assertIsNone(self.robot._jog_joint)
        self.assertIsNone(self.robot._jog_hold_sec)
        payload = json.loads(self.main.sent[-1].decode("utf-8"))
        self.assertEqual(payload.get("cmdName"), "jog")
        self.assertEqual(payload.get("jog_mode"), 0)
        self.assertEqual(payload.get("jnum"), 4)

    def test_clear_jog_state_clears_hold_sec(self):
        self._start_jog(1)
        self.main.replies = [_reply("jog")]
        self.robot.api_stop(4)
        self.assertIsNone(self.robot._jog_hold_sec)


if __name__ == "__main__":
    unittest.main()
