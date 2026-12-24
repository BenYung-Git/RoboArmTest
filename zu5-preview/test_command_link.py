"""Linked 10001 traffic stays on self.command, with one reconnect retry."""
from __future__ import annotations

import json
import unittest
from unittest import mock

import device_bridge as db


class ScriptedSocket:
    def __init__(self, replies=None, recv_error=None):
        self.replies = list(replies or [])
        self.sent = []
        self.closed = False
        self.timeout = None
        self.recv_error = recv_error
        self.address = None

    def settimeout(self, value):
        self.timeout = value

    def connect(self, address):
        self.address = address

    def sendall(self, data):
        self.sent.append(bytes(data))

    def recv(self, size):
        if self.recv_error is not None:
            raise self.recv_error
        if not self.replies:
            return b""
        return self.replies.pop(0)

    def close(self):
        self.closed = True


def _reply(cmd, **extra):
    payload = {"cmdName": cmd, "errorCode": "0", "errorMsg": ""}
    payload.update(extra)
    return json.dumps(payload).encode("utf-8")


def _cmds(sent):
    names = []
    for raw in sent:
        names.append(str(json.loads(raw.decode("utf-8")).get("cmdName", "")))
    return names


class CommandLinkTests(unittest.TestCase):
    def setUp(self):
        self.robot = db.RobotLink()
        self.main = ScriptedSocket()
        self.robot.command = self.main
        self.robot.ip = "10.5.5.100"
        self.old = db.ROBOT
        db.ROBOT = self.robot

    def tearDown(self):
        db.ROBOT = self.old

    def test_j1_to_j4_jog_use_min_speed_on_command_socket(self):
        self.robot.joints = [0, 0, 0, 0, 0, 0]
        for joint in (0, 1, 2, 3):
            self.main.sent = []
            self.main.replies = [_reply("jog")]
            state, code = self.robot.api_jog(joint, 1)
            self.assertEqual(code, 200, joint)
            self.assertTrue(state.get("connected"))
            payload = json.loads(self.main.sent[0].decode("utf-8"))
            self.assertEqual(payload.get("cmdName"), "jog")
            self.assertEqual(payload.get("jnum"), joint)
            self.assertEqual(payload.get("jogvel"), db.JOG_SPEED_MIN)
            self.main.replies = [_reply("jog")]
            self.robot.api_stop(joint)

    def test_enabled_stop_reads_joints_once_without_reconnect(self):
        self.robot.enabled = 1
        self.robot.joints = [0, 0, 0, 0, 0, 0]
        self.main.replies = [
            _reply("jog"),
            _reply("get_joint_pos", joint_pos=[-65.6, 87.7, 1.5, 190.6, -85.8, 268.0]),
        ]
        state, code = self.robot.api_stop(4)
        self.assertEqual(code, 200)
        self.assertFalse(state.get("fault"))
        self.assertEqual(_cmds(self.main.sent), ["jog", "get_joint_pos"])
        self.assertEqual(state.get("joints"), [-65.6, 87.7, 1.5, 190.6, -85.8, 268.0])

    def test_stop_without_enable_does_not_read_joints(self):
        self.robot.enabled = 0
        self.robot.joints = [1, 2, 3, 4, 5, 6]
        self.main.replies = [_reply("jog")]
        state, code = self.robot.api_stop(4)
        self.assertEqual(code, 200)
        self.assertEqual(_cmds(self.main.sent), ["jog"])
        self.assertEqual(state.get("joints"), [1, 2, 3, 4, 5, 6])

    def test_failed_stop_does_not_read_joints(self):
        self.robot.enabled = 1
        self.robot.joints = [1, 2, 3, 4, 5, 6]
        self.main.replies = [_reply("jog", errorCode="1", errorMsg="stop failed")]
        state, code = self.robot.api_stop(4)
        self.assertEqual(code, 200)
        self.assertTrue(state.get("fault"))
        self.assertEqual(_cmds(self.main.sent), ["jog"])
        self.assertEqual(self.robot.joints, [1, 2, 3, 4, 5, 6])

    def test_joint_read_failure_keeps_old_joints_and_does_not_reconnect(self):
        self.robot.enabled = 1
        self.robot.joints = [1, 2, 3, 4, 5, 6]
        self.main.replies = [_reply("jog")]
        with mock.patch.object(db.socket, "socket") as socket_ctor:
            state, code = self.robot.api_stop(4)
        socket_ctor.assert_not_called()
        self.assertEqual(code, 200)
        self.assertEqual(_cmds(self.main.sent), ["jog", "get_joint_pos"])
        self.assertEqual(state.get("joints"), [1, 2, 3, 4, 5, 6])
        self.assertIs(self.robot.command, self.main)

    def test_j2_j3_jog_sends_on_command_socket(self):
        self.robot.joints = [0, 0, 0, 0, 0, 0]
        for joint in (1, 2):
            self.main.sent = []
            self.main.replies = [_reply("jog")]
            state, code = self.robot.api_jog(joint, -1)
            self.assertEqual(code, 200, joint)
            payload = json.loads(self.main.sent[0].decode("utf-8"))
            self.assertEqual(payload.get("cmdName"), "jog")
            self.assertEqual(payload.get("jnum"), joint)
            self.assertEqual(payload.get("jogvel"), -db.JOG_SPEED_MIN)
            self.main.replies = [_reply("jog")]
            self.robot.api_stop(joint)

    def test_jog_oserror_reconnects_and_retries_once(self):
        self.main.recv_error = OSError("reset")
        retry = ScriptedSocket(replies=[_reply("jog")])
        with mock.patch.object(db.socket, "socket", return_value=retry):
            state = self.robot.jog(4, 1)
        self.assertTrue(state.get("connected"))
        self.assertEqual(_cmds(retry.sent), ["jog"])
        self.assertIs(self.robot.command, retry)
        self.assertFalse(state.get("fault"))

    def test_refresh_uses_command_socket_not_query_side_socket(self):
        self.main.replies = [_reply("get_version")]
        with mock.patch.object(db, "_query_cabinet_info") as query_cab:
            info = self.robot.refresh_cab_error_snapshot()
        query_cab.assert_not_called()
        self.assertEqual(_cmds(self.main.sent), ["get_version"])
        self.assertEqual(info.get("errorCode"), "0")

    def test_scan_skips_new_10001_for_linked_cabinet(self):
        self.main.replies = [_reply("get_version", version="1.7.2")]
        wifi = {"connected": True, "cab_ip": "10.5.5.100", "name": "CAB"}
        with mock.patch.object(db, "wifi_current", return_value=wifi), mock.patch.object(
            db, "_wifi_local_ipv4", return_value="10.5.5.20"
        ), mock.patch.object(db, "_wifi_gateway_ip", return_value="10.5.5.100"), mock.patch.object(
            db, "_arp_ipv4s", return_value=[]
        ), mock.patch.object(db, "_port_open", return_value=False) as port_open, mock.patch.object(
            db, "_query_cabinet_info"
        ) as query_cab:
            result = db.cabinets_nearby()
        probed = [call.args[0] for call in port_open.call_args_list]
        self.assertNotIn("10.5.5.100", probed)
        query_cab.assert_not_called()
        self.assertEqual(_cmds(self.main.sent), ["get_version"])
        ips = [item.get("ip") for item in result.get("cabinets") or []]
        self.assertIn("10.5.5.100", ips)


if __name__ == "__main__":
    unittest.main()
