"use strict";

var assert = require("assert");
var logic = require("./cab_error_logic.js");

function testNoError() {
  var item = { errorSource: "command", errorCode: "0", errorMsg: "" };
  assert.strictEqual(logic.hasError(item), false);
  assert.strictEqual(logic.leaveButtonEnabled(item), true);
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.hasError, false);
  assert.strictEqual(built.count, 0);
  assert.strictEqual(built.cards.length, 1);
  assert.strictEqual(built.cards[0].kind, "ok");
  assert.strictEqual(built.cards[0].title, "無錯誤（errorCode: 0）");
}

function testNonZeroCode() {
  var item = { errorSource: "command", errorCode: "3", errorMsg: "" };
  assert.strictEqual(logic.hasError(item), true);
  assert.strictEqual(logic.leaveButtonEnabled(item), false);
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.count, 1);
  assert.strictEqual(built.cards[0].errorCode, "3");
  assert.strictEqual(built.cards[0].source, "command");
}

function testSingleMsgString() {
  var item = { errorSource: "command", errorCode: "2", errorMsg: "呼叫失敗" };
  assert.strictEqual(logic.hasError(item), true);
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.count, 1);
  assert.strictEqual(built.cards[0].errorMsg, "呼叫失敗");
}

function testMsgArrayMulti() {
  var item = {
    errorSource: "command",
    errorCode: "8",
    errorMsg: ["急停", "保護停"]
  };
  assert.strictEqual(logic.hasError(item), true);
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.count, 2);
  assert.strictEqual(built.cards[0].index, 1);
  assert.strictEqual(built.cards[0].errorMsg, "急停");
  assert.strictEqual(built.cards[1].errorMsg, "保護停");
}

function testMultilineStringNotSplit() {
  var text = "第一行\n第二行\n第三行";
  var item = { errorSource: "command", errorCode: "9", errorMsg: text };
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.count, 1);
  assert.strictEqual(built.cards[0].errorMsg, text);
}

function testLongStringPreserved() {
  var long = "X".repeat(4000);
  var item = { errorSource: "command", errorCode: "10", errorMsg: long };
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.count, 1);
  assert.strictEqual(built.cards[0].errorMsg.length, 4000);
}

function testLocalError() {
  var item = { errorSource: "local", errorCode: "", errorMsg: "timed out" };
  assert.strictEqual(logic.hasError(item), true);
  assert.strictEqual(logic.leaveButtonEnabled(item), false);
  var built = logic.buildErrorCards(item);
  assert.strictEqual(built.cards[0].source, "local");
  assert.strictEqual(built.cards[0].errorMsg, "timed out");
}

function testLeaveRecoversWhenErrorClears() {
  var bad = { errorSource: "command", errorCode: "3", errorMsg: "x" };
  var good = { errorSource: "command", errorCode: "0", errorMsg: "" };
  assert.strictEqual(logic.leaveButtonEnabled(bad), false);
  assert.strictEqual(logic.leaveButtonEnabled(good), true);
}

function testPowerEnableIconLock() {
  assert.strictEqual(logic.powerEnableIconsLocked(true), true);
  assert.strictEqual(logic.powerEnableIconsLocked(false), false);
}

function testPowerTabAllowRules() {
  // 未連接
  assert.strictEqual(
    logic.powerTabAllowed({ viewLocked: false, linked: false, leftErrorView: false }),
    false
  );
  assert.strictEqual(
    logic.powerTabBlockReason({ viewLocked: false, linked: false, leftErrorView: false }),
    "尚未連接電控柜"
  );
  // 已連接，尚未按離開
  assert.strictEqual(
    logic.powerTabAllowed({ viewLocked: false, linked: true, leftErrorView: false }),
    false
  );
  assert.strictEqual(
    logic.powerTabBlockReason({ viewLocked: false, linked: true, leftErrorView: false }),
    "請先離開錯誤訊息畫面"
  );
  // 錯誤畫面尚未離開（viewLocked）
  assert.strictEqual(
    logic.powerTabAllowed({ viewLocked: true, linked: true, leftErrorView: false }),
    false
  );
  // 已連接，按了離開且無錯誤
  assert.strictEqual(
    logic.powerTabAllowed({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 0
    }),
    true
  );
  assert.strictEqual(
    logic.powerTabBlockReason({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 0
    }),
    ""
  );
  // 急停
  assert.strictEqual(
    logic.powerTabAllowed({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 1,
      powered: 0
    }),
    false
  );
  assert.strictEqual(
    logic.powerTabBlockReason({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 1,
      powered: 0
    }),
    "急停中"
  );
  // 已上電不鎖頂部（可開斷電確認）
  assert.strictEqual(
    logic.powerTabAllowed({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 1
    }),
    true
  );
  assert.strictEqual(
    logic.powerTabBlockReason({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 1
    }),
    ""
  );
}

