/* Link-check helpers for browser and Node tests. No network I/O. */
(function (root) {
  var LINK_CHECK_TITLE = "檢查連線";
  var LINK_CHECK_BUSY_TEXT = "連線檢查中 .....";
  var LINK_CHECK_TIMEOUT_MS = 5000;
  var LINK_CHECK_READONLY_PATHS = ["/api/wifi/current", "/api/state", "/api/cab-error/refresh"];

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

  var api = {
    LINK_CHECK_TITLE: LINK_CHECK_TITLE,
    LINK_CHECK_BUSY_TEXT: LINK_CHECK_BUSY_TEXT,
    LINK_CHECK_TIMEOUT_MS: LINK_CHECK_TIMEOUT_MS,
    LINK_CHECK_READONLY_PATHS: LINK_CHECK_READONLY_PATHS,
    isReadOnlyCheckPath: isReadOnlyCheckPath,
    isForbiddenCheckPath: isForbiddenCheckPath,
    failureClearsIconState: failureClearsIconState,
    busyStatusVisible: busyStatusVisible,
    buttonDisabledWhileBusy: buttonDisabledWhileBusy
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.LinkCheckLogic = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
