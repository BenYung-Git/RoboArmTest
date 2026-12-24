"""Mock-only flow save and joint_move checks. No real cabinet."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import device_bridge as db


class ScriptedSocket:
    def __init__(self, replies=None):
        self.replies = list(replies or [])
        self.sent = []
        self.closed = False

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


def _reply(code="0", msg=""):
    return json.dumps({
        "errorCode": code,
        "errorMsg": msg,
        "cmdName": "joint_move",
    }).encode("utf-8")


class FlowExecuteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.flows_path = Path(self.tmp.name) / "flows.json"
        self.path_patch = mock.patch.object(db, "FLOWS_PATH", self.flows_path)
        self.path_patch.start()
        self.robot = db.RobotLink()
        self.sock = ScriptedSocket([_reply()])
        self.robot.command = self.sock
        self.robot.status = ScriptedSocket()
        self.robot.ip = "10.5.5.100"
        self.robot.enabled = 1
        self.robot.joints = [-66.3, 87.7, 1.6, 190.1, -98.9, 263.2]
        self.robot.status_joints_ready = True
        self.old = db.ROBOT
        db.ROBOT = self.robot

    def tearDown(self):
        db.ROBOT = self.old
        self.path_patch.stop()
        self.tmp.cleanup()

    def _save(self, name="返回原位", joints=None):
        return db.save_flow(name, joints or [1, 2, 3, 4, 5, 6], real_mode=False)

    def test_save_and_reject_names(self):
        self.assertTrue(self._save()["ok"])
        self.assertEqual(db.load_flows()[0]["name"], "返回原位")
        self.assertEqual(self._save("返回原位")["message"], "流程名稱不能重覆")
        self.assertEqual(db.save_flow("   ", [1, 2, 3, 4, 5, 6])["message"], "流程名稱不可空白")
        self.assertEqual(db.save_flow("一二三四五六七八九十一二三四五六七八九十多", [1, 2, 3, 4, 5, 6])["message"], "流程名稱最多 20 字")
        self.assertEqual(db.save_flow("空白項目", [1, 2, 3, 4, 5, 6])["message"], "流程名稱不能重覆")
        self.assertEqual(db.save_flow("標準示範", [1, 2, 3, 4, 5, 6])["message"], "流程名稱不能重覆")

    def test_missing_and_corrupt_flows_are_empty(self):
        self.assertEqual(db.load_flows(), [])
        self.flows_path.write_text("{not json", encoding="utf-8")
        self.assertEqual(db.load_flows(), [])

    def test_execute_sends_v3_joint_move_json(self):
        self._save(joints=[-60.0, 87.7, 1.6, 190.1, -98.9, 263.2])
        state, code = self.robot.execute_flow("返回原位", 5)
        self.assertEqual(code, 200)
        self.assertEqual(state["message"], "已送出")
        sent = json.loads(self.sock.sent[0].decode("utf-8"))
        self.assertEqual(sent, {
            "cmdName": "joint_move",
            "relFlag": 0,
            "jointPosition": [-60.0, 87.7, 1.6, 190.1, -98.9, 263.2],
            "speed": 5,
            "accel": 30,
        })
        self.assertEqual(set(sent), {"cmdName", "relFlag", "jointPosition", "speed", "accel"})

    def test_speed_enable_joints_and_limit_reject_without_send(self):
        self._save()
        state, code = self.robot.execute_flow("返回原位", 16)
        self.assertEqual(code, 400)
        self.assertEqual(self.sock.sent, [])

        self.robot.enabled = 0
        state, code = self.robot.execute_flow("返回原位", 5)
        self.assertEqual(code, 400)
        self.assertEqual(state["message"], "尚未使能")
        self.assertEqual(self.sock.sent, [])

        self.robot.enabled = 1
        self.robot.status_joints_ready = False
        self.robot.joints = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        with mock.patch.object(self.robot, "refresh_status_joints", return_value=False):
            state, code = self.robot.execute_flow("返回原位", 5)
        self.assertEqual(code, 400)
        self.assertEqual(state["message"], "角度讀數無效")
        self.assertEqual(self.sock.sent, [])

        self.robot.status_joints_ready = True
        self.flows_path.write_text(json.dumps({
            "flows": [{
                "name": "超限",
                "joints": [400, 0, 0, 0, 0, 0],
                "created_at": "2026-12-23T00:00:00",
            }]
        }), encoding="utf-8")
        state, code = self.robot.execute_flow("超限", 5)
        self.assertEqual(code, 400)
        self.assertEqual(state["message"], "目標角度超出關節限位")
        self.assertEqual(self.sock.sent, [])

    def test_nonzero_error_is_not_success(self):
        self._save()
        self.sock.replies = [_reply("1", "mock error")]
        state, code = self.robot.execute_flow("返回原位", 5)
        self.assertEqual(code, 400)
        self.assertEqual(state["message"], "mock error")
        self.assertNotEqual(state.get("message"), "已送出")

    def test_real_save_refreshes_status_before_reject(self):
        with mock.patch.object(self.robot, "refresh_status_joints", return_value=False) as refresh:
            result = db.save_flow("實機原位", [1, 2, 3, 4, 5, 6], real_mode=True)
        refresh.assert_called_once()
        self.assertFalse(result["ok"])
        self.assertEqual(result["message"], "角度讀數無效")
        self.assertEqual(db.load_flows(), [])

        with mock.patch.object(self.robot, "refresh_status_joints", return_value=True):
            result = db.save_flow("實機原位", [1, 2, 3, 4, 5, 6], real_mode=True)
        self.assertTrue(result["ok"])
        self.assertEqual(db.load_flows()[0]["joints"], [1.0, 2.0, 3.0, 4.0, 5.0, 6.0])

    def test_stop_flow_sends_existing_stop_program(self):
        self.sock.replies = [json.dumps({
            "errorCode": "0",
            "errorMsg": "",
            "cmdName": "stop_program",
        }).encode("utf-8")]
        state, code = self.robot.stop_flow()
        self.assertEqual(code, 200)
        self.assertEqual(state["message"], "已送出停止")
        sent = json.loads(self.sock.sent[0].decode("utf-8"))
        self.assertEqual(sent, {"cmdName": "stop_program"})

    def test_stop_flow_timeout_is_no_reply(self):
        class TimeoutSocket(ScriptedSocket):
            def recv(self, size):
                raise TimeoutError("timed out")

        timeout_sock = TimeoutSocket()
        self.robot.command = timeout_sock
        state, code = self.robot.stop_flow()
        self.assertEqual(code, 400)
        self.assertEqual(state["message"], "未收到回應")
        self.assertNotEqual(state.get("message"), "已送出停止")

    def test_timeout_is_no_reply(self):
        self._save()

        class TimeoutSocket(ScriptedSocket):
            def recv(self, size):
                raise TimeoutError("timed out")

        timeout_sock = TimeoutSocket()
        self.robot.command = timeout_sock
        state, code = self.robot.execute_flow("返回原位", 5)
        self.assertEqual(code, 400)
        self.assertEqual(state["message"], "未收到回應")
        self.assertNotEqual(state.get("message"), "已送出")
        sent = json.loads(timeout_sock.sent[0].decode("utf-8"))
        self.assertEqual(set(sent), {"cmdName", "relFlag", "jointPosition", "speed", "accel"})


if __name__ == "__main__":
    unittest.main()