function testSuccessorLock() {
  var none = logic.tabActiveFlags({
    networkLive: false,
    cabinetLive: false,
    powered: 0,
    enableActive: false
  });
  assert.deepStrictEqual(none, {
    network: false,
    cabinet: false,
    power: false,
    enable: false
  });
  assert.strictEqual(logic.tabLockedBySuccessor("network", none), false);
  assert.strictEqual(logic.tabLockedBySuccessor("cabinet", none), false);
  assert.strictEqual(logic.tabLockedBySuccessor("power", none), false);

  var powered = logic.tabActiveFlags({
    networkLive: true,
    cabinetLive: true,
    powered: 1,
    enableActive: false
  });
  assert.strictEqual(powered.power, true);
  assert.strictEqual(logic.tabLockedBySuccessor("network", powered), true);
  assert.strictEqual(logic.tabLockedBySuccessor("cabinet", powered), true);
  assert.strictEqual(logic.tabLockedBySuccessor("power", powered), false);

  var enabled = logic.tabActiveFlags({
    networkLive: true,
    cabinetLive: true,
    powered: 1,
    enableActive: true
  });
  assert.strictEqual(logic.tabLockedBySuccessor("power", enabled), true);
  assert.strictEqual(logic.tabLockedBySuccessor("cabinet", enabled), true);
  assert.strictEqual(logic.tabLockedBySuccessor("network", enabled), true);
  assert.strictEqual(logic.tabLockedBySuccessor("enable", enabled), false);
}

function testPowerConfirmActions() {
  var offState = logic.powerConfirmActions(0);
  assert.strictEqual(offState.primaryLabel, "上電");
  assert.strictEqual(offState.primaryAction, "on");
  assert.strictEqual(offState.leaveLabel, "離開");
  var onState = logic.powerConfirmActions(1);
  assert.strictEqual(onState.primaryLabel, "斷電");
  assert.strictEqual(onState.primaryAction, "off");
  assert.strictEqual(onState.leaveLabel, "離開");
}

function testPowerIconAfterReply() {
  assert.strictEqual(
    logic.powerIconPoweredAfterReply({ previousPowered: 0, action: "on", errorCode: "0" }),
    true
  );
  assert.strictEqual(
    logic.powerIconPoweredAfterReply({ previousPowered: 1, action: "off", errorCode: "0" }),
    false
  );
  assert.strictEqual(
    logic.powerIconPoweredAfterReply({ previousPowered: 0, action: "on", errorCode: "3" }),
    false
  );
  assert.strictEqual(
    logic.powerIconPoweredAfterReply({ previousPowered: 1, action: "off", errorCode: "5" }),
    true
  );
}

function testNoControlCommandsInModule() {
  var src = require("fs").readFileSync(require("path").join(__dirname, "cab_error_logic.js"), "utf8");
  // Tab id may use "enable"; ban controller cmd-like tokens only.
  ["power_on", "power_off", "enable_robot", "jog", "get_robot_state_with_write_back"].forEach(function (token) {
    assert.strictEqual(src.indexOf(token), -1, "must not mention " + token);
  });
}

function run() {
  testNoError();
  testNonZeroCode();
  testSingleMsgString();
  testMsgArrayMulti();
  testMultilineStringNotSplit();
  testLongStringPreserved();
  testLocalError();
  testLeaveRecoversWhenErrorClears();
  testPowerEnableIconLock();
  testPowerTabAllowRules();
  testSuccessorLock();
  testPowerConfirmActions();
  testPowerIconAfterReply();
  testNoControlCommandsInModule();
  console.log("ok");
}

run();
