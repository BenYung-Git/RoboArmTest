@echo off
cd /d "%~dp0"
start "Zu 5 Device" /MIN py -3 device_bridge.py
start "" "http://127.0.0.1:8765/"
py -3 -m http.server 8765 --bind 127.0.0.1
