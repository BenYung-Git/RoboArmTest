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
  var checkBlock = src.slice(src.indexOf("function runLinkCheck"), src.indexOf("function runLinkCheck") + 2500);
  assert.ok(checkBlock.indexOf("/api/power") < 0);
  assert.ok(checkBlock.indexOf("/api/enable") < 0);
  assert.ok(checkBlock.indexOf("/api/jog") < 0);
  assert.ok(checkBlock.indexOf("/api/wifi/current") >= 0);
  assert.ok(checkBlock.indexOf("/api/state") >= 0);
}

function run() {
  testHoverTitle();
  testBusyText();
  testTimeoutBound();
  testReadOnlyPathsOnly();
  testFailureClearsIcons();
  testIndexWiring();
  console.log("ok");
}

run();
