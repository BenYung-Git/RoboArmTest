/* Shared cabinet error-view helpers for browser and Node tests. No network I/O. */
(function (root) {
  var TAB_ORDER = ["network", "cabinet", "power", "enable"];

  function msgNonEmpty(errorMsg) {
    if (errorMsg == null) return false;
    if (Array.isArray(errorMsg)) return errorMsg.length > 0;
    return String(errorMsg) !== "";
  }

  function isOnFlag(value) {
    return value === 1 || value === true || String(value) === "1";
  }

  // 之後電源（上電）與使能 API 的後端必須用同一條件再檢查一次，不能只靠前端。
  function hasError(item) {
    var code = item && item.errorCode != null ? String(item.errorCode) : "";
    if (code !== "" && code !== "0") return true;
    if (msgNonEmpty(item && item.errorMsg)) return true;
    if (item && String(item.errorSource || "") === "local") return true;
    return false;
  }

  function leaveButtonEnabled(item) {
    return !hasError(item);
  }

  function powerEnableIconsLocked(errorViewOpen) {
    return Boolean(errorViewOpen);
  }

  // 上電鈕 allow：畫面流程 + 安全條件。已上電不鎖（可進斷電確認畫面）。
  // leftErrorView：按「離開」且當時無錯誤後為 true。
  function powerTabBlockReason(opts) {
    var state = opts || {};
    if (state.viewLocked) return "請先離開錯誤訊息畫面";
    if (!state.linked) return "尚未連接電控柜";
    if (!state.leftErrorView) return "請先離開錯誤訊息畫面";
    var estop = state.estop;
    if (estop !== null && estop !== undefined && estop !== 0 && estop !== false && String(estop) !== "0") {
      return "急停中";
    }
    return "";
  }

  function powerTabAllowed(opts) {
    return powerTabBlockReason(opts) === "";
  }

  // 變色狀態旗標（使能由呼叫端傳入；目前恒 false）。
  function tabActiveFlags(state) {
    var s = state || {};
    return {
      network: Boolean(s.networkLive),
      cabinet: Boolean(s.cabinetLive),
      power: isOnFlag(s.powered),
      enable: Boolean(s.enableActive)
    };
  }

  // 後面任一 icon 變色 → 本 icon 鎖定。
  function tabLockedBySuccessor(tabId, flags) {
    var idx = TAB_ORDER.indexOf(tabId);
    if (idx < 0) return false;
    var f = flags || {};
    for (var i = idx + 1; i < TAB_ORDER.length; i += 1) {
      if (f[TAB_ORDER[i]]) return true;
    }
    return false;
  }

  // 底欄主按鈕文案／action（不出現控制器 cmd 字串）。
  function powerConfirmActions(powered) {
    var on = isOnFlag(powered);
    return {
      primaryLabel: on ? "斷電" : "上電",
      primaryAction: on ? "off" : "on",
      leaveLabel: "離開"
    };
  }

  // 圖示是否變色：僅 errorCode === "0" 時依 action 更新；否則維持 previous。
  function powerIconPoweredAfterReply(opts) {
    var o = opts || {};
    var prev = isOnFlag(o.previousPowered);
    if (String(o.errorCode) !== "0") return prev;
    if (o.action === "on") return true;
    if (o.action === "off") return false;
    return prev;
  }

  function buildErrorCards(item) {
    if (!hasError(item)) {
      return {
        hasError: false,
        count: 0,
        cards: [
          {
            kind: "ok",
            index: 1,
            source: "",
            errorCode: "0",
            errorMsg: "",
            title: "無錯誤（errorCode: 0）"
          }
        ]
      };
    }
    var source = item && item.errorSource != null ? String(item.errorSource) : "";
    var code = item && item.errorCode != null ? String(item.errorCode) : "";
    var msg = item ? item.errorMsg : "";
    var cards = [];
    if (Array.isArray(msg)) {
      if (msg.length === 0) {
        cards.push({
          kind: "err",
          index: 1,
          source: source,
          errorCode: code,
          errorMsg: "",
          title: ""
        });
      } else {
        msg.forEach(function (entry, index) {
          cards.push({
            kind: "err",
            index: index + 1,
            source: source,
            errorCode: code,
            errorMsg: entry == null ? "" : String(entry),
            title: ""
          });
        });
      }
    } else {
      cards.push({
        kind: "err",
        index: 1,
        source: source,
        errorCode: code,
        errorMsg: msg == null ? "" : String(msg),
        title: ""
      });
    }
    return { hasError: true, count: cards.length, cards: cards };
  }

  var api = {
    TAB_ORDER: TAB_ORDER,
    hasError: hasError,
    leaveButtonEnabled: leaveButtonEnabled,
    powerEnableIconsLocked: powerEnableIconsLocked,
    powerTabBlockReason: powerTabBlockReason,
    powerTabAllowed: powerTabAllowed,
    tabActiveFlags: tabActiveFlags,
    tabLockedBySuccessor: tabLockedBySuccessor,
    powerConfirmActions: powerConfirmActions,
    powerIconPoweredAfterReply: powerIconPoweredAfterReply,
    buildErrorCards: buildErrorCards,
    msgNonEmpty: msgNonEmpty
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.CabErrorLogic = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
