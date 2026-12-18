"use strict";

var assert = require("assert");
var fs = require("fs");
var path = require("path");
var logic = require("./link_check_logic.js");

function testHoverTitle() {
  assert.strictEqual(logic.LINK_CHECK_TITLE, "檢查連線");
}

function testBusyText() {
  assert.strictEqual(logic.LINK_CHECK_BUSY_TEXT, "連線檢查中 .....");
  assert.strictEqual(logic.busyStatusVisible(true), true);
  assert.strictEqual(logic.busyStatusVisible(false), false);
  assert.strictEqual(logic.buttonDisabledWhileBusy(true), true);
  assert.strictEqual(logic.buttonDisabledWhileBusy(false), false);
}

function testTimeoutBound() {
  assert.ok(logic.LINK_CHECK_TIMEOUT_MS > 0);
  assert.ok(logic.LINK_CHECK_TIMEOUT_MS <= 15000);
}

function testReadOnlyPathsOnly() {
  logic.LINK_CHECK_READONLY_PATHS.forEach(function (p) {
    assert.strictEqual(logic.isReadOnlyCheckPath(p), true);
    assert.strictEqual(logic.isForbiddenCheckPath(p), false);
  });
  [
    "/api/power",
    "/api/enable",
    "/api/disable",
    "/api/jog",
    "/api/stop",
    "/api/connect",
    "/api/disconnect",
    "/api/cab-error/ack"
  ].forEach(function (p) {
    assert.strictEqual(logic.isForbiddenCheckPath(p), true);
    assert.strictEqual(logic.isReadOnlyCheckPath(p), false);
  });
}

function testFailureClearsIcons() {
  assert.strictEqual(logic.failureClearsIconState(), true);
}

function testIndexWiring() {
  var src = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
  assert.ok(src.indexOf('id="linkCheckBtn"') >= 0);
  assert.ok(src.indexOf('title="檢查連線"') >= 0);
  assert.ok(src.indexOf("連線檢查中 .....") >= 0);
  assert.ok(src.indexOf("link_check_logic.js") >= 0);
  assert.ok(src.indexOf("runLinkCheck") >= 0 || src.indexOf("linkCheck") >= 0);
  // 檢查流程不得呼叫運動／上電等寫入 API
  var start = src.indexOf("function runLinkCheck");
  var end = src.indexOf("if (linkCheckBtn)", start);
  var checkBlock = src.slice(start, end > start ? end : start + 8000);
  assert.ok(checkBlock.indexOf("/api/power") < 0);
  assert.ok(checkBlock.indexOf("/api/enable") < 0);
  assert.ok(checkBlock.indexOf("/api/jog") < 0);
  assert.ok(checkBlock.indexOf("/api/wifi/current") >= 0);
  assert.ok(checkBlock.indexOf("/api/state") >= 0);
  assert.ok(src.indexOf("setInterval(syncWifiCurrent, 4000)") >= 0);
  assert.ok(src.indexOf("runLinkCheck();") >= 0);
  assert.ok(src.indexOf("if (linkCheckLastJudge) linkCheckApplyJudgeLocks(linkCheckLastJudge)") >= 0);
}

function testJudgeStopsInOrder() {
  var networkDown = logic.judgeLinkCheck({
    networkOk: false,
    cabinetConnected: true,
    cabinetError: false,
    powered: 1,
    enabled: 1
  });
  assert.strictEqual(networkDown.stoppedAt, "network");
  assert.strictEqual(networkDown.cabinet.locked, true);
  assert.strictEqual(networkDown.power.locked, true);
  assert.strictEqual(networkDown.enable.locked, true);

  var cabinetDown = logic.judgeLinkCheck({
    networkOk: true,
    cabinetConnected: false,
    powered: 0,
    enabled: 0
  });
  assert.strictEqual(cabinetDown.stoppedAt, "cabinet");
  assert.strictEqual(cabinetDown.network.live, true);
  assert.strictEqual(cabinetDown.cabinet.locked, false);
  assert.strictEqual(cabinetDown.power.locked, true);
  assert.strictEqual(cabinetDown.enable.locked, true);

  var cabinetError = logic.judgeLinkCheck({
    networkOk: true,
    cabinetConnected: true,
    cabinetError: true,
    powered: 0,
    enabled: 0
  });
  assert.strictEqual(cabinetError.stoppedAt, "cabinet");
  assert.strictEqual(cabinetError.cabinet.live, false);
  assert.strictEqual(cabinetError.cabinet.locked, false);
  assert.strictEqual(cabinetError.power.locked, true);

  var powerOff = logic.judgeLinkCheck({
    networkOk: true,
    cabinetConnected: true,
    cabinetError: false,
    powered: 0,
    enabled: 0
  });
  assert.strictEqual(powerOff.stoppedAt, "power");
  assert.strictEqual(powerOff.power.locked, false);
  assert.strictEqual(powerOff.power.live, false);
  assert.strictEqual(powerOff.enable.locked, true);

  var enableOff = logic.judgeLinkCheck({
    networkOk: true,
    cabinetConnected: true,
    cabinetError: false,
    powered: 1,
    enabled: 0
  });
  assert.strictEqual(enableOff.stoppedAt, "enable");
  assert.strictEqual(enableOff.power.live, true);
  assert.strictEqual(enableOff.enable.locked, false);
  assert.strictEqual(enableOff.enable.live, false);

  var allOn = logic.judgeLinkCheck({
    networkOk: true,
    cabinetConnected: true,
    cabinetError: false,
    powered: 1,
    enabled: 1
  });
  assert.strictEqual(allOn.stoppedAt, "enable");
  assert.strictEqual(allOn.stoppedOk, true);
  assert.strictEqual(allOn.enable.live, true);
}

