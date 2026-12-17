/* Shared arm-pick helpers for browser and Node tests. No network I/O. */
(function (root) {
  function formatCabLabel(ssid, ip) {
    var cleanIp = String(ip == null ? "" : ip).trim();
    var cleanSsid = String(ssid == null ? "" : ssid).trim();
    if (!cleanIp) return "";
    if (!cleanSsid) return cleanIp;
    return cleanSsid + " · " + cleanIp;
  }

  function optionValueForIp(ip) {
    return "cab:" + String(ip == null ? "" : ip).trim();
  }

  function upsertCabRecord(records, ssid, ip) {
    var list = Array.isArray(records) ? records.slice() : [];
    var cleanIp = String(ip == null ? "" : ip).trim();
    if (!cleanIp) return { records: list, added: false, label: "" };
    var value = optionValueForIp(cleanIp);
    var label = formatCabLabel(ssid, cleanIp);
    var index = list.findIndex(function (item) {
      return item && item.value === value;
    });
    if (index >= 0) {
      list[index] = { value: value, label: label, ip: cleanIp, ssid: String(ssid == null ? "" : ssid).trim() };
      return { records: list, added: false, label: label, value: value };
    }
    list.push({ value: value, label: label, ip: cleanIp, ssid: String(ssid == null ? "" : ssid).trim() });
    return { records: list, added: true, label: label, value: value };
  }

  function removeCabRecord(records, ip) {
    var list = Array.isArray(records) ? records.slice() : [];
    var value = optionValueForIp(ip);
    var next = list.filter(function (item) {
      return !(item && item.value === value);
    });
    return { records: next, removed: next.length !== list.length };
  }

  function isDemoSelection(value) {
    return String(value == null ? "" : value) === "demo";
  }

  var api = {
    formatCabLabel: formatCabLabel,
    optionValueForIp: optionValueForIp,
    upsertCabRecord: upsertCabRecord,
    removeCabRecord: removeCabRecord,
    isDemoSelection: isDemoSelection
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  root.ArmPickLogic = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
