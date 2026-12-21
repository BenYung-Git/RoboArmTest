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

function testDeviceReleasePaintsJointsAfterSuccessfulStop() {
  var block = sliceBetween("window.deviceRelease = function () {", "function forceDeviceJogStop()");
  var stopAt = block.indexOf('"/api/stop"');
  var paintAt = block.indexOf("applyDeviceJointsDisplayOnly");
  assert.ok(stopAt >= 0, "deviceRelease must POST /api/stop");
  assert.ok(block.indexOf("deviceEnqueue(") >= 0, "deviceRelease must keep /api/stop on deviceEnqueue");
  assert.ok(paintAt > stopAt, "joint display must come after /api/stop");
  assert.ok(block.indexOf("deviceEnabled") >= 0, "joint display must require enabled");
  assert.ok(block.indexOf("armPickReplyFailed") >= 0, "failed stop must stay on the existing error path");
  assert.ok(block.indexOf('"/api/state"') < 0, "deviceRelease must use the stop reply joints");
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
  assert.ok(block.indexOf("robotAngles = degrees.slice(0, 6)") >= 0);
  assert.ok(block.indexOf("isArmPickDemoNow") >= 0);
  assert.ok(block.indexOf("applyAngles()") >= 0);
  assert.ok(block.indexOf("paintReadout(measurePose())") >= 0);
}

function testNoSetInterval() {
  assert.strictEqual(src.indexOf("setInterval"), -1, "index.html must not contain setInterval");
}

testDeviceReleasePaintsJointsAfterSuccessfulStop();
testDisplayOnlyDoesNotStopOrRecolor();
testNoSetInterval();
console.log("ok");
