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

  // 未上電時即使 enabled 殘留也不應鎖電控柜
  var staleEnable = logic.tabActiveFlags({
    networkLive: true,
    cabinetLive: true,
    powered: 0,
    enableActive: 1
  });
  assert.strictEqual(staleEnable.power, false);
  assert.strictEqual(staleEnable.enable, false);
  assert.strictEqual(logic.tabLockedBySuccessor("cabinet", staleEnable), false);
  assert.strictEqual(logic.tabLockedBySuccessor("network", staleEnable), true);
}

function testPredecessorLock() {
  var none = logic.tabActiveFlags({
    networkLive: false,
    cabinetLive: false,
    powered: 0,
    enableActive: false
  });
  // default：僅網絡無前置鎖；其餘灰
  assert.strictEqual(logic.tabLockedByPredecessor("network", none), false);
  assert.strictEqual(logic.tabLockedByPredecessor("cabinet", none), true);
  assert.strictEqual(logic.tabLockedByPredecessor("power", none), true);
  assert.strictEqual(logic.tabLockedByPredecessor("enable", none), true);
  assert.strictEqual(logic.tabPredecessorBlockReason("cabinet"), "請先連接網絡");

  var wifiOnly = logic.tabActiveFlags({
    networkLive: true,
    cabinetLive: false,
    powered: 0,
    enableActive: false
  });
  // 網絡連線成功 → 電控柜解鎖；上電／使能仍鎖
  assert.strictEqual(logic.tabLockedByPredecessor("cabinet", wifiOnly), false);
  assert.strictEqual(logic.tabLockedByPredecessor("power", wifiOnly), true);
  assert.strictEqual(logic.tabLockedByPredecessor("enable", wifiOnly), true);
  assert.strictEqual(logic.tabLockedBySuccessor("cabinet", wifiOnly), false);

  var cabLinked = logic.tabActiveFlags({
    networkLive: true,
    cabinetLive: true,
    powered: 0,
    enableActive: false
  });
  assert.strictEqual(logic.tabLockedByPredecessor("power", cabLinked), false);
  assert.strictEqual(logic.tabLockedByPredecessor("enable", cabLinked), true);

  // 已連電控柜但 Wi‑Fi 狀態讀成未連、且未上電：電控柜不可因前置鎖變灰
  var cabLinkedWifiGap = logic.tabActiveFlags({
    networkLive: false,
    cabinetLive: true,
    powered: 0,
    enableActive: false
  });
  assert.strictEqual(cabLinkedWifiGap.power, false);
  assert.strictEqual(logic.tabLockedByPredecessor("cabinet", cabLinkedWifiGap), false);
  assert.strictEqual(logic.tabLockedBySuccessor("cabinet", cabLinkedWifiGap), false);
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

function testEnableTabAllowRules() {
  assert.strictEqual(
    logic.enableTabBlockReason({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 0
    }),
    "請先上電"
  );
  assert.strictEqual(
    logic.enableTabAllowed({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 1
    }),
    true
  );
  // 已使能不鎖頂部（可開斷能確認）
  assert.strictEqual(
    logic.enableTabAllowed({
      viewLocked: false,
      linked: true,
      leftErrorView: true,
      estop: 0,
      powered: 1,
      enabled: 1
    }),
    true
  );
}

function testEnableConfirmActions() {
  var offState = logic.enableConfirmActions(0);
  assert.strictEqual(offState.primaryLabel, "使能");
  assert.strictEqual(offState.primaryAction, "on");
  assert.strictEqual(offState.leaveLabel, "離開");
  var onState = logic.enableConfirmActions(1);
  assert.strictEqual(onState.primaryLabel, "斷能");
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
  ["power_on", "power_off", "enable_robot", "disable_robot", "jog", "get_robot_state_with_write_back"].forEach(function (token) {
    assert.strictEqual(src.indexOf(token), -1, "must not mention " + token);
  });
}

function testJointPanelPhaseALock() {
  // 真機未使能：鎖
  assert.strictEqual(logic.jointPanelLocked({ linked: false, enabled: 0, fault: false }), true);
  // 未使能鎖定
  assert.strictEqual(logic.jointPanelLocked({ linked: true, enabled: 0, fault: false }), true);
  // 使能解鎖
  assert.strictEqual(logic.jointPanelLocked({ linked: true, enabled: 1, fault: false }), false);
  // 斷能重鎖
  assert.strictEqual(logic.jointPanelLocked({ linked: true, enabled: 0, fault: false }), true);
  // 這次故障不參與關節鎖
  assert.strictEqual(logic.jointPanelLocked({ linked: true, enabled: 1, fault: true }), false);
  // 遺留旗標仍固定 false；實際 jog 不經此函式
  assert.strictEqual(logic.phaseAAllowDeviceMotion(), false);
  assert.strictEqual(logic.JOINT_PANEL_NOTE_PHASE_A, "點動尚未開放（階段 A）");
  assert.strictEqual(logic.JOINT_PANEL_PHASE_A_NOTE, "點動尚未開放（階段 A）");
}

function testJointPanelNoteCopy() {
  assert.strictEqual(logic.jointPanelNote({ linked: false, enabled: 0, fault: false }), "請先使能");
  assert.strictEqual(logic.jointPanelNote({ linked: true, enabled: 0, fault: false }), "請先使能");
  // 已使能：可點動
  assert.strictEqual(logic.jointPanelNote({ linked: true, enabled: 1, fault: false }), "");
  assert.strictEqual(logic.jointPanelNote({ linked: true, enabled: 1, fault: true }), "");
  assert.strictEqual(logic.jointPanelNote({ linked: true, enabled: 0, fault: true }), "請先使能");
  assert.strictEqual(logic.JOINT_PANEL_NOTE_ENABLE_FIRST, "請先使能");
  assert.strictEqual(logic.JOINT_PANEL_NOTE_FAULT, "故障中，點動已鎖定");
  // Demo：不顯示提示
  assert.strictEqual(logic.jointPanelNote({ demoSelected: true, linked: true, enabled: 0, fault: false }), "");
  assert.strictEqual(logic.jointPanelNote({ demoSelected: true, linked: true, enabled: 1, fault: true }), "");
}

function testJointPanelDemoAlwaysUnlocked() {
  var cases = [
    { linked: false, enabled: 0, fault: false },
    { linked: true, enabled: 0, fault: false },
    { linked: true, enabled: 1, fault: false },
    { linked: true, enabled: 1, fault: true }
  ];
  cases.forEach(function (base) {
    var opts = Object.assign({ demoSelected: true }, base);
    assert.strictEqual(logic.jointPanelLocked(opts), false, JSON.stringify(opts));
    assert.strictEqual(logic.jointPanelNote(opts), "", JSON.stringify(opts));
  });
  assert.strictEqual(logic.phaseAAllowDeviceMotion(), false);
}

function testIndexHoldAllowsLiveJogJoints() {
  var src = require("fs").readFileSync(require("path").join(__dirname, "index.html"), "utf8");
  // 真機：deviceHold／deviceRelease 對 J1–J6 打 /api/jog、/api/stop
  assert.ok(src.indexOf('devicePost("/api/jog"') >= 0, "index must POST /api/jog for live jog joints");
  assert.ok(src.indexOf('devicePost("/api/stop"') >= 0, "index must POST /api/stop for live jog joints");
  assert.ok(src.indexOf("function liveJogJointAllowed(index)") >= 0, "live jog whitelist helper required");
  assert.ok(src.indexOf("index === 0 || index === 1 || index === 2 || index === 3 || index === 4 || index === 5") >= 0, "live jog allows J1-J6");
  assert.ok(src.indexOf("if (!liveJogJointAllowed(joint)) return;") >= 0, "deviceHold/Release must use live jog whitelist");
  assert.ok(src.indexOf("function jointIconsShouldLock()") >= 0, "joint lock follows demo / live enable rule");
  assert.ok(src.indexOf("if (window.isArmPickDemoNow && window.isArmPickDemoNow()) return false;") >= 0, "demo joints stay unlocked");
  assert.ok(src.indexOf("linkCheckLiveEnableKnown && linkCheckLiveEnable") >= 0, "real joints unlock only from this live enable");
  assert.ok(src.indexOf("jointIconLocked[i] = !jointIconLocked[i]") < 0, "joint lock icons are not manual toggles");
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
  testEnableTabAllowRules();
  testSuccessorLock();
  testPredecessorLock();
  testPowerConfirmActions();
  testEnableConfirmActions();
  testPowerIconAfterReply();
  testJointPanelPhaseALock();
  testJointPanelNoteCopy();
  testJointPanelDemoAlwaysUnlocked();
  testIndexHoldAllowsLiveJogJoints();
  testNoControlCommandsInModule();
  console.log("ok");
}

run();
