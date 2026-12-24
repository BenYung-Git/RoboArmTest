/* Flow helpers for browser and Node tests. No network I/O. */
(function (root) {
  var FLOW_NAME_MAX = 20;
  var FLOW_RESERVED_NAMES = ["空白項目", "標準示範"];
  var FLOW_SPEED_MIN = 1;
  var FLOW_SPEED_MAX = 15;
  var FLOW_SPEED_DEFAULT = 5;
  var FLOW_ACCEL = 30;

  function normalizeFlowName(name) {
    return String(name || "").replace(/^\s+|\s+$/g, "");
  }

  function flowNameLength(name) {
    return Array.from(normalizeFlowName(name)).length;
  }

  function flowNameError(name, existingNames) {
    var text = normalizeFlowName(name);
    if (!text) return "流程名稱不可空白";
    if (flowNameLength(text) > FLOW_NAME_MAX) return "流程名稱最多 20 字";
    var taken = FLOW_RESERVED_NAMES.slice();
    (existingNames || []).forEach(function (item) {
      taken.push(normalizeFlowName(item));
    });
    if (taken.indexOf(text) >= 0) return "流程名稱不能重覆";
    return "";
  }

  function clampFlowSpeed(value) {
    var speed = Math.round(Number(value));
    if (!isFinite(speed)) speed = FLOW_SPEED_DEFAULT;
    if (speed < FLOW_SPEED_MIN) speed = FLOW_SPEED_MIN;
    if (speed > FLOW_SPEED_MAX) speed = FLOW_SPEED_MAX;
    return speed;
  }

  function flowSpeedButtons(speed) {
    var value = clampFlowSpeed(speed);
    return {
      speed: value,
      downDisabled: value <= FLOW_SPEED_MIN,
      upDisabled: value >= FLOW_SPEED_MAX
    };
  }

  function flowActionsDisabled(selectedValue) {
    var value = String(selectedValue || "");
    return !value || value === "standard-demo";
  }

  function flowPauseControl(paused) {
    if (paused) {
      return { title: "繼續", label: "▶", paused: true };
    }
    return { title: "暫停", label: "⏸", paused: false };
  }

  function flowPreviewSeconds(fromJoints, toJoints, speed) {
    var rate = clampFlowSpeed(speed);
    var maxDelta = 0;
    for (var i = 0; i < 6; i += 1) {
      var delta = Math.abs(Number(toJoints[i]) - Number(fromJoints[i]));
      if (delta > maxDelta) maxDelta = delta;
    }
    return maxDelta / rate;
  }

  function screenJointReadings(values) {
    return (values || []).slice(0, 6).map(function (value) {
      return Math.round(Number(value) * 10) / 10;
    });
  }

  var api = {
    FLOW_NAME_MAX: FLOW_NAME_MAX,
    FLOW_RESERVED_NAMES: FLOW_RESERVED_NAMES,
    FLOW_SPEED_MIN: FLOW_SPEED_MIN,
    FLOW_SPEED_MAX: FLOW_SPEED_MAX,
    FLOW_SPEED_DEFAULT: FLOW_SPEED_DEFAULT,
    FLOW_ACCEL: FLOW_ACCEL,
    normalizeFlowName: normalizeFlowName,
    flowNameError: flowNameError,
    clampFlowSpeed: clampFlowSpeed,
    flowSpeedButtons: flowSpeedButtons,
    flowActionsDisabled: flowActionsDisabled,
    flowPauseControl: flowPauseControl,
    flowPreviewSeconds: flowPreviewSeconds,
    screenJointReadings: screenJointReadings
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.FlowLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
