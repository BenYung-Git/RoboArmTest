"""State-file and read-only link-check tests. No real cabinet."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import device_bridge as db


class LinkIconStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "link_icon_state.json"
        self.old_path = db.LINK_ICON_STATE_PATH
        db.LINK_ICON_STATE_PATH = self.path

    def tearDown(self):
        db.LINK_ICON_STATE_PATH = self.old_path
        self.tmp.cleanup()

    def test_missing_file_defaults_false_and_creates_file(self):
        state = db.load_link_icon_state()
        self.assertFalse(state["network"])
        self.assertFalse(state["cabinet"])
        self.assertFalse(state["power"])
        self.assertFalse(state["enable"])
        self.assertTrue(self.path.exists())
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["network"], False)
        self.assertEqual(saved["wifi_name"], "")
        self.assertEqual(saved["cabinet_ip"], "")

    def test_unreadable_file_defaults_false(self):
        self.path.write_text("{not-json", encoding="utf-8")
        state = db.load_link_icon_state()
        self.assertEqual(state, db.default_link_icon_state())

    def test_cascade_clears_later_steps(self):
        saved = db.cascade_link_icon_state(
            {
                "network": False,
                "cabinet": True,
                "power": True,
                "enable": True,
                "wifi_name": "CAB7212231",
                "cabinet_ip": "10.5.5.100",
            }
        )
        self.assertFalse(saved["cabinet"])
        self.assertFalse(saved["power"])
        self.assertFalse(saved["enable"])

    def test_link_check_reads_live_status_without_long_connect(self):
        robot = db.RobotLink()
        old = db.ROBOT
        db.ROBOT = robot
        try:
            with mock.patch.object(
                db,
                "wifi_current",
                return_value={
                    "ok": True,
                    "connected": True,
                    "name": "CAB7212231",
                    "cab_ip": "10.5.5.100",
                },
            ), mock.patch.object(
                db,
                "_query_cabinet_info",
                return_value={
                    "errorSource": "command",
                    "errorCode": "0",
                    "version_raw": '{"errorCode":"0","version":"1.5.13"}',
                },
            ) as version_mock, mock.patch.object(
                db,
                "read_status_port",
                return_value={
                    "ok": True,
                    "powered_on": 1,
                    "enabled": 1,
                    "raw": '{"powered_on":1,"enabled":1}',
                },
            ) as status_mock, mock.patch.object(robot, "connect") as connect_mock:
                result = db.run_link_check()
            connect_mock.assert_not_called()
            version_mock.assert_called_once_with("10.5.5.100")
            status_mock.assert_called_once_with("10.5.5.100")
            self.assertFalse(result["unknown"])
            self.assertTrue(result["live"]["power"])
            self.assertTrue(result["live"]["enable"])
            self.assertTrue(result["enableKnown"])
            # 電控柜 icon 仍只認長連線。
            self.assertFalse(result["saved"]["cabinet"])
            self.assertFalse(result["saved"]["power"])
            self.assertFalse(result["saved"]["enable"])
            self.assertTrue(result["saved"]["network"])
            self.assertEqual(result["saved"]["wifi_name"], "CAB7212231")
            self.assertEqual(result["saved"]["cabinet_ip"], "10.5.5.100")
        finally:
            db.ROBOT = old

    def test_link_check_failure_saves_false_and_marks_unknown(self):
        db.save_link_icon_state(
            {
                "network": True,
                "cabinet": True,
                "power": True,
                "enable": True,
                "wifi_name": "CAB7212231",
                "cabinet_ip": "10.5.5.100",
            }
        )
        with mock.patch.object(
            db,
            "wifi_current",
            return_value={"ok": False, "connected": False, "name": "", "cab_ip": ""},
        ):
            result = db.run_link_check()
        self.assertTrue(result["unknown"])
        self.assertEqual(result["message"], "未知")
        self.assertFalse(result["saved"]["network"])
        self.assertFalse(result["saved"]["cabinet"])
        self.assertFalse(result["saved"]["power"])
        self.assertFalse(result["saved"]["enable"])
        self.assertFalse(result["enableKnown"])

    def test_read_status_port_parses_powered_and_enabled(self):
        payload = b'{"powered_on":0,"enabled":0,"joint_actual_position":[0,0,0,0,0,0]}'

        class StatusSock:
            def __init__(self):
                self.sent = []
                self.closed = False

            def settimeout(self, value):
                self.timeout = value

            def connect(self, address):
                self.address = address

            def sendall(self, data):
                self.sent.append(data)

            def recv(self, size):
                return payload

            def close(self):
                self.closed = True

        sock = StatusSock()
        with mock.patch.object(db.socket, "socket", return_value=sock):
            result = db.read_status_port("10.5.5.100", timeout=1)
        self.assertTrue(result["ok"])
        self.assertEqual(result["powered_on"], 0)
        self.assertEqual(result["enabled"], 0)
        self.assertEqual(sock.sent, [])
        self.assertTrue(sock.closed)
        self.assertEqual(sock.address, ("10.5.5.100", 10000))


if __name__ == "__main__":
    unittest.main()
