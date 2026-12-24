"use strict";

var assert = require("assert");
var logic = require("./flow_logic.js");

assert.strictEqual(logic.flowNameError("  ", []), "流程名稱不可空白");
assert.strictEqual(logic.flowNameError("123456789012345678901", []), "流程名稱最多 20 字");
assert.strictEqual(logic.flowNameError("空白項目", []), "流程名稱不能重覆");
assert.strictEqual(logic.flowNameError("標準示範", []), "流程名稱不能重覆");
assert.strictEqual(logic.flowNameError("返回原位", ["返回原位"]), "流程名稱不能重覆");
assert.strictEqual(logic.flowNameError(" 返回原位 ", []), "");
assert.strictEqual(logic.FLOW_SPEED_DEFAULT, 5);
assert.strictEqual(logic.clampFlowSpeed(5), 5);
assert.deepStrictEqual(logic.flowSpeedButtons(1), { speed: 1, downDisabled: true, upDisabled: false });
assert.deepStrictEqual(logic.flowSpeedButtons(15), { speed: 15, downDisabled: false, upDisabled: true });
assert.strictEqual(logic.flowActionsDisabled(""), true);
assert.strictEqual(logic.flowActionsDisabled("standard-demo"), true);
assert.strictEqual(logic.flowActionsDisabled("返回原位"), false);
assert.deepStrictEqual(logic.flowPauseControl(false), { title: "暫停", label: "⏸", paused: false });
assert.deepStrictEqual(logic.flowPauseControl(true), { title: "繼續", label: "▶", paused: true });
assert.strictEqual(logic.flowPreviewSeconds([0, 0, 0, 0, 0, 0], [10, 0, 0, 0, 0, 0], 5), 2);
assert.deepStrictEqual(logic.screenJointReadings([1.24, 2, 3, 4, 5, 6.26]), [1.2, 2, 3, 4, 5, 6.3]);
console.log("test_flow_logic.js ok");
