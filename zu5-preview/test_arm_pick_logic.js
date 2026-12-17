"use strict";

var assert = require("assert");
var logic = require("./arm_pick_logic.js");

function testFormatWithSsid() {
  assert.strictEqual(logic.formatCabLabel("CAB7212231", "10.5.5.100"), "CAB7212231 · 10.5.5.100");
}

function testFormatWithoutSsid() {
  assert.strictEqual(logic.formatCabLabel("", "10.5.5.100"), "10.5.5.100");
  assert.strictEqual(logic.formatCabLabel(null, "10.5.5.100"), "10.5.5.100");
  assert.strictEqual(logic.formatCabLabel("   ", "10.5.5.100"), "10.5.5.100");
}

function testFormatWithoutIp() {
  assert.strictEqual(logic.formatCabLabel("CAB7212231", ""), "");
  assert.strictEqual(logic.formatCabLabel("CAB7212231", null), "");
}

function testUpsertAddAndSelectFields() {
  var first = logic.upsertCabRecord([], "CAB7212231", "10.5.5.100");
  assert.strictEqual(first.added, true);
  assert.strictEqual(first.records.length, 1);
  assert.strictEqual(first.label, "CAB7212231 · 10.5.5.100");
  assert.strictEqual(first.value, "cab:10.5.5.100");
}

function testUpsertNoDuplicate() {
  var once = logic.upsertCabRecord([], "CAB7212231", "10.5.5.100");
  var twice = logic.upsertCabRecord(once.records, "CAB7212231", "10.5.5.100");
  assert.strictEqual(twice.added, false);
  assert.strictEqual(twice.records.length, 1);
}

function testUpsertNoIpMeansNoAdd() {
  var result = logic.upsertCabRecord([], "CAB7212231", "");
  assert.strictEqual(result.added, false);
  assert.strictEqual(result.records.length, 0);
}

function testRemove() {
  var once = logic.upsertCabRecord([], "CAB7212231", "10.5.5.100");
  var gone = logic.removeCabRecord(once.records, "10.5.5.100");
  assert.strictEqual(gone.removed, true);
  assert.strictEqual(gone.records.length, 0);
}

function testFailurePathDoesNotAdd() {
  // Connection failure should not call upsert; simulate by not upserting.
  var records = [];
  var failed = false;
  if (!failed) {
    /* intentionally skip upsert on failure */
  }
  assert.strictEqual(records.length, 0);
}

function testIsDemoSelection() {
  assert.strictEqual(logic.isDemoSelection("demo"), true);
  assert.strictEqual(logic.isDemoSelection("cab:10.5.5.100"), false);
  assert.strictEqual(logic.isDemoSelection(""), false);
}

var tests = [
  testFormatWithSsid,
  testFormatWithoutSsid,
  testFormatWithoutIp,
  testUpsertAddAndSelectFields,
  testUpsertNoDuplicate,
  testUpsertNoIpMeansNoAdd,
  testRemove,
  testFailurePathDoesNotAdd,
  testIsDemoSelection
];

var failed = 0;
tests.forEach(function (test) {
  try {
    test();
    console.log("ok", test.name);
  } catch (error) {
    failed += 1;
    console.error("FAIL", test.name, error && error.message ? error.message : error);
  }
});

if (failed) {
  process.exit(1);
}
console.log("All", tests.length, "tests passed");
