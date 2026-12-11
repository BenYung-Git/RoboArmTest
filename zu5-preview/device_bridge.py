"""本機聯接服務。只聽 127.0.0.1:8766，由 Device 面板呼叫。"""
import ctypes
import json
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


def _query_cabinet_info(ip, timeout=1.2):
    sock = socket.socket()
    sock.settimeout(timeout)
    try:
        sock.connect((ip, COMMAND_PORT))
        payload = json.dumps({"cmdName": "get_version"}, separators=(",", ":")).encode("utf-8")
        sock.sendall(payload)
        buffer = b""
        reply = None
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
    except (OSError, json.JSONDecodeError):
        return None
    finally:
        try:
            sock.close()
        except OSError:
            pass
    info = {
        "name": "電控柜",
        "ip": ip,
        "robot_id": "",
        "robot_name": "",
        "version": "",
        "version_raw": "",
        "status": _cabinet_status(ip),
    }
    if reply is not None:
        info["version_raw"] = json.dumps(reply, ensure_ascii=False, separators=(",", ":"))
    if not reply or str(reply.get("errorCode", "1")) != "0":
        return info
    info["robot_id"] = _first_text(reply, "robot_id", "robotId", "serial", "serial_number", "sn")
    info["robot_name"] = _first_text(reply, "robot_name", "robotName", "name")
    info["version"] = _first_text(reply, "version", "controller_version", "controllerVersion")
    return info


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

    def probe_open(ip):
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
        info = _query_cabinet_info(ip)
        if not info:
            return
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
        found.append({
            "name": "電控柜",
            "ip": gateway,
            "robot_id": "",
            "robot_name": "",
            "version": "",
            "status": _cabinet_status(gateway),
        })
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
        self.command = None
        self.status = None
        self.ip = ""
        self.message = "未連接"
        self.fault = False
        self.error_code = ""
        self.error_msg = ""
        self.joints = [None] * 6
        self.powered = None
        self.enabled = None
        self.estop = None
        self.stop_status = threading.Event()

    def snapshot(self):
        with self.lock:
            return {
                "connected": self.command is not None,
                "fault": self.fault,
                "ip": self.ip,
                "message": self.message,
                "errorCode": self.error_code,
                "errorMsg": self.error_msg,
                "read_only": True,
                "joints": self.joints[:],
                "powered": self.powered,
                "enabled": self.enabled,
                "estop": self.estop,
            }

    def close_all(self, message, fault):
        self.stop_status.set()
        for sock in (self.command, self.status):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self.command = None
        self.status = None
        self.ip = ""
        self.joints = [None] * 6
        self.powered = None
        self.enabled = None
        self.estop = None
        self.message = message
        self.fault = fault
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
            command.settimeout(2)
            try:
                command.connect((ip, COMMAND_PORT))
                self.command = command
                self.ip = ip
                reply = self.transact({"cmdName": "get_joint_pos"})
            except OSError as error:
                try:
                    command.close()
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
            self.message = "已聯接 " + ip
            self.fault = False
            self.error_code = "0"
            self.error_msg = ""
            self.open_status(ip)
        return self.snapshot()

    def open_status(self, ip):
        self.stop_status = threading.Event()
        try:
            status = socket.socket()
            status.settimeout(2)
            status.connect((ip, STATUS_PORT))
            status.settimeout(1)
            self.status = status
        except OSError:
            self.status = None
            return
        threading.Thread(target=self.read_status, daemon=True).start()

    def read_status(self):
        buffer = b""
        while not self.stop_status.is_set():
            try:
                chunk = self.status.recv(65536)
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
        if self.status is not None and not self.stop_status.is_set():
            with self.lock:
                try:
                    self.status.close()
                except OSError:
                    pass
                self.status = None

    def apply_status(self, packet):
        joints = packet.get("joint_actual_position") or packet.get("joint_position")
        with self.lock:
            if isinstance(joints, list) and len(joints) >= 6:
                self.joints = [float(value) for value in joints[:6]]
            if "powered_on" in packet:
                self.powered = packet.get("powered_on")
            if "enabled" in packet:
                self.enabled = packet.get("enabled")
            if "emergency_stop" in packet:
                self.estop = packet.get("emergency_stop")
            if self.command is not None:
                extra = []
                if self.powered in (0, False):
                    extra.append("未上電")
                if self.enabled in (0, False):
                    extra.append("未使能")
                if self.estop not in (None, 0, False):
                    extra.append("急停")
                suffix = (" · " + "、".join(extra)) if extra else ""
                self.message = "已聯接 " + self.ip + suffix
                self.fault = bool(extra)

    def transact(self, command):
        payload = json.dumps(command, separators=(",", ":")).encode("utf-8")
        self.command.sendall(payload)
        buffer = b""
        while True:
            raw, buffer = take_json(buffer)
            if raw is not None:
                return json.loads(raw.decode("utf-8"))
            chunk = self.command.recv(65536)
            if not chunk:
                raise OSError("控制器已關閉連線")
            buffer += chunk

    def send(self, command):
        with self.lock:
            if self.command is None:
                self.message = "未連接"
                self.fault = True
                return self.snapshot()
            try:
                reply = self.transact(command)
            except (OSError, json.JSONDecodeError):
                self.close_all("連線已中斷", True)
                return self.snapshot()
            if not reply or str(reply.get("errorCode", "1")) != "0":
                detail = ""
                if reply:
                    detail = reply.get("errorMsg") or str(reply.get("errorCode"))
                self.message = "指令未執行" + (("：" + detail) if detail else "")
                self.fault = True
            else:
                self.message = "已聯接 " + self.ip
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
            "jogvel": direction * JOG_SPEED,
        })

    def stop(self, joint):
        if joint in range(6):
            return self.send({"cmdName": "jog", "jog_mode": 0, "coord_map": 1, "jnum": joint})
        return self.send({"cmdName": "stop_program"})

    def disconnect(self):
        with self.lock:
            self.close_all("未連接", False)
        return self.snapshot()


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
            self.end_json(ROBOT.snapshot())
        elif path == "/api/wifi":
            self.end_json(wifi_networks())
        elif path == "/api/wifi/current":
            self.end_json(wifi_current())
        elif path == "/api/cabinets":
            self.end_json(cabinets_nearby())
        else:
            self.end_json({"message": "找不到"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        body = self.read_body()
        if path == "/api/wifi/connect":
            self.end_json(wifi_connect(str(body.get("name", ""))))
        elif path == "/api/wifi/disconnect":
            self.end_json(wifi_disconnect())
        elif path == "/api/connect":
            self.end_json(ROBOT.connect(str(body.get("ip", ""))))
        elif path == "/api/disconnect":
            self.end_json(ROBOT.disconnect())
        elif path == "/api/jog" or path == "/api/stop":
            state = ROBOT.snapshot()
            state["message"] = "只讀模式"
            state["fault"] = True
            self.end_json(state, 403)
        else:
            self.end_json({"message": "找不到"}, 404)


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("Device bridge http://%s:%s" % (HOST, PORT), flush=True)
    server.serve_forever()
