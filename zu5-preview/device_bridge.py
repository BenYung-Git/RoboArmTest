"""本機聯接服務。只聽 127.0.0.1:8766，由 Device 面板呼叫。"""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address

HOST = "127.0.0.1"
PORT = 8766
COMMAND_PORT = 10001
STATUS_PORT = 10000
JOG_SPEED = 10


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

    def connect(self, ip_text):
        try:
            ip = str(IPv4Address(ip_text.strip()))
        except ValueError:
            with self.lock:
                self.message = "IP 不正確"
                self.fault = True
            return self.snapshot()
        with self.lock:
            if self.command is not None:
                self.close_all("未連接", False)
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
                return self.snapshot()
            if not reply or str(reply.get("errorCode", "1")) != "0":
                detail = ""
                if reply:
                    detail = reply.get("errorMsg") or str(reply.get("errorCode"))
                self.close_all("控制器拒絕讀取角度" + (("：" + detail) if detail else ""), True)
                return self.snapshot()
            joints = reply.get("joint_pos") or reply.get("position")
            if isinstance(joints, list) and len(joints) >= 6:
                self.joints = [float(value) for value in joints[:6]]
            self.message = "已聯接 " + ip
            self.fault = False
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
            if self.command is not None:
                try:
                    self.transact({"cmdName": "stop_program"})
                except (OSError, json.JSONDecodeError):
                    pass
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
        if self.path.split("?", 1)[0] != "/api/state":
            self.end_json({"message": "找不到"}, 404)
            return
        self.end_json(ROBOT.snapshot())

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        body = self.read_body()
        if path == "/api/connect":
            self.end_json(ROBOT.connect(str(body.get("ip", ""))))
        elif path == "/api/disconnect":
            self.end_json(ROBOT.disconnect())
        elif path == "/api/jog":
            try:
                joint = int(body.get("joint"))
                direction = int(body.get("direction"))
            except (TypeError, ValueError):
                self.end_json({"connected": False, "fault": True, "message": "搖控參數不正確", "joints": []})
                return
            self.end_json(ROBOT.jog(joint, direction))
        elif path == "/api/stop":
            joint = body.get("joint")
            try:
                joint = int(joint) if joint is not None and joint != "" else None
            except (TypeError, ValueError):
                joint = None
            self.end_json(ROBOT.stop(joint))
        else:
            self.end_json({"message": "找不到"}, 404)


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print("Device bridge http://%s:%s" % (HOST, PORT), flush=True)
    server.serve_forever()
