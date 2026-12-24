"""本機聯接服務。只聽 127.0.0.1:8766，由 Device 面板呼叫。"""
import ctypes
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from xml.sax.saxutils import escape

HOST = "127.0.0.1"
PORT = 8766
COMMAND_PORT = 10001
STATUS_PORT = 10000
JOG_SPEED = 10
# First unlock of J1–J4: lowest jog speed. J5/J6 keep JOG_SPEED.
JOG_SPEED_MIN = 1
# Live jog: all six joints. J2/J3 unlocked after J1 and J4–J6 passed.
JOG_ALLOWED_JOINTS = (0, 1, 2, 3, 4, 5)
# Match index.html JOINTS lower/upper, converted to degrees.
J1_MIN_DEG = -359.8
J1_MAX_DEG = 359.8
J2_MIN_DEG = -84.8
J2_MAX_DEG = 264.7
J3_MIN_DEG = -174.8
J3_MAX_DEG = 174.8
J4_MIN_DEG = -84.8
J4_MAX_DEG = 264.7
J5_MIN_DEG = -359.8
J5_MAX_DEG = 359.8
J6_MIN_DEG = -359.8
J6_MAX_DEG = 359.8
JOG_MAX_HOLD_SEC = 20
JOG_HEARTBEAT_TIMEOUT_SEC = 2.0
JOG_HOLD_GRACE_SEC = 2.0
JOG_LIMIT_EPS_DEG = 0.05
# TCP 10001 JSON power_on (1.5.13 doc basis: 未確認). Success when errorCode == "0".
POWER_ON_CMD = {"cmdName": "power_on"}
# TCP 10001 JSON power_off: JAKA TCP/IP V1.7.2 §6.2; 1.5.13 basis: 未確認.
POWER_OFF_CMD = {"cmdName": "power_off"}
# TCP 10001 JSON enable_robot (1.5.13 doc basis: 未確認). Success when errorCode == "0".
ENABLE_ROBOT_CMD = {"cmdName": "enable_robot"}
# TCP 10001 JSON disable_robot (下使能). Success when errorCode == "0".
# Optional reply key "enabled status" (key has space) is UX-only, not a success criterion.
DISABLE_ROBOT_CMD = {"cmdName": "disable_robot"}
POWER_STATUS_TIMEOUT_SEC = 15
# Command socket default (connect / short cmds). Power / enable use longer temporary timeouts.
COMMAND_SOCK_TIMEOUT_SEC = 2.0
POWER_ON_RECV_TIMEOUT_SEC = 30.0
POWER_OFF_RECV_TIMEOUT_SEC = 10.0
ENABLE_ROBOT_RECV_TIMEOUT_SEC = 15.0
DISABLE_ROBOT_RECV_TIMEOUT_SEC = 10.0
GET_VERSION_CMD = {"cmdName": "get_version"}


def _log_10001(event, source, ip="", detail=""):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    extra = (" " + str(detail)) if detail else ""
    ip_text = (" ip=" + str(ip)) if ip else ""
    print("%s [10001] %s source=%s%s%s" % (stamp, event, source, ip_text, extra), flush=True)


def _normalize_jog_hold_sec(value):
    if value is None or value == "":
        return float(JOG_MAX_HOLD_SEC)
    try:
        n = float(value)
    except (TypeError, ValueError):
        return float(JOG_MAX_HOLD_SEC)
    if n != n or n == float("inf") or n == float("-inf"):
        return float(JOG_MAX_HOLD_SEC)
    if n < 1:
        return 1.0
    if n > 60:
        return 60.0
    return n


def _error_msg_nonempty(error_msg):
    if error_msg is None:
        return False
    if isinstance(error_msg, (list, tuple)):
        return len(error_msg) > 0
    return str(error_msg) != ""


def cabinet_has_error(item):
    """Same rules as cab_error_logic.js hasError. Backend must re-check before power_on."""
    if not item:
        return False
    code = "" if item.get("errorCode") is None else str(item.get("errorCode"))
    if code != "" and code != "0":
        return True
    if _error_msg_nonempty(item.get("errorMsg")):
        return True
    if str(item.get("errorSource") or "") == "local":
        return True
    return False


def _robot_powered_is_on(value):
    return value in (1, True, "1")


def _robot_enabled_is_on(value):
    return value in (1, True, "1")


def _robot_estop_active(value):
    return value not in (None, 0, False, "0")


_SSID_LINE = re.compile(r"^SSID\s+\d+\s*:\s*(.*)$")
_AUTH_LINE = re.compile(r"^Authentication\s*:\s*(.*)$", re.IGNORECASE)
_ENCRYPT_LINE = re.compile(r"^Encryption\s*:\s*(.*)$", re.IGNORECASE)
_INTERFACE_SSID = re.compile(r"^SSID\s*:\s*(.*)$", re.IGNORECASE)
_INTERFACE_STATE = re.compile(r"^(?:State|狀態|状态)\s*:\s*(.*)$", re.IGNORECASE)


def _decode_netsh(raw):
    for encoding in ("utf-8", "cp%s" % ctypes.windll.kernel32.GetOEMCP()):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp%s" % ctypes.windll.kernel32.GetOEMCP(), errors="replace")


def _run_netsh(args, timeout=15):
    completed = subprocess.run(
        ["netsh", *args],
        capture_output=True,
        timeout=timeout,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    text = _decode_netsh(completed.stdout) + _decode_netsh(completed.stderr)
    return completed.returncode == 0, text


def _run_wifi_scan():
    return _run_netsh(["wlan", "show", "networks", "mode=bssid"], timeout=15)


def _parse_ssids(text):
    networks = []
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        match = _SSID_LINE.match(line)
        if match:
            name = match.group(1).strip()
            if not name:
                current = None
                continue
            current = {"name": name, "authentication": "", "encryption": ""}
            networks.append(current)
            continue
        if current is None:
            continue
        auth = _AUTH_LINE.match(line)
        if auth and not current["authentication"]:
            current["authentication"] = auth.group(1).strip()
            continue
        encrypt = _ENCRYPT_LINE.match(line)
        if encrypt and not current["encryption"]:
            current["encryption"] = encrypt.group(1).strip()
    return networks


def wifi_networks():
    try:
        ok, text = _run_wifi_scan()
        networks = _parse_ssids(text)
        if len(networks) <= 1:
            time.sleep(2.5)
            ok, text = _run_wifi_scan()
            networks = _parse_ssids(text)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "message": str(error), "networks": []}
    return {"ok": ok, "networks": networks}


def _wifi_gateway_ip():
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-NetRoute -InterfaceAlias 'Wi-Fi' -DestinationPrefix '0.0.0.0/0' "
                "-AddressFamily IPv4 -ErrorAction SilentlyContinue | "
                "Sort-Object RouteMetric | Select-Object -First 1).NextHop",
            ],
            capture_output=True,
            timeout=8,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    value = _decode_netsh(completed.stdout).strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", value):
        return value
    return ""


def wifi_current():
    try:
        ok, text = _run_netsh(["wlan", "show", "interfaces"], timeout=8)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {
            "ok": False,
            "connected": False,
            "name": "",
            "cab_ip": "",
            "message": str(error),
        }
    state = ""
    name = ""
    for raw in text.splitlines():
        line = raw.strip()
        match_state = _INTERFACE_STATE.match(line)
        if match_state:
            state = match_state.group(1).strip()
            continue
        match_ssid = _INTERFACE_SSID.match(line)
        if match_ssid and not _SSID_LINE.match(line):
            value = match_ssid.group(1).strip()
            if value:
                name = value
    state_l = state.lower()
    connected = state_l == "connected" or state in ("已連線", "已连接", "連線")
    cab_ip = _wifi_gateway_ip() if connected and name else ""
    return {
        "ok": ok,
        "connected": bool(connected and name),
        "name": name if connected and name else "",
        "cab_ip": cab_ip if connected and name else "",
        "state": state,
        "message": "" if connected and name else text.strip(),
    }


def _open_profile_xml(ssid):
    safe = escape(ssid)
    return (
        '<?xml version="1.0"?>\n'
        '<WLANProfile xmlns="http://www.microsoft.com/networking/WLAN/profile/v1">\n'
        f"\t<name>{safe}</name>\n"
        "\t<SSIDConfig>\n"
        "\t\t<SSID>\n"
        f"\t\t\t<name>{safe}</name>\n"
        "\t\t</SSID>\n"
        "\t</SSIDConfig>\n"
        "\t<connectionType>ESS</connectionType>\n"
        "\t<connectionMode>manual</connectionMode>\n"
        "\t<MSM>\n"
        "\t\t<security>\n"
        "\t\t\t<authEncryption>\n"
        "\t\t\t\t<authentication>open</authentication>\n"
        "\t\t\t\t<encryption>none</encryption>\n"
        "\t\t\t\t<useOneX>false</useOneX>\n"
        "\t\t\t</authEncryption>\n"
        "\t\t</security>\n"
        "\t</MSM>\n"
        "</WLANProfile>\n"
    )


