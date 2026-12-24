"use strict";

var assert = require("assert");
var fs = require("fs");
var path = require("path");

var src = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");

function sliceBetween(startMarker, endMarker) {
  var start = src.indexOf(startMarker);
  assert.ok(start >= 0, "missing " + startMarker);
  var end = src.indexOf(endMarker, start + startMarker.length);
  assert.ok(end > start, "missing end after " + startMarker);
  return src.slice(start, end);
}

function testDeviceReleaseReadsStateOnceOutsideQueue() {
  var block = sliceBetween("window.deviceRelease = function () {", "function forceDeviceJogStop()");
  var stopAt = block.indexOf('"/api/stop"');
  var enqueueAt = block.indexOf("deviceEnqueue(");
  var stateAt = block.indexOf('"/api/state"');
  assert.ok(stopAt >= 0, "deviceRelease must POST /api/stop");
  assert.ok(enqueueAt >= 0, "deviceRelease must keep /api/stop on deviceEnqueue");
  assert.ok(stateAt > stopAt, "/api/state must come after /api/stop");
  assert.strictEqual(block.split('"/api/state"').length - 1, 1, "deviceRelease must read /api/state once");
  var enqueueBlock = block.slice(enqueueAt, stateAt);
  assert.ok(enqueueBlock.indexOf('"/api/stop"') >= 0);
  assert.ok(enqueueBlock.indexOf('"/api/state"') < 0, "/api/state must stay outside deviceEnqueue");
  assert.ok(block.indexOf("deviceJogJoint >= 0") >= 0);
  assert.ok(block.indexOf("applyDeviceJointsDisplayOnly") >= 0);
  assert.ok(block.indexOf("fetchJsonWithTimeout") < 0);
  assert.ok(block.indexOf("setTimeout") < 0);
  assert.ok(block.indexOf("setInterval") < 0);
}

function testDisplayOnlyDoesNotStopOrRecolor() {
  var block = sliceBetween(
    "window.applyDeviceJointsDisplayOnly = (degrees) => {",
    "let demoIndex = 0;"
  );
  [
    "stopJog",
    "paintDevice",
    "applyDeviceJoints(",
    "showJointStl",
    "hideJointStl",
    "releaseJoint"
  ].forEach(function (name) {
    assert.ok(block.indexOf(name) < 0, "applyDeviceJointsDisplayOnly must not contain " + name);
  });
}

function testHoldColorPathUnchanged() {
  var begin = sliceBetween("function beginJog(index, direction, event) {", "function jogAngles(dt) {");
  var stop = sliceBetween("function stopJog(fromHoldTimeout) {", "window.stopJog = stopJog;");
  assert.ok(begin.indexOf("showJointStl") >= 0);
  assert.ok(stop.indexOf("releaseJoint") >= 0);
}

function testNoSetInterval() {
  assert.strictEqual(src.indexOf("setInterval"), -1, "index.html must not contain setInterval");
}

testDeviceReleaseReadsStateOnceOutsideQueue();
testDisplayOnlyDoesNotStopOrRecolor();
testHoldColorPathUnchanged();
testNoSetInterval();
console.log("ok");
