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

  // 變色狀態旗標。使能僅在已上電時算 active（未上電時不鎖電控柜／網絡）。
  function tabActiveFlags(state) {
    var s = state || {};
    var powered = isOnFlag(s.powered);
    return {
      network: Boolean(s.networkLive),
      cabinet: Boolean(s.cabinetLive),
      power: powered,
      enable: powered && isOnFlag(s.enableActive)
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

  // 前一步尚未完成 → 本 icon 鎖定（default 灰；網絡無前置）。
  // 網絡連線成功 → 電控柜解鎖；電控柜連線 → 上電解鎖；上電 → 使能解鎖。
  // 例外：電控柜已連線（cabinetLive）時，即使 Wi‑Fi 狀態短暫讀成未連，也不鎖電控柜
  // （否則「未上電但已連柜」會被誤鎖成灰，點不到錯誤訊息／中斷）。
  function tabLockedByPredecessor(tabId, flags) {
    var idx = TAB_ORDER.indexOf(tabId);
    if (idx <= 0) return false;
    var f = flags || {};
    if (f[TAB_ORDER[idx - 1]]) return false;
    if (tabId === "cabinet" && f.cabinet) return false;
    return true;
  }

  function tabPredecessorBlockReason(tabId) {
    if (tabId === "cabinet") return "請先連接網絡";
    if (tabId === "power") return "尚未連接電控柜";
    if (tabId === "enable") return "請先上電";
    return "";
  }

  // 使能鈕 allow：須已上電；已使能不鎖（可進斷能確認畫面）。
  function enableTabBlockReason(opts) {
    var state = opts || {};
    var base = powerTabBlockReason(state);
    if (base) return base;
    if (!isOnFlag(state.powered)) return "請先上電";
    return "";
  }

  function enableTabAllowed(opts) {
    return enableTabBlockReason(opts) === "";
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

  function enableConfirmActions(enabled) {
    var on = isOnFlag(enabled);
    return {
      primaryLabel: on ? "斷能" : "使能",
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

  function enableIconAfterReply(opts) {
    var o = opts || {};
    var prev = isOnFlag(o.previousEnabled);
    if (String(o.errorCode) !== "0") return prev;
    if (o.action === "on") return true;
    if (o.action === "off") return false;
    return prev;
  }

  // 面板鎖定：demoSelected → 不鎖；已連真機 → 須已使能且非 fault。
  // 真機可動軸限制在前端 deviceHold／bridge 白名單（僅 J5／J6），不在此函式。
  function jointPanelLocked(opts) {
    var o = opts || {};
    if (o.demoSelected) return false;
    if (!o.linked) return false;
    if (o.fault) return true;
    if (!isOnFlag(o.enabled)) return true;
    return false;
  }

  // 遺留 API：歷史「階段 A 一律不送運動」旗標。index.html 的 deviceHold 未呼叫此函式；
  // 實際是否送運動由 J5／J6 白名單決定。保留 export 供相容，固定回 false。
  function phaseAAllowDeviceMotion() {
    return false;
  }

  var JOINT_PANEL_NOTE_ENABLE_FIRST = "請先使能";
  // 遺留文案常數（jointPanelNote 已不再回傳）；保留 export 相容。
  var JOINT_PANEL_NOTE_PHASE_A = "點動尚未開放（階段 A）";
  var JOINT_PANEL_NOTE_FAULT = "故障中，點動已鎖定";
  // 相容舊常數名
  var JOINT_PANEL_PHASE_A_NOTE = JOINT_PANEL_NOTE_PHASE_A;

  // 回傳提示文案；Demo／未連線／已使能可點動 → ""（呼叫端隱藏）。
  function jointPanelNote(opts) {
    var o = opts || {};
    if (o.demoSelected) return "";
    if (!o.linked) return "";
    if (o.fault) return JOINT_PANEL_NOTE_FAULT;
    if (!isOnFlag(o.enabled)) return JOINT_PANEL_NOTE_ENABLE_FIRST;
    // 已使能：J5／J6 可點動，不再顯示「階段 A 尚未開放」。
    return "";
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
    enableTabBlockReason: enableTabBlockReason,
    enableTabAllowed: enableTabAllowed,
    tabActiveFlags: tabActiveFlags,
    tabLockedBySuccessor: tabLockedBySuccessor,
    tabLockedByPredecessor: tabLockedByPredecessor,
    tabPredecessorBlockReason: tabPredecessorBlockReason,
    powerConfirmActions: powerConfirmActions,
    enableConfirmActions: enableConfirmActions,
    powerIconPoweredAfterReply: powerIconPoweredAfterReply,
    enableIconAfterReply: enableIconAfterReply,
    jointPanelLocked: jointPanelLocked,
    jointPanelNote: jointPanelNote,
    phaseAAllowDeviceMotion: phaseAAllowDeviceMotion,
    JOINT_PANEL_NOTE_ENABLE_FIRST: JOINT_PANEL_NOTE_ENABLE_FIRST,
    JOINT_PANEL_NOTE_PHASE_A: JOINT_PANEL_NOTE_PHASE_A,
    JOINT_PANEL_NOTE_FAULT: JOINT_PANEL_NOTE_FAULT,
    JOINT_PANEL_PHASE_A_NOTE: JOINT_PANEL_PHASE_A_NOTE,
    buildErrorCards: buildErrorCards,
    msgNonEmpty: msgNonEmpty
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.CabErrorLogic = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
