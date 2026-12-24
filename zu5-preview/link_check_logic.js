/* Link-check helpers for browser and Node tests. No network I/O. */
(function (root) {
  var LINK_CHECK_TITLE = "檢查連線";
  var LINK_CHECK_BUSY_TEXT = "連線檢查中 .....";
  var LINK_CHECK_TIMEOUT_MS = 12000;
  var LINK_CHECK_UNKNOWN_TEXT = "未知";
  var LINK_CHECK_READONLY_PATHS = [
    "/api/wifi/current",
    "/api/state",
    "/api/cab-error/refresh",
    "/api/link-icon-state",
    "/api/link-check"
  ];

  function isReadOnlyCheckPath(path) {
    var p = String(path || "").split("?")[0];
    return LINK_CHECK_READONLY_PATHS.indexOf(p) >= 0;
  }

  function isForbiddenCheckPath(path) {
    var p = String(path || "").split("?")[0];
    var ban = [
      "/api/power",
      "/api/enable",
      "/api/disable",
      "/api/jog",
      "/api/stop",
      "/api/connect",
      "/api/disconnect",
      "/api/cab-error/ack",
      "/api/wifi/connect",
      "/api/wifi/disconnect"
    ];
    return ban.indexOf(p) >= 0;
  }

  // 檢查失敗時應清空四 icon 狀態（不保留舊值）。
  function failureClearsIconState() {
    return true;
  }

  function busyStatusVisible(busy) {
    return Boolean(busy);
  }

  function buttonDisabledWhileBusy(busy) {
    return Boolean(busy);
  }

  var LINK_CHECK_STEPS = ["network", "cabinet", "power", "enable"];

  function isOnFlag(value) {
    return value === 1 || value === true || String(value) === "1";
  }

  // 階段一：依序判斷每一步是否成功，以及停在哪一個 step。
  function judgeLinkCheck(opts) {
    var o = opts || {};
    var networkOk = Boolean(o.networkOk);
    var cabinetConnected = Boolean(o.cabinetConnected);
    var cabinetError = Boolean(o.cabinetError);
    var cabinetOk = networkOk && cabinetConnected && !cabinetError;
    var powerOk = cabinetOk && isOnFlag(o.powered);
    var enableOk = powerOk && isOnFlag(o.enabled);
    var stoppedAt = "enable";
    var stoppedOk = true;
    if (!networkOk) {
      stoppedAt = "network";
      stoppedOk = false;
    } else if (!cabinetOk) {
      stoppedAt = "cabinet";
      stoppedOk = false;
    } else if (!powerOk) {
      stoppedAt = "power";
      stoppedOk = false;
    } else if (!enableOk) {
      stoppedAt = "enable";
      stoppedOk = false;
    }
    return {
      stoppedAt: stoppedAt,
      stoppedOk: stoppedOk,
      cabinetConnected: cabinetConnected,
      cabinetError: networkOk && cabinetConnected && cabinetError,
      network: {
        ok: networkOk,
        live: networkOk,
        locked: Boolean(cabinetOk || powerOk || enableOk)
      },
      cabinet: {
        ok: cabinetOk,
        live: cabinetOk,
        locked: !networkOk || powerOk || enableOk
      },
      power: {
        ok: powerOk,
        live: powerOk,
        locked: !cabinetOk || enableOk
      },
      enable: {
        ok: enableOk,
        live: enableOk,
        locked: !powerOk
      }
    };
  }

  // 階段二之後：網絡成功、電控柜已連線（含有 error）、且目前是 Default 才新增左邊 item。
  function shouldAddArmPickItem(opts) {
    var o = opts || {};
    return Boolean(o.networkOk) && Boolean(o.cabinetConnected) && Boolean(o.demoSelected);
  }

  function flagsDiffer(baseline, saved) {
    var a = baseline || {};
    var b = saved || {};
    return ["network", "cabinet", "power", "enable"].some(function (key) {
      return Boolean(a[key]) !== Boolean(b[key]);
    });
  }

  function identityDiffer(baseline, live) {
    var a = baseline || {};
    var b = live || {};
    if (a.wifi_name && b.wifi_name && String(a.wifi_name) !== String(b.wifi_name)) return true;
    if (a.cabinet_ip && b.cabinet_ip && String(a.cabinet_ip) !== String(b.cabinet_ip)) return true;
    return false;
  }

  // 真機關節：只看已使能。讀不到或未使能都鎖。Demo 不走這條。
  function realJointsUnlocked(opts) {
    var o = opts || {};
    if (o.demoSelected) return true;
    return Boolean(o.enableKnown) && isOnFlag(o.enabled);
  }

  var api = {
    LINK_CHECK_TITLE: LINK_CHECK_TITLE,
    LINK_CHECK_BUSY_TEXT: LINK_CHECK_BUSY_TEXT,
    LINK_CHECK_TIMEOUT_MS: LINK_CHECK_TIMEOUT_MS,
    LINK_CHECK_UNKNOWN_TEXT: LINK_CHECK_UNKNOWN_TEXT,
    LINK_CHECK_READONLY_PATHS: LINK_CHECK_READONLY_PATHS,
    LINK_CHECK_STEPS: LINK_CHECK_STEPS,
    isReadOnlyCheckPath: isReadOnlyCheckPath,
    isForbiddenCheckPath: isForbiddenCheckPath,
    failureClearsIconState: failureClearsIconState,
    busyStatusVisible: busyStatusVisible,
    buttonDisabledWhileBusy: buttonDisabledWhileBusy,
    judgeLinkCheck: judgeLinkCheck,
    shouldAddArmPickItem: shouldAddArmPickItem,
    flagsDiffer: flagsDiffer,
    identityDiffer: identityDiffer,
    realJointsUnlocked: realJointsUnlocked
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.LinkCheckLogic = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