def _lookup_network(ssid):
    result = wifi_networks()
    for item in result.get("networks") or []:
        if item.get("name") == ssid:
            return item
    return None


def wifi_connect(ssid):
    name = str(ssid or "").strip()
    if not name:
        return {"ok": False, "connected": False, "name": "", "message": "未選擇網絡"}
    current = wifi_current()
    if current.get("connected") and current.get("name") == name:
        return {
            "ok": True,
            "connected": True,
            "name": name,
            "cab_ip": current.get("cab_ip") or "",
            "message": "",
        }
    try:
        ok, text = _run_netsh(["wlan", "connect", f"name={name}", f"ssid={name}"], timeout=20)
        time.sleep(2)
        current = wifi_current()
        if current.get("connected") and current.get("name") == name:
            return {
                "ok": True,
                "connected": True,
                "name": name,
                "cab_ip": current.get("cab_ip") or "",
                "message": "",
            }
        network = _lookup_network(name)
        auth = str((network or {}).get("authentication") or "").lower()
        encrypt = str((network or {}).get("encryption") or "").lower()
        if "open" in auth and encrypt in ("", "none"):
            with tempfile.TemporaryDirectory() as tmp:
                profile = Path(tmp) / "open_wifi.xml"
                profile.write_text(_open_profile_xml(name), encoding="utf-8")
                _run_netsh(["wlan", "add", "profile", f"filename={profile}"], timeout=15)
                ok, text = _run_netsh(
                    ["wlan", "connect", f"name={name}", f"ssid={name}"],
                    timeout=20,
                )
            time.sleep(2)
            current = wifi_current()
            if current.get("connected") and current.get("name") == name:
                return {
                    "ok": True,
                    "connected": True,
                    "name": name,
                    "cab_ip": current.get("cab_ip") or "",
                    "message": "",
                }
        detail = text.strip() or current.get("message") or "連線失敗"
        return {"ok": False, "connected": False, "name": "", "cab_ip": "", "message": detail}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "connected": False, "name": "", "cab_ip": "", "message": str(error)}


def wifi_disconnect():
    try:
        ok, text = _run_netsh(["wlan", "disconnect"], timeout=15)
        time.sleep(1)
        current = wifi_current()
        if current.get("connected"):
            return {
                "ok": False,
                "connected": True,
                "name": current.get("name") or "",
                "message": text.strip() or "中斷失敗",
            }
        return {"ok": True, "connected": False, "name": "", "message": ""}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "connected": False, "name": "", "message": str(error)}


def _wifi_local_ipv4():
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-NetIPAddress -InterfaceAlias 'Wi-Fi' -AddressFamily IPv4 "
                "-ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress",
            ],
            capture_output=True,
            timeout=8,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    value = _decode_netsh(completed.stdout).strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", value):
        return value
    return ""