function applyLinkCheckFlagsLikeIndex(state) {
  var deviceLinked = Boolean(state && state.connected);
  var deviceFault = Boolean(state && state.fault);
  var deviceEnabled = state && (state.enabled === 1 || state.enabled === true || String(state.enabled) === "1");
  if (!deviceLinked) deviceEnabled = false;
  return {
    linked: deviceLinked,
    fault: deviceFault,
    enabled: Boolean(deviceEnabled)
  };
}

function testLinkCheckSyncsEnableForRealItemJointLock() {
  var cab = require("./cab_error_logic.js");
  var src = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
  var flagStart = src.indexOf("function linkCheckApplyReadFlags");
  var flagEnd = src.indexOf("function linkCheckJudgeFromReplies", flagStart);
  var flagBlock = src.slice(flagStart, flagEnd > flagStart ? flagEnd : flagStart + 2000);
  assert.ok(flagBlock.indexOf("deviceEnabled = isEnabledFlag(state && state.enabled)") >= 0);
  assert.ok(flagBlock.indexOf("deviceFault = Boolean(state && state.fault)") >= 0);
  assert.ok(flagBlock.indexOf("if (!deviceLinked)") >= 0);
  assert.ok(flagBlock.indexOf("deviceEnabled = false") >= 0);

  var checkStart = src.indexOf("function runLinkCheck");
  var checkEnd = src.indexOf("if (linkCheckBtn)", checkStart);
  var checkBlock = src.slice(checkStart, checkEnd > checkStart ? checkEnd : checkStart + 4000);
  var applyAt = checkBlock.indexOf("linkCheckApplyReadFlags(wifiBody, state)");
  var paintAt = checkBlock.indexOf("applyJointReadOnly()", applyAt);
  assert.ok(applyAt >= 0);
  assert.ok(paintAt > applyAt);
  assert.ok(src.indexOf("window.paintJointEnds = paintJointEnds") >= 0);
  assert.ok(src.indexOf("window.liveJogJointAllowed = liveJogJointAllowed") >= 0);

  var enabled = applyLinkCheckFlagsLikeIndex({
    connected: true,
    enabled: true,
    fault: false
  });
  assert.strictEqual(cab.jointPanelLocked({
    demoSelected: false,
    linked: enabled.linked,
    enabled: enabled.enabled,
    fault: enabled.fault
  }), false);

  var disabled = applyLinkCheckFlagsLikeIndex({
    connected: true,
    enabled: 0,
    fault: false
  });
  assert.strictEqual(cab.jointPanelLocked({
    demoSelected: false,
    linked: disabled.linked,
    enabled: disabled.enabled,
    fault: disabled.fault
  }), true);

  var faulted = applyLinkCheckFlagsLikeIndex({
    connected: true,
    enabled: true,
    fault: true
  });
  assert.strictEqual(cab.jointPanelLocked({
    demoSelected: false,
    linked: faulted.linked,
    enabled: faulted.enabled,
    fault: faulted.fault
  }), true);

  var disconnected = applyLinkCheckFlagsLikeIndex({
    connected: false,
    enabled: true,
    fault: false
  });
  assert.strictEqual(disconnected.enabled, false);
}

function testAddArmPickOnlyDefaultAndLinked() {
  assert.strictEqual(logic.shouldAddArmPickItem({
    networkOk: true,
    cabinetConnected: true,
    demoSelected: true
  }), true);
  assert.strictEqual(logic.shouldAddArmPickItem({
    networkOk: true,
    cabinetConnected: true,
    cabinetError: true,
    demoSelected: true
  }), true);
  assert.strictEqual(logic.shouldAddArmPickItem({
    networkOk: false,
    cabinetConnected: true,
    demoSelected: true
  }), false);
  assert.strictEqual(logic.shouldAddArmPickItem({
    networkOk: true,
    cabinetConnected: false,
    demoSelected: true
  }), false);
  assert.strictEqual(logic.shouldAddArmPickItem({
    networkOk: true,
    cabinetConnected: true,
    demoSelected: false
  }), false);
}

function run() {
  testHoverTitle();
  testBusyText();
  testTimeoutBound();
  testReadOnlyPathsOnly();
  testFailureClearsIcons();
  testIndexWiring();
  testJudgeStopsInOrder();
  testLinkCheckSyncsEnableForRealItemJointLock();
  testAddArmPickOnlyDefaultAndLinked();
  console.log("ok");
}

run();