def _arp_ipv4s():
    try:
        completed = subprocess.run(
            ["arp", "-a"],
            capture_output=True,
            timeout=8,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    text = _decode_netsh(completed.stdout)
    found = []
    for match in re.finditer(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", text):
        ip = match.group(1)
        if ip not in found:
            found.append(ip)
    return found


def _cabinet_status(ip):
    try:
        linked = ROBOT.command is not None and ROBOT.ip == ip
    except NameError:
        linked = False
    return "已連接" if linked else "未連接"


def _port_open(ip, port=COMMAND_PORT, timeout=0.25):
    sock = socket.socket()
    sock.settimeout(timeout)
    try:
        sock.connect((ip, port))
        if port == COMMAND_PORT:
            _log_10001("open", "_port_open", ip)
        return True
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _first_text(reply, *keys):
    for key in keys:
        value = reply.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _cabinet_item(ip, **overrides):
    info = {
        "name": "電控柜",
        "ip": ip,
        "robot_id": "",
        "robot_name": "",
        "version": "",
        "version_raw": "",
        "status": _cabinet_status(ip),
        "errorSource": "",
        "errorCode": "",
        "errorMsg": "",
        "selectable": True,
    }
    info.update(overrides)
    return info


def _cabinet_info_from_version_reply(ip, reply):
    info = _cabinet_item(ip, version_raw=json.dumps(reply, ensure_ascii=False, separators=(",", ":")))
    # Keep controller originals even when errorCode is "0" (do not blank the three fields).
    # Preserve list errorMsg when present; docs show strings, array shape is unconfirmed.
    code = "" if reply.get("errorCode") is None else str(reply.get("errorCode"))
    raw_msg = reply.get("errorMsg")
    if raw_msg is None:
        msg_value = ""
    elif isinstance(raw_msg, (list, tuple)):
        msg_value = list(raw_msg)
    else:
        msg_value = str(raw_msg)
    info["errorSource"] = "command"
    info["errorCode"] = code
    info["errorMsg"] = msg_value
    info["selectable"] = True
    if code == "0":
        info["robot_id"] = _first_text(reply, "robot_id", "robotId", "serial", "serial_number", "sn")
        info["robot_name"] = _first_text(reply, "robot_name", "robotName", "name")
        info["version"] = _first_text(reply, "version", "controller_version", "controllerVersion")
    return info


def _local_cabinet_fail(ip, detail):
    return _cabinet_item(
        ip,
        errorSource="local",
        errorCode="",
        errorMsg=detail,
        selectable=False,
    )


def _query_cabinet_info(ip, timeout=1.2):
    sock = socket.socket()
    sock.settimeout(timeout)
    reply = None
    try:
        sock.connect((ip, COMMAND_PORT))
        _log_10001("open", "_query_cabinet_info", ip)
        payload = json.dumps(GET_VERSION_CMD, separators=(",", ":")).encode("utf-8")
        sock.sendall(payload)
        buffer = b""
        while True:
            raw, buffer = take_json(buffer)
            if raw is not None:
                raw_text = raw.decode("utf-8")
                print("get_version raw %s %s" % (ip, raw_text), flush=True)
                reply = json.loads(raw_text)
                break
            chunk = sock.recv(65536)
            if not chunk:
                break
            buffer += chunk
    except OSError as error:
        detail = str(error).strip() or "連線失敗"
        _log_10001("oserror", "_query_cabinet_info", ip, detail)
        return _local_cabinet_fail(ip, detail)
    except json.JSONDecodeError:
        return _local_cabinet_fail(ip, "連線失敗")
    finally:
        try:
            sock.close()
        except OSError:
            pass
    if reply is None:
        return _local_cabinet_fail(ip, "連線失敗")
    return _cabinet_info_from_version_reply(ip, reply)


def _linked_robot_ip():
    try:
        if ROBOT.command is not None and ROBOT.ip:
            return str(ROBOT.ip)
    except NameError:
        return ""
    return ""


def cabinets_nearby():
    current = wifi_current()
    if not current.get("connected"):
        return {"ok": False, "cabinets": [], "message": "尚未連上 Wi-Fi"}
    local_ip = _wifi_local_ipv4()
    gateway = current.get("cab_ip") or _wifi_gateway_ip()
    prefix = ""
    if local_ip:
        parts = local_ip.split(".")
        if len(parts) == 4:
            prefix = ".".join(parts[:3]) + "."
    candidates = []
    for ip in (gateway,):
        if ip and ip not in candidates:
            candidates.append(ip)
    for ip in _arp_ipv4s():
        if prefix and not ip.startswith(prefix):
            continue
        if ip == local_ip or ip.endswith(".255") or ip.endswith(".0"):
            continue
        if ip not in candidates:
            candidates.append(ip)
    if prefix:
        for suffix in range(1, 255):
            ip = prefix + str(suffix)
            if ip == local_ip or ip in candidates:
                continue
            candidates.append(ip)
    open_ips = []
    open_lock = threading.Lock()
    linked_ip = _linked_robot_ip()

    def probe_open(ip):
        if linked_ip and ip == linked_ip:
            with open_lock:
                open_ips.append(ip)
            return
        if not _port_open(ip):
            return
        with open_lock:
            open_ips.append(ip)

    open_workers = []
    for ip in candidates:
        worker = threading.Thread(target=probe_open, args=(ip,), daemon=True)
        open_workers.append(worker)
        worker.start()
    for worker in open_workers:
        worker.join(timeout=2.5)
    found = []
    lock = threading.Lock()

    def check(ip):
        if linked_ip and ip == linked_ip:
            try:
                info = ROBOT.query_linked_cabinet_info("cabinets_nearby")
            except OSError as error:
                _log_10001("oserror", "cabinets_nearby", ip, error)
                with ROBOT.lock:
                    ROBOT.close_all("連線已中斷", True)
                info = _local_cabinet_fail(ip, "連線已中斷")
            except json.JSONDecodeError:
                info = _local_cabinet_fail(ip, "連線失敗")
        else:
            info = _query_cabinet_info(ip)
        if not info:
            return
        try:
            if ROBOT.ip == ip and ROBOT.command is not None:
                with ROBOT.lock:
                    ROBOT.apply_cab_error_item(info)
        except NameError:
            pass
        with lock:
            found.append(info)

    workers = []
    for ip in open_ips:
        worker = threading.Thread(target=check, args=(ip,), daemon=True)
        workers.append(worker)
        worker.start()
    for worker in workers:
        worker.join(timeout=3.5)
    found.sort(key=lambda item: tuple(int(part) for part in item["ip"].split(".")))
    if not found and gateway:
        found.append(_cabinet_item(gateway))
    return {"ok": True, "cabinets": found, "message": ""}


def take_json(buffer):
    start = buffer.find(b"{")
    if start < 0:
        return None, b""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(buffer)):
        char = buffer[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == 92:
                escaped = True
            elif char == 34:
                in_string = False
            continue
        if char == 34:
            in_string = True
        elif char == 123:
            depth += 1
        elif char == 125:
            depth -= 1
            if depth == 0:
                return buffer[start:index + 1], buffer[index + 1:]
    return None, buffer[start:]


class RobotLink:
    def __init__(self):
        self.lock = threading.RLock()
        self.command_io_lock = threading.Lock()
        self.command = None
        self.status = None
        self.ip = ""
        self.message = "未連接"
        self.fault = False
        self.error_code = ""
        self.error_msg = ""
        self.joints = [None] * 6
        self.status_joints_ready = False
        self.powered = None
        self.enabled = None
        self.estop = None
        self.stop_status = threading.Event()
        self.cab_error_source = ""
        self.cab_error_code = ""
        self.cab_error_msg = ""
        self.cab_error_acknowledged = False
        # After power recv timeout / JSON parse fail: drain before next transact.
        self.command_needs_drain = False
        self._jog_joint = None
        self._jog_direction = None
        self._jog_started_at = None
        self._jog_last_heartbeat = None
        self._jog_hold_sec = None
        self._jog_watch_stop = threading.Event()
        self._jog_watch_thread = threading.Thread(target=self._jog_watch_loop, daemon=True)
        self._jog_watch_thread.start()
        self._status_opening = False
        self._status_watch_stop = threading.Event()
        self._status_watch_thread = None

    def _joint_limits_deg(self, joint):
        if joint == 0:
            return J1_MIN_DEG, J1_MAX_DEG
        if joint == 1:
            return J2_MIN_DEG, J2_MAX_DEG
        if joint == 2:
            return J3_MIN_DEG, J3_MAX_DEG
        if joint == 3:
            return J4_MIN_DEG, J4_MAX_DEG
        if joint == 4:
            return J5_MIN_DEG, J5_MAX_DEG
        if joint == 5:
            return J6_MIN_DEG, J6_MAX_DEG
        return None

    def _jog_speed_for(self, joint):
        if joint in (0, 1, 2, 3):
            return JOG_SPEED_MIN
        return JOG_SPEED

    def _jog_watch_loop(self):
        while not self._jog_watch_stop.wait(0.2):
            self._jog_watch_tick()

    def _jog_watch_tick(self):
        with self.lock:
            if self._jog_joint is None:
                return
            now = time.monotonic()
            started = self._jog_started_at
            beat = self._jog_last_heartbeat
            joint = self._jog_joint
            direction = self._jog_direction
            hold_sec = self._jog_hold_sec
            if hold_sec is None:
                hold_sec = JOG_MAX_HOLD_SEC
            hold_limit = float(hold_sec) + JOG_HOLD_GRACE_SEC
            if started is not None and (now - started) >= hold_limit:
                self._stop_active_jog_locked("點動最長按住時間到")
                return
            if beat is not None and (now - beat) >= hold_limit:
                self._stop_active_jog_locked("點動心跳逾時")
                return
            if direction is not None and self._jog_blocked_by_limit_locked(joint, direction):
                self._stop_active_jog_locked("已達關節限位")

    def _touch_jog_heartbeat_locked(self):
        if self._jog_joint is not None:
            self._jog_last_heartbeat = time.monotonic()

    def _clear_jog_state_locked(self):
        self._jog_joint = None
        self._jog_direction = None
        self._jog_started_at = None
        self._jog_last_heartbeat = None
        self._jog_hold_sec = None

    def _stop_active_jog_locked(self, message=None):
        joint = self._jog_joint
        self._clear_jog_state_locked()
        if joint is None:
            return None
        reply = self.stop(joint)
        if message:
            self.message = message
        return reply

    def _jog_blocked_by_limit_locked(self, joint, direction):
        limits = self._joint_limits_deg(joint)
        if limits is None:
            return True
        lo, hi = limits
        ang = None
        if isinstance(self.joints, list) and joint < len(self.joints):
            ang = self.joints[joint]
        if ang is None:
            return False
        try:
            ang = float(ang)
        except (TypeError, ValueError):
            return False
        if direction > 0 and ang >= (hi - JOG_LIMIT_EPS_DEG):
            return True
        if direction < 0 and ang <= (lo + JOG_LIMIT_EPS_DEG):
            return True
        return False

    def api_jog(self, joint, direction, hold_sec=None):
        try:
            joint = int(joint)
            direction = int(direction)
        except (TypeError, ValueError):
            state = self.snapshot()
            state["message"] = "搖控參數不正確"
            state["fault"] = True
            return state, 400
        if joint not in JOG_ALLOWED_JOINTS or direction not in (-1, 1):
            state = self.snapshot()
            state["message"] = "只允許 J1／J2／J3／J4／J5／J6 點動"
            state["fault"] = True
            return state, 403
        with self.lock:
            if self.command is None:
                state = self.snapshot()
                state["message"] = "未連接"
                state["fault"] = True
                return state, 400
            if self._jog_blocked_by_limit_locked(joint, direction):
                if self._jog_joint is not None:
                    self._stop_active_jog_locked("已達關節限位")
                state = self.snapshot()
                state["message"] = "已達關節限位"
                state["fault"] = True
                return state, 403
            now = time.monotonic()
            if self._jog_joint != joint:
                self._jog_started_at = now
            self._jog_joint = joint
            self._jog_direction = direction
            self._jog_last_heartbeat = now
            self._jog_hold_sec = _normalize_jog_hold_sec(hold_sec)
        return self.jog(joint, direction), 200

    def api_stop(self, joint=None):
        try:
            if joint is not None and joint != "":
                joint = int(joint)
            else:
                joint = None
        except (TypeError, ValueError):
            state = self.snapshot()
            state["message"] = "搖控參數不正確"
            state["fault"] = True
            return state, 400
        with self.lock:
            if joint is None:
                joint = self._jog_joint
            self._clear_jog_state_locked()
            if self.command is None:
                return self.snapshot(), 200
            if joint is None:
                return self.snapshot(), 200
        state = self.stop(joint)
        if self._stop_reply_can_read_joints(state):
            self._read_joints_after_stop()
            return self.snapshot(), 200
        return state, 200

    def _stop_reply_can_read_joints(self, state):
        if not state or not state.get("connected") or state.get("fault"):
            return False
        code = state.get("errorCode")
        if code not in (None, "") and str(code) != "0":
            return False
        return _robot_enabled_is_on(state.get("enabled"))

    def _read_joints_after_stop(self):
        """One get_joint_pos after a successful stop. No reconnect and no retry."""
        with self.command_io_lock:
            if self.command is None:
                return
            try:
                reply = self.transact({"cmdName": "get_joint_pos"})
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                return
        if not reply or str(reply.get("errorCode", "1")) != "0":
            return
        joints = reply.get("joint_pos") or reply.get("position")
        if isinstance(joints, list) and len(joints) >= 6:
            with self.lock:
                self.joints = [float(value) for value in joints[:6]]

    def _cab_error_item(self):
        return {
            "errorSource": self.cab_error_source,
            "errorCode": self.cab_error_code,
            "errorMsg": self.cab_error_msg,
        }

    def apply_cab_error_item(self, item):
        item = item or {}
        self.cab_error_source = str(item.get("errorSource") or "")
        self.cab_error_code = "" if item.get("errorCode") is None else str(item.get("errorCode"))
        raw_msg = item.get("errorMsg")
        if raw_msg is None:
            self.cab_error_msg = ""
        elif isinstance(raw_msg, (list, tuple)):
            self.cab_error_msg = list(raw_msg)
        else:
            self.cab_error_msg = str(raw_msg)

    def clear_cab_error_state(self):
        self.cab_error_source = ""
        self.cab_error_code = ""
        self.cab_error_msg = ""
        self.cab_error_acknowledged = False

    def query_linked_cabinet_info(self, source):
        """get_version on the long-lived command socket."""
        with self.lock:
            ip = self.ip
            linked = self.command is not None and bool(ip)
        if not linked:
            raise OSError("未連接")
        reply = self._send_command(dict(GET_VERSION_CMD), source=source)
        if not isinstance(reply, dict):
            return _local_cabinet_fail(ip, "連線失敗")
        print("get_version raw %s %s" % (ip, json.dumps(reply, ensure_ascii=False, separators=(",", ":"))), flush=True)
        return _cabinet_info_from_version_reply(ip, reply)

    def refresh_cab_error_snapshot(self):
        """Read-only get_version on self.command; updates ROBOT error snapshot."""
        with self.lock:
            ip = self.ip
            linked = self.command is not None
        if not ip or not linked:
            return None
        try:
            info = self.query_linked_cabinet_info("refresh_cab_error_snapshot")
        except json.JSONDecodeError:
            info = _local_cabinet_fail(ip, "連線失敗")
        except OSError:
            with self.lock:
                self.close_all("連線已中斷", True)
            return _local_cabinet_fail(ip, "連線已中斷")
        with self.lock:
            if self.ip == ip:
                self.apply_cab_error_item(info)
        return info

    def acknowledge_cab_error(self):
        with self.lock:
            self.cab_error_acknowledged = True
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            self._touch_jog_heartbeat_locked()
            cab_item = self._cab_error_item()
            return {
                "connected": self.command is not None,
                "fault": self.fault,
                "ip": self.ip,
                "message": self.message,
                "errorCode": self.error_code,
                "errorMsg": self.error_msg,
                "read_only": True,
                "power_read_only": False,
                "joints": self.joints[:],
                "jointsValid": self.joints_are_valid_locked(),
                "powered": self.powered,
                "enabled": self.enabled,
                "estop": self.estop,
                "cabErrorSource": self.cab_error_source,
                "cabErrorCode": self.cab_error_code,
                "cabErrorMsg": self.cab_error_msg,
                "cabErrorAcknowledged": self.cab_error_acknowledged,
                "hasCabError": cabinet_has_error(cab_item),
            }

    def close_all(self, message, fault):
        joint = self._jog_joint
        self._clear_jog_state_locked()
        command = self.command
        self.command = None
        if joint is not None and command is not None:
            try:
                payload = json.dumps(
                    {"cmdName": "jog", "jog_mode": 0, "coord_map": 1, "jnum": joint},
                    separators=(",", ":"),
                ).encode("utf-8")
                command.sendall(payload)
            except OSError:
                pass
        self.stop_status.set()
        for sock in (command, self.status):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self.status = None
        self.command_needs_drain = False
        self.ip = ""
        self.joints = [None] * 6
        self.status_joints_ready = False
        self.powered = None
        self.enabled = None
        self.estop = None
        self.message = message
        self.fault = fault
        self.clear_cab_error_state()
        if not fault:
            self.error_code = ""
            self.error_msg = ""

    def connect(self, ip_text):
        try:
            ip = str(IPv4Address(ip_text.strip()))
        except ValueError:
            with self.lock:
                self.message = "IP 不正確"
                self.fault = True
                self.error_code = ""
                self.error_msg = "IP 不正確"
            return self.snapshot()
        with self.lock:
            if self.command is not None:
                self.close_all("未連接", False)
            self.error_code = ""
            self.error_msg = ""
            command = socket.socket()
            command.settimeout(COMMAND_SOCK_TIMEOUT_SEC)
            try:
                command.connect((ip, COMMAND_PORT))
                _log_10001("open", "connect", ip)
                self.command = command
                self.command_needs_drain = False
                self.ip = ip
                reply = self._send_command({"cmdName": "get_joint_pos"}, source="connect")
            except OSError as error:
                _log_10001("oserror", "connect", ip, error)
                for sock in (self.command, command):
                    if sock is None:
                        continue
                    try:
                        sock.close()
                    except OSError:
                        pass
                self.command = None
                self.ip = ""
                self.message = "連不上控制器 " + ip
                self.fault = True
                self.error_code = ""
                self.error_msg = str(error)
                return self.snapshot()
            if not reply or str(reply.get("errorCode", "1")) != "0":
                detail = ""
                code = ""
                if reply:
                    code = str(reply.get("errorCode", ""))
                    detail = reply.get("errorMsg") or code
                self.error_code = code
                self.error_msg = str(reply.get("errorMsg", "")) if reply else ""
                self.close_all("控制器拒絕讀取角度" + (("：" + detail) if detail else ""), True)
                self.error_code = code
                self.error_msg = str(reply.get("errorMsg", "")) if reply else ""
                return self.snapshot()
            joints = reply.get("joint_pos") or reply.get("position")
            if isinstance(joints, list) and len(joints) >= 6:
                self.joints = [float(value) for value in joints[:6]]
            self.message = "已連接 " + ip
            self.fault = False
            self.error_code = "0"
            self.error_msg = ""
            self.cab_error_acknowledged = False
            self.open_status(ip)
        try:
            info = self.query_linked_cabinet_info("connect")
        except json.JSONDecodeError:
            info = _local_cabinet_fail(ip, "連線失敗")
        except OSError:
            with self.lock:
                if self.ip == ip:
                    self.close_all("連線已中斷", True)
            return self.snapshot()
        with self.lock:
            if self.command is not None and self.ip == ip:
                self.apply_cab_error_item(info)
        return self.snapshot()

    def start_status_watch(self):
        if self._status_watch_thread is not None:
            return
        self._status_watch_thread = threading.Thread(target=self._status_watch_loop, daemon=True)
        self._status_watch_thread.start()

    def _status_watch_loop(self):
        while not self._status_watch_stop.wait(1.0):
            self.ensure_status()

    def ensure_status(self):
        """Reopen the long 10000 socket while 10001 is still connected. Sends no command."""
        with self.lock:
            if self._status_opening or self.status is not None or self.command is None or not self.ip:
                return
            self._status_opening = True
            ip = self.ip
        try:
            self.open_status(ip)
        finally:
            with self.lock:
                self._status_opening = False

    def refresh_status_joints(self, timeout=3.0):
        """Wait for a live 10000 joint packet. Leftover self.joints alone stay invalid."""
        with self.lock:
            if self.joints_are_valid_locked():
                return True
            if self.command is None:
                return False
            need_open = self.status is None
        if need_open:
            self.ensure_status()
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            with self.lock:
                if self.joints_are_valid_locked():
                    return True
                if self.command is None:
                    return False
            time.sleep(0.05)
        with self.lock:
            return self.joints_are_valid_locked()

    def open_status(self, ip):
        stop_event = threading.Event()
        self.stop_status = stop_event
        self.status_joints_ready = False
        try:
            status = socket.socket()
            status.settimeout(2)
            status.connect((ip, STATUS_PORT))
            status.settimeout(1)
        except OSError:
            with self.lock:
                if self.status is None:
                    self.status_joints_ready = False
            return
        with self.lock:
            if self.command is None or self.ip != ip:
                try:
                    status.close()
                except OSError:
                    pass
                return
            old = self.status
            self.status = status
        if old is not None and old is not status:
            try:
                old.close()
            except OSError:
                pass
        threading.Thread(target=self.read_status, args=(status, stop_event), daemon=True).start()

    def read_status(self, status, stop_event):
        buffer = b""
        while not stop_event.is_set():
            try:
                chunk = status.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            buffer += chunk
            if len(buffer) > 400000:
                buffer = buffer[-200000:]
            while True:
                raw, buffer = take_json(buffer)
                if raw is None:
                    break
                try:
                    packet = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                self.apply_status(packet)
        dropped = False
        with self.lock:
            if self.status is status and not stop_event.is_set():
                try:
                    status.close()
                except OSError:
                    pass
                self.status = None
                self.status_joints_ready = False
                dropped = self.command is not None
        if dropped:
            self.ensure_status()

    def joints_are_valid_locked(self):
        if self.status is None or not self.status_joints_ready:
            return False
        if not isinstance(self.joints, list) or len(self.joints) < 6:
            return False
        for value in self.joints[:6]:
            try:
                number = float(value)
            except (TypeError, ValueError):
                return False
            if number != number:
                return False
        return True

    def apply_status(self, packet):
        joints = packet.get("joint_actual_position") or packet.get("joint_position")
        with self.lock:
            if isinstance(joints, list) and len(joints) >= 6:
                self.joints = [float(value) for value in joints[:6]]
                self.status_joints_ready = True
            if "powered_on" in packet:
                self.powered = packet.get("powered_on")
                # 未上電時使能無意義；避免 status 漏帶 enabled 造成前端 successor 誤鎖電控柜。
                if not _robot_powered_is_on(self.powered):
                    self.enabled = 0
            if "enabled" in packet:
                if _robot_powered_is_on(self.powered):
                    self.enabled = packet.get("enabled")
                else:
                    self.enabled = 0
            if "emergency_stop" in packet:
                self.estop = packet.get("emergency_stop")
            if (
                self._jog_joint is not None
                and self._jog_direction is not None
                and self._jog_blocked_by_limit_locked(self._jog_joint, self._jog_direction)
            ):
                self._stop_active_jog_locked("已達關節限位")
            if self.command is not None:
                # 未上電／未使能是正常步驟狀態，只寫入 message，絕不可當 fault。
                # 舊邏輯 fault=bool(extra) 會在連線成功後誤標危險，前端呈紅字／誤判失敗。
                extra = []
                if self.powered in (0, False):
                    extra.append("未上電")
                if self.enabled in (0, False):
                    extra.append("未使能")
                estop_on = self.estop not in (None, 0, False, "0")
                if estop_on:
                    extra.append("急停")
                suffix = (" · " + "、".join(extra)) if extra else ""
                self.message = "已連接 " + self.ip + suffix
                self.fault = bool(estop_on)

    def _drain_command_socket(self):
        """Non-blocking discard of residual bytes after timeout/parse fail."""
        sock = self.command
        if sock is None:
            self.command_needs_drain = False
            return
        try:
            sock.settimeout(0)
            while True:
                try:
                    chunk = sock.recv(65536)
                except (BlockingIOError, InterruptedError, socket.timeout):
                    break
                except OSError:
                    break
                if not chunk:
                    break
        finally:
            try:
                if self.command is sock:
                    sock.settimeout(COMMAND_SOCK_TIMEOUT_SEC)
            except OSError:
                pass
            self.command_needs_drain = False

    def transact(self, command, recv_timeout=None):
        """Send one JSON cmd and read one JSON reply. recv_timeout None => default 2s."""
        if self.command is None:
            raise OSError("未連接")
        if self.command_needs_drain:
            self._drain_command_socket()
        timeout = COMMAND_SOCK_TIMEOUT_SEC if recv_timeout is None else float(recv_timeout)
        payload = json.dumps(command, separators=(",", ":")).encode("utf-8")
        self.command.settimeout(timeout)
        try:
            self.command.sendall(payload)
            buffer = b""
            while True:
                raw, buffer = take_json(buffer)
                if raw is not None:
                    try:
                        return json.loads(raw.decode("utf-8"))
                    except json.JSONDecodeError:
                        self.command_needs_drain = True
                        raise
                chunk = self.command.recv(65536)
                if not chunk:
                    raise OSError("控制器已關閉連線")
                buffer += chunk
        except socket.timeout:
            self.command_needs_drain = True
            raise
        finally:
            try:
                if self.command is not None:
                    self.command.settimeout(COMMAND_SOCK_TIMEOUT_SEC)
            except OSError:
                pass

    def _reconnect_command_locked(self, source):
        ip = self.ip
        old = self.command
        self.command = None
        self.command_needs_drain = False
        if old is not None:
            try:
                old.close()
            except OSError:
                pass
        if not ip:
            return False
        sock = socket.socket()
        sock.settimeout(COMMAND_SOCK_TIMEOUT_SEC)
        try:
            sock.connect((ip, COMMAND_PORT))
        except OSError as error:
            _log_10001("oserror", source, ip, "reconnect " + str(error))
            try:
                sock.close()
            except OSError:
                pass
            return False
        _log_10001("reconnect", source, ip)
        self.command = sock
        return True

    def _send_command(self, command, recv_timeout=None, source="send"):
        """Serialize all linked 10001 send/recv. Retry once after OSError/timeout."""
        with self.command_io_lock:
            try:
                return self.transact(command, recv_timeout=recv_timeout)
            except OSError as error:
                _log_10001("oserror", source, self.ip, error)
                if not self._reconnect_command_locked(source):
                    raise
                try:
                    return self.transact(command, recv_timeout=recv_timeout)
                except OSError as retry_error:
                    _log_10001("oserror", source, self.ip, "retry " + str(retry_error))
                    raise

    def send(self, command):
        with self.lock:
            if self.command is None:
                self.message = "未連接"
                self.fault = True
                return self.snapshot()
        try:
            reply = self._send_command(command, source="send")
        except json.JSONDecodeError:
            with self.lock:
                self.command_needs_drain = True
                self.message = "回覆解析失敗"
                self.fault = True
                self.error_code = ""
                self.error_msg = ""
                return self.snapshot()
        except OSError:
            with self.lock:
                self.close_all("連線已中斷", True)
                return self.snapshot()
        with self.lock:
            if not reply or str(reply.get("errorCode", "1")) != "0":
                detail = ""
                if reply:
                    detail = reply.get("errorMsg") or str(reply.get("errorCode"))
                self.message = "指令未執行" + (("：" + detail) if detail else "")
                self.fault = True
            else:
                self.message = "已連接 " + self.ip
                self.fault = False
            return self.snapshot()

    def jog(self, joint, direction):
        if joint not in range(6) or direction not in (-1, 1):
            with self.lock:
                self.message = "搖控參數不正確"
                self.fault = True
            return self.snapshot()
        return self.send({
            "cmdName": "jog",
            "jog_mode": 1,
            "coord_map": 1,
            "jnum": joint,
            "jogvel": direction * self._jog_speed_for(joint),
        })

    def stop(self, joint):
        if joint in range(6):
            return self.send({"cmdName": "jog", "jog_mode": 0, "coord_map": 1, "jnum": joint})
        return self.send({"cmdName": "stop_program"})

    def execute_flow(self, name, speed_value):
        speed = parse_flow_speed(speed_value)
        if speed is None:
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "執行速度須為 1 至 15"
            return state, 400
        flow = find_flow(name)
        if flow is None:
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "找不到流程"
            return state, 400
        limit_error = flow_target_limit_error(self, flow["joints"])
        if limit_error:
            state = self.snapshot()
            state["ok"] = False
            state["message"] = limit_error
            return state, 400
        with self.lock:
            if self.command is None:
                state = self.snapshot()
                state["ok"] = False
                state["message"] = "尚未連接電控柜"
                return state, 400
            if not _robot_enabled_is_on(self.enabled):
                state = self.snapshot()
                state["ok"] = False
                state["message"] = "尚未使能"
                return state, 400
            enabled_now = _robot_enabled_is_on(self.enabled)
        if not enabled_now:
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "尚未使能"
            return state, 400
        if not self.refresh_status_joints():
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "角度讀數無效"
            return state, 400
        command = build_joint_move_command(flow["joints"], speed)
        try:
            # 沿用既有 10001，不重送。依 V3 文件，未在 1.5.13 驗證。
            with self.command_io_lock:
                reply = self.transact(command, recv_timeout=JOINT_MOVE_RECV_TIMEOUT_SEC)
        except socket.timeout:
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "未收到回應"
            state["sent"] = command
            return state, 400
        except OSError:
            with self.lock:
                self.close_all("連線已中斷", True)
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "未收到回應"
            state["sent"] = command
            return state, 400
        except json.JSONDecodeError:
            with self.lock:
                self.command_needs_drain = True
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "未收到回應"
            state["sent"] = command
            return state, 400
        if not reply or str(reply.get("errorCode", "")) != "0":
            detail = ""
            if reply:
                detail = str(reply.get("errorMsg") or reply.get("errorCode") or "")
            state = self.snapshot()
            state["ok"] = False
            state["message"] = detail or "指令未執行"
            state["errorMsg"] = detail
            state["sent"] = command
            return state, 400
        state = self.snapshot()
        state["ok"] = True
        state["message"] = "已送出"
        state["sent"] = command
        state["unverified"] = "依 V3 文件，未在 1.5.13 驗證"
        return state, 200

    def stop_flow(self):
        with self.lock:
            if self.command is None:
                state = self.snapshot()
                state["ok"] = False
                state["message"] = "尚未連接電控柜"
                return state, 400
        command = build_flow_stop_command()
        try:
            # 沿用既有 10001，不重送。未驗證 1.5.13 能否停止 joint_move。
            with self.command_io_lock:
                reply = self.transact(command)
        except socket.timeout:
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "未收到回應"
            state["sent"] = command
            return state, 400
        except OSError:
            with self.lock:
                self.close_all("連線已中斷", True)
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "未收到回應"
            state["sent"] = command
            return state, 400
        except json.JSONDecodeError:
            with self.lock:
                self.command_needs_drain = True
            state = self.snapshot()
            state["ok"] = False
            state["message"] = "未收到回應"
            state["sent"] = command
            return state, 400
        if not reply or str(reply.get("errorCode", "")) != "0":
            detail = ""
            if reply:
                detail = str(reply.get("errorMsg") or reply.get("errorCode") or "")
            state = self.snapshot()
            state["ok"] = False
            state["message"] = detail or "指令未執行"
            state["errorMsg"] = detail
            state["sent"] = command
            return state, 400
        state = self.snapshot()
        state["ok"] = True
        state["message"] = "已送出停止"
        state["sent"] = command
        state["unverified"] = "未驗證 1.5.13 能否停止 joint_move"
        return state, 200

    def disconnect(self):
        with self.lock:
            self.close_all("未連接", False)
        return self.snapshot()

    def wait_for_powered_on(self, timeout=POWER_STATUS_TIMEOUT_SEC):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                if _robot_powered_is_on(self.powered):
                    return True
            time.sleep(0.2)
        return False

    def wait_for_powered_off(self, timeout=POWER_STATUS_TIMEOUT_SEC):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                if not _robot_powered_is_on(self.powered):
                    return True
            time.sleep(0.2)
        return False

    def _power_safety_gate(self, verb):
        """Shared pre-checks for power_on / power_off. Returns (ok, snapshot_or_none, http_code)."""
        with self.lock:
            if self.command is None:
                self.message = "未連接"
                self.fault = True
                return False, self.snapshot(), 400
            ip = self.ip
        try:
            info = self.query_linked_cabinet_info("_power_safety_gate")
        except json.JSONDecodeError:
            info = _local_cabinet_fail(ip, "連線失敗")
        except OSError:
            with self.lock:
                self.close_all("連線已中斷", True)
                return False, self.snapshot(), 400
        with self.lock:
            if self.command is None or self.ip != ip:
                self.message = "未連接"
                self.fault = True
                return False, self.snapshot(), 400
            self.apply_cab_error_item(info)
            # 無柜錯誤即可上電／斷電；不再要求 cab_error_acknowledged（前端 icon enabled＝無 hasCabError）。
            if cabinet_has_error(info):
                self.message = "存在錯誤訊息，拒絕" + verb
                self.fault = True
                return False, self.snapshot(), 400
            if _robot_estop_active(self.estop):
                self.message = "急停中，拒絕" + verb
                self.fault = True
                return False, self.snapshot(), 400
            return True, None, 200

    def _linked_command_or_disconnect(self, command, recv_timeout, source):
        try:
            return self._send_command(command, recv_timeout=recv_timeout, source=source), None
        except json.JSONDecodeError:
            with self.lock:
                self.command_needs_drain = True
                self.message = "回覆解析失敗"
                self.fault = True
                self.error_code = ""
                self.error_msg = ""
                return None, (self.snapshot(), 400)
        except OSError as exc:
            _log_10001("oserror", source, self.ip, "final " + str(exc))
            with self.lock:
                self.close_all("連線已中斷", True)
                return None, (self.snapshot(), 400)

    def power_on(self):
        ok, snap, code = self._power_safety_gate("上電")
        if not ok:
            return snap, code
        with self.lock:
            if _robot_powered_is_on(self.powered):
                self.message = "已上電"
                self.fault = False
                self.error_code = "0"
                return self.snapshot(), 400
            ip = self.ip
        reply, failed = self._linked_command_or_disconnect(
            dict(POWER_ON_CMD), POWER_ON_RECV_TIMEOUT_SEC, "power_on"
        )
        if failed:
            return failed
        with self.lock:
            if self.command is None or self.ip != ip:
                self.message = "未連接"
                self.fault = True
                return self.snapshot(), 400
            if not reply or str(reply.get("errorCode", "1")) != "0":
                fail_code = str(reply.get("errorCode", "")) if reply else ""
                self.error_code = fail_code
                self.error_msg = str(reply.get("errorMsg", "")) if reply else ""
                self.message = "上電指令失敗" + (("：" + fail_code) if fail_code else "")
                self.fault = True
                return self.snapshot(), 400
            # Success: errorCode == "0" only. "power status" (key has space) is optional UX.
            power_status = reply.get("power status")
            self.powered = 1
            self.error_code = "0"
            self.error_msg = ""
            extra = ""
            if power_status is not None and str(power_status) != "":
                extra = " · power status=" + str(power_status)
            self.message = "已上電 " + self.ip + extra
            self.fault = False
            return self.snapshot(), 200

    def power_off(self):
        # cmdName power_off: JAKA TCP/IP V1.7.2 §6.2; 1.5.13 basis: 未確認.
        ok, snap, code = self._power_safety_gate("斷電")
        if not ok:
            return snap, code
        with self.lock:
            if not _robot_powered_is_on(self.powered):
                self.message = "未上電"
                self.fault = False
                self.error_code = "0"
                return self.snapshot(), 400
            ip = self.ip
        reply, failed = self._linked_command_or_disconnect(
            dict(POWER_OFF_CMD), POWER_OFF_RECV_TIMEOUT_SEC, "power_off"
        )
        if failed:
            return failed
        with self.lock:
            if self.command is None or self.ip != ip:
                self.message = "未連接"
                self.fault = True
                return self.snapshot(), 400
            if not reply or str(reply.get("errorCode", "1")) != "0":
                fail_code = str(reply.get("errorCode", "")) if reply else ""
                self.error_code = fail_code
                self.error_msg = str(reply.get("errorMsg", "")) if reply else ""
                self.message = "斷電指令失敗" + (("：" + fail_code) if fail_code else "")
                self.fault = True
                return self.snapshot(), 400
            self.powered = 0
            self.enabled = 0
            self.error_code = "0"
            self.error_msg = ""
            self.message = "已斷電 " + self.ip
            self.fault = False
            return self.snapshot(), 200

    def _enable_safety_gate(self, verb):
        """Pre-checks for enable_robot. Returns (ok, snapshot_or_none, http_code)."""
        ok, snap, code = self._power_safety_gate(verb)
        if not ok:
            return False, snap, code
        with self.lock:
            if not _robot_powered_is_on(self.powered):
                self.message = "請先上電"
                self.fault = True
                return False, self.snapshot(), 400
            return True, None, 200

    def enable_robot(self):
        ok, snap, code = self._enable_safety_gate("使能")
        if not ok:
            return snap, code
        with self.lock:
            if _robot_enabled_is_on(self.enabled):
                self.message = "已使能"
                self.fault = False
                self.error_code = "0"
                return self.snapshot(), 400
            ip = self.ip
        reply, failed = self._linked_command_or_disconnect(
            dict(ENABLE_ROBOT_CMD), ENABLE_ROBOT_RECV_TIMEOUT_SEC, "enable_robot"
        )
        if failed:
            return failed
        with self.lock:
            if self.command is None or self.ip != ip:
                self.message = "未連接"
                self.fault = True
                return self.snapshot(), 400
            if not reply or str(reply.get("errorCode", "1")) != "0":
                fail_code = str(reply.get("errorCode", "")) if reply else ""
                self.error_code = fail_code
                self.error_msg = str(reply.get("errorMsg", "")) if reply else ""
                self.message = "使能指令失敗" + (("：" + fail_code) if fail_code else "")
                self.fault = True
                return self.snapshot(), 400
            self.enabled = 1
            self.error_code = "0"
            self.error_msg = ""
            self.message = "已使能 " + self.ip
            self.fault = False
            return self.snapshot(), 200

    def disable_robot(self):
        """下使能：走 self.command 送 disable_robot；不改 powered。

        不走 power/enable 安全閘門（到達取消使能時前序已通過；柜錯／急停由控制器拒指令）。
        僅確認主連線仍在，以及本地未使能時短路不送 TCP。
        """
        with self.lock:
            if self.command is None:
                self.message = "未連接"
                self.fault = True
                self.error_code = ""
                self.error_msg = ""
                return self.snapshot(), 400
            if not _robot_enabled_is_on(self.enabled):
                self.message = "未使能"
                self.fault = False
                self.error_code = "0"
                return self.snapshot(), 400
            ip = self.ip
        reply, failed = self._linked_command_or_disconnect(
            dict(DISABLE_ROBOT_CMD), DISABLE_ROBOT_RECV_TIMEOUT_SEC, "disable_robot"
        )
        if failed:
            return failed
        with self.lock:
            if self.command is None or self.ip != ip:
                self.message = "未連接"
                self.fault = True
                self.error_code = ""
                self.error_msg = ""
                return self.snapshot(), 400
            if not reply or str(reply.get("errorCode", "1")) != "0":
                fail_code = str(reply.get("errorCode", "")) if reply else ""
                self.error_code = fail_code
                self.error_msg = str(reply.get("errorMsg", "")) if reply else ""
                self.message = "下使能指令失敗" + (("：" + fail_code) if fail_code else "")
                self.fault = True
                return self.snapshot(), 400
            # Success: errorCode == "0" only. "enabled status" (key has space) is optional UX.
            enabled_status = reply.get("enabled status")
            self.enabled = 0
            # Keep powered unchanged — 斷能不得一併斷電。
            self.error_code = "0"
            self.error_msg = ""
            extra = ""
            if enabled_status is not None and str(enabled_status) != "":
                extra = " · enabled status=" + str(enabled_status)
            self.message = "已斷能 " + self.ip + extra
            self.fault = False
            return self.snapshot(), 200


LINK_ICON_STATE_PATH = Path(__file__).resolve().with_name("link_icon_state.json")
LINK_ICON_STATE_LOCK = threading.Lock()
STATUS_READ_TIMEOUT_SEC = 2.0


def default_link_icon_state():
    return {
        "network": False,
        "cabinet": False,
        "power": False,
        "enable": False,
        "wifi_name": "",
        "cabinet_ip": "",
    }


def cascade_link_icon_state(state):
    saved = default_link_icon_state()
    raw = state if isinstance(state, dict) else {}
    saved["network"] = bool(raw.get("network"))
    saved["cabinet"] = bool(raw.get("cabinet"))
    saved["power"] = bool(raw.get("power"))
    saved["enable"] = bool(raw.get("enable"))
    saved["wifi_name"] = str(raw.get("wifi_name") or "")
    saved["cabinet_ip"] = str(raw.get("cabinet_ip") or "")
    if not saved["network"]:
        saved["cabinet"] = False
    if not saved["cabinet"]:
        saved["power"] = False
    if not saved["power"]:
        saved["enable"] = False
    return saved


def _write_link_icon_state_unlocked(state):
    payload = cascade_link_icon_state(state)
    LINK_ICON_STATE_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload


def load_link_icon_state():
    with LINK_ICON_STATE_LOCK:
        if not LINK_ICON_STATE_PATH.exists():
            return _write_link_icon_state_unlocked(default_link_icon_state())
        try:
            raw = json.loads(LINK_ICON_STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return default_link_icon_state()
        if not isinstance(raw, dict):
            return default_link_icon_state()
        return cascade_link_icon_state(raw)


def save_link_icon_state(state):
    with LINK_ICON_STATE_LOCK:
        return _write_link_icon_state_unlocked(state)


FLOWS_PATH = Path(__file__).resolve().with_name("flows.json")
FLOWS_LOCK = threading.Lock()
FLOW_NAME_MAX = 20
FLOW_RESERVED_NAMES = ("空白項目", "標準示範")
FLOW_SPEED_MIN = 1
FLOW_SPEED_MAX = 15
# 依 V3 文件，未在 1.5.13 驗證
JOINT_MOVE_ACCEL = 30
JOINT_MOVE_RECV_TIMEOUT_SEC = 30.0


def build_joint_move_command(joints, speed):
    """依 V3 文件，未在 1.5.13 驗證。只組這 5 個欄位，角度單位是度。"""
    return {
        "cmdName": "joint_move",
        "relFlag": 0,
        "jointPosition": [float(value) for value in joints[:6]],
        "speed": int(speed),
        "accel": JOINT_MOVE_ACCEL,
    }


def build_flow_stop_command():
    """沿用本專案既有 stop_program。未驗證 1.5.13 能否停止 joint_move。"""
    return {"cmdName": "stop_program"}


def normalize_flow_name(name):
    return str(name or "").strip()


def flow_name_error(name, existing_names):
    text = normalize_flow_name(name)
    if not text:
        return "流程名稱不可空白"
    if len(text) > FLOW_NAME_MAX:
        return "流程名稱最多 20 字"
    taken = set(FLOW_RESERVED_NAMES)
    for item in existing_names or []:
        taken.add(normalize_flow_name(item))
    if text in taken:
        return "流程名稱不能重覆"
    return ""


def _clean_flow_joints(joints):
    if not isinstance(joints, list) or len(joints) < 6:
        return None
    cleaned = []
    for value in joints[:6]:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if number != number:
            return None
        cleaned.append(number)
    return cleaned


def load_flows():
    """Missing or damaged flows.json is an empty list."""
    with FLOWS_LOCK:
        if not FLOWS_PATH.exists():
            return []
        try:
            raw = json.loads(FLOWS_PATH.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return []
        items = raw.get("flows") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return []
        flows = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = normalize_flow_name(item.get("name"))
            joints = _clean_flow_joints(item.get("joints"))
            if not name or joints is None:
                continue
            flows.append({
                "name": name,
                "joints": joints,
                "created_at": str(item.get("created_at") or ""),
            })
        return flows


def find_flow(name):
    wanted = normalize_flow_name(name)
    for item in load_flows():
        if item["name"] == wanted:
            return item
    return None


def save_flow(name, joints, real_mode=False):
    flows = load_flows()
    error = flow_name_error(name, [item["name"] for item in flows])
    if error:
        return {"ok": False, "message": error, "flows": flows}
    cleaned = _clean_flow_joints(joints)
    if cleaned is None:
        return {"ok": False, "message": "角度讀數無效", "flows": flows}
    if real_mode and not ROBOT.refresh_status_joints():
        return {"ok": False, "message": "角度讀數無效", "flows": flows}
    record = {
        "name": normalize_flow_name(name),
        "joints": cleaned,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    flows.append(record)
    with FLOWS_LOCK:
        FLOWS_PATH.write_text(
            json.dumps({"flows": flows}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return {"ok": True, "message": "", "flow": record, "flows": flows}


def flow_target_limit_error(robot, joints):
    for index, value in enumerate(joints[:6]):
        limits = robot._joint_limits_deg(index)
        if limits is None:
            return "目標角度超出關節限位"
        low, high = limits
        if value < low or value > high:
            return "目標角度超出關節限位"
    return ""


def parse_flow_speed(value):
    try:
        speed = int(value)
    except (TypeError, ValueError):
        return None
    if speed < FLOW_SPEED_MIN or speed > FLOW_SPEED_MAX:
        return None
    return speed


def read_status_port(ip, timeout=STATUS_READ_TIMEOUT_SEC):
    """Short read of status port 10000. Sends no command and does not keep the socket."""
    sock = socket.socket()
    sock.settimeout(timeout)
    packet = None
    raw_text = ""
    try:
        sock.connect((ip, STATUS_PORT))
        buffer = b""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw, buffer = take_json(buffer)
            if raw is not None:
                raw_text = raw.decode("utf-8", "replace")
                packet = json.loads(raw_text)
                if isinstance(packet, dict) and ("powered_on" in packet or "enabled" in packet):
                    break
                packet = None
                continue
            remain = deadline - time.monotonic()
            if remain <= 0:
                break
            sock.settimeout(remain)
            chunk = sock.recv(65536)
            if not chunk:
                break
            buffer += chunk
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        packet = None
        raw_text = ""
    finally:
        try:
            sock.close()
        except OSError:
            pass
    if not isinstance(packet, dict):
        return {"ok": False, "powered_on": None, "enabled": None, "raw": raw_text}
    return {
        "ok": True,
        "powered_on": packet.get("powered_on") if "powered_on" in packet else None,
        "enabled": packet.get("enabled") if "enabled" in packet else None,
        "raw": raw_text,
    }


def _status_flag_on(value):
    return value in (1, True, "1")


def persist_link_icon_state_from_runtime():
    """Save the four icon flags from the current Wi-Fi and long-connection result."""
    try:
        wifi = wifi_current()
    except (OSError, subprocess.TimeoutExpired):
        wifi = {"connected": False, "name": "", "cab_ip": ""}
    snap = ROBOT.snapshot()
    network = bool(wifi.get("connected") and wifi.get("name"))
    cabinet = bool(network and snap.get("connected"))
    powered_value = snap.get("powered")
    enabled_value = snap.get("enabled")
    cab_ip = str(snap.get("ip") or wifi.get("cab_ip") or "")
    if cabinet and cab_ip and (powered_value is None or enabled_value is None):
        status = read_status_port(cab_ip)
        if status.get("ok"):
            if powered_value is None:
                powered_value = status.get("powered_on")
            if enabled_value is None:
                enabled_value = status.get("enabled")
    powered = cabinet and _robot_powered_is_on(powered_value)
    enabled = powered and _robot_enabled_is_on(enabled_value)
    return save_link_icon_state(
        {
            "network": network,
            "cabinet": cabinet,
            "power": powered,
            "enable": enabled,
            "wifi_name": str(wifi.get("name") or "") if network else "",
            "cabinet_ip": cab_ip if network else "",
        }
    )


def run_link_check():
    """Read baseline, probe live links, overwrite the file, and do not open a long connection."""
    baseline = load_link_icon_state()
    live = {
        "network": False,
        "cabinet_reachable": False,
        "cabinet": False,
        "power": False,
        "enable": False,
        "power_known": False,
        "enable_known": False,
        "wifi_name": "",
        "cabinet_ip": "",
        "status_raw": "",
        "version_raw": "",
    }
    unknown = False
    message = ""
    try:
        wifi = wifi_current()
    except (OSError, subprocess.TimeoutExpired) as error:
        wifi = {"ok": False, "connected": False, "name": "", "cab_ip": "", "message": str(error)}
        unknown = True
        message = "未知"
    if wifi.get("ok") is False and not wifi.get("connected"):
        unknown = True
        message = "未知"
    network = bool(wifi.get("connected") and wifi.get("name"))
    live["network"] = network
    live["wifi_name"] = str(wifi.get("name") or "") if network else ""
    live["cabinet_ip"] = str(wifi.get("cab_ip") or "") if network else ""
    snap = ROBOT.snapshot()
    live["cabinet"] = bool(network and snap.get("connected"))
    if live["cabinet"] and snap.get("ip"):
        live["cabinet_ip"] = str(snap.get("ip"))
    if network and live["cabinet_ip"]:
        try:
            if snap.get("connected") and snap.get("ip") == live["cabinet_ip"]:
                info = ROBOT.query_linked_cabinet_info("run_link_check")
            else:
                info = _query_cabinet_info(live["cabinet_ip"])
            live["version_raw"] = str((info or {}).get("version_raw") or "")
            live["cabinet_reachable"] = bool(info) and str((info or {}).get("errorSource") or "") != "local"
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            live["cabinet_reachable"] = False
        status = read_status_port(live["cabinet_ip"])
        live["status_raw"] = str(status.get("raw") or "")
        if snap.get("connected"):
            ROBOT.ensure_status()
        if status.get("ok") and status.get("powered_on") is not None:
            live["power_known"] = True
            live["power"] = _status_flag_on(status.get("powered_on"))
        if status.get("ok") and status.get("enabled") is not None:
            live["enable_known"] = True
            live["enable"] = bool(live["power"]) and _status_flag_on(status.get("enabled"))
        if not live["power_known"] or not live["enable_known"]:
            unknown = True
            message = "未知"
    elif network:
        unknown = True
        message = "未知"
    saved = cascade_link_icon_state(
        {
            "network": live["network"],
            "cabinet": live["cabinet"],
            "power": bool(live["cabinet"] and live["power_known"] and live["power"]),
            "enable": bool(live["cabinet"] and live["enable_known"] and live["enable"]),
            "wifi_name": live["wifi_name"],
            "cabinet_ip": live["cabinet_ip"],
        }
    )
    if unknown:
        # 實查失敗或逾時：四項存 false，畫面顯示未知。
        saved = cascade_link_icon_state(default_link_icon_state())
        message = "未知"
    changed = any(bool(baseline.get(key)) != bool(saved.get(key)) for key in ("network", "cabinet", "power", "enable"))
    identity_changed = False
    if baseline.get("wifi_name") and live["wifi_name"] and baseline.get("wifi_name") != live["wifi_name"]:
        identity_changed = True
    if baseline.get("cabinet_ip") and live["cabinet_ip"] and baseline.get("cabinet_ip") != live["cabinet_ip"]:
        identity_changed = True
    saved = save_link_icon_state(saved)
    if identity_changed and not message:
        message = "網絡名稱或電控柜 IP 與上次不同，已以實查覆寫"
    return {
        "ok": not unknown,
        "unknown": unknown,
        "changed": changed,
        "identityChanged": identity_changed,
        "message": message or ("未知" if unknown else ""),
        "baseline": baseline,
        "live": live,
        "saved": saved,
        "connected": bool(snap.get("connected")),
        "powered": live["power"] if live["power_known"] else None,
        "enabled": live["enable"] if live["enable_known"] else None,
        "enableKnown": bool(live["enable_known"]),
    }


ROBOT = RobotLink()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def end_json(self, payload, code=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            ROBOT.refresh_status_joints()
            self.end_json(ROBOT.snapshot())
        elif path == "/api/wifi":
            self.end_json(wifi_networks())
        elif path == "/api/wifi/current":
            self.end_json(wifi_current())
        elif path == "/api/cabinets":
            self.end_json(cabinets_nearby())
        elif path == "/api/link-icon-state":
            self.end_json(load_link_icon_state())
        elif path == "/api/link-check":
            self.end_json(run_link_check())
        elif path == "/api/flows":
            self.end_json({"ok": True, "flows": load_flows()})
        else:
            self.end_json({"message": "找不到"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        body = self.read_body()
        if path == "/api/wifi/connect":
            result = wifi_connect(str(body.get("name", "")))
            if result.get("ok") and result.get("connected"):
                persist_link_icon_state_from_runtime()
            self.end_json(result)
        elif path == "/api/wifi/disconnect":
            result = wifi_disconnect()
            if result.get("ok") and not result.get("connected"):
                persist_link_icon_state_from_runtime()
            self.end_json(result)
        elif path == "/api/connect":
            result = ROBOT.connect(str(body.get("ip", "")))
            if result.get("connected"):
                persist_link_icon_state_from_runtime()
            self.end_json(result)
        elif path == "/api/disconnect":
            result = ROBOT.disconnect()
            persist_link_icon_state_from_runtime()
            self.end_json(result)
        elif path == "/api/cab-error/ack":
            self.end_json(ROBOT.acknowledge_cab_error())
        elif path == "/api/cab-error/refresh":
            info = ROBOT.refresh_cab_error_snapshot()
            if info is None:
                self.end_json(
                    {
                        "ok": False,
                        "message": "未連接電控柜",
                        "hasCabError": False,
                        "cabErrorSource": "",
                        "cabErrorCode": "",
                        "cabErrorMsg": "",
                    },
                    400,
                )
            else:
                self.end_json(
                    {
                        "ok": True,
                        "message": "",
                        "hasCabError": cabinet_has_error(info),
                        "cabErrorSource": str(info.get("errorSource") or ""),
                        "cabErrorCode": "" if info.get("errorCode") is None else str(info.get("errorCode")),
                        "cabErrorMsg": info.get("errorMsg") if info.get("errorMsg") is not None else "",
                    }
                )
        elif path == "/api/power":
            action = str(body.get("action", "")).strip().lower()
            if action == "on":
                state, code = ROBOT.power_on()
                if code == 200:
                    persist_link_icon_state_from_runtime()
                self.end_json(state, code)
            elif action == "off":
                state, code = ROBOT.power_off()
                if code == 200:
                    persist_link_icon_state_from_runtime()
                self.end_json(state, code)
            else:
                state = ROBOT.snapshot()
                state["message"] = "僅支援 action=on 或 action=off"
                state["fault"] = True
                self.end_json(state, 400)
        elif path == "/api/enable":
            action = str(body.get("action", "")).strip().lower()
            if action == "on":
                state, code = ROBOT.enable_robot()
                if code == 200:
                    persist_link_icon_state_from_runtime()
                self.end_json(state, code)
            else:
                state = ROBOT.snapshot()
                state["message"] = "僅支援 action=on；斷能請用 /api/disable"
                state["fault"] = True
                self.end_json(state, 400)
        elif path == "/api/disable":
            state, code = ROBOT.disable_robot()
            if code == 200:
                persist_link_icon_state_from_runtime()
            self.end_json(state, code)
        elif path == "/api/jog":
            state, code = ROBOT.api_jog(body.get("joint"), body.get("direction"), body.get("holdSec"))
            self.end_json(state, code)
        elif path == "/api/stop":
            state, code = ROBOT.api_stop(body.get("joint"))
            self.end_json(state, code)
        elif path == "/api/flows":
            result = save_flow(body.get("name"), body.get("joints"), bool(body.get("realMode")))
            self.end_json(result, 200 if result.get("ok") else 400)
        elif path == "/api/flow/execute":
            state, code = ROBOT.execute_flow(body.get("name"), body.get("speed"))
            self.end_json(state, code)
        elif path == "/api/flow/stop":
            state, code = ROBOT.stop_flow()
            self.end_json(state, code)
        else:
            self.end_json({"message": "找不到"}, 404)


if __name__ == "__main__":
    ROBOT.start_status_watch()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("Device bridge http://%s:%s" % (HOST, PORT), flush=True)
    server.serve_forever()
