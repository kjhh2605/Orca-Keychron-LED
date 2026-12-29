#!/usr/bin/python3
"""Read-only status for the installed menu app. Never opens a keyboard."""
import ctypes
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time


STATUS = Path.home() / "Library/Application Support/Orca LED/runtime/status.json"
NAMES = {"running": "진행", "waiting": "질문·승인 대기", "complete": "완료",
         "complete_seen": "완료(확인함)", "idle": "대기", "error": "오류"}


def secure_input():
    """Report only the name of the process holding Secure Event Input, if known."""
    try:
        enabled = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon").IsSecureEventInputEnabled
        enabled.restype = ctypes.c_bool
        if not enabled():
            return False, ""
    except (OSError, AttributeError):
        return None, ""
    try:
        data = subprocess.check_output(["/usr/sbin/ioreg", "-l", "-w", "0", "-d", "1"], timeout=2)
        pids = set(re.findall(br'"kCGSSessionSecureInputPID"=([1-9]\d*)', data))
        if len(pids) == 1:
            exe = subprocess.check_output(["/bin/ps", "-p", pids.pop().decode(), "-o", "comm="],
                                          text=True, timeout=2, stderr=subprocess.DEVNULL)
            return True, "".join(c for c in Path(exe.strip()).name if c.isprintable())[:64]
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return True, ""


def describe(data, now, secure, owner):
    def fresh(stamp, limit=6):
        return type(stamp) in (float, int) and math.isfinite(stamp) and -2 <= now - stamp < limit

    lines = []
    if secure:
        lines.append("보안 입력 켜짐" + (" · " + owner if owner else "") + " · 키보드 전송이 제한될 수 있습니다.")
    transport = data.get("transport")
    if transport == "stopped" or not fresh(data.get("updated_at")):
        return lines + ["최근 연동 기록이 없습니다. Orca LED 메뉴의 연결 상태를 확인하세요."]
    snap = data.get("snapshot")
    if isinstance(snap, dict) and snap.get("supported") and fresh(snap.get("captured_at")):
        rows = snap.get("slots")
        keys = [f"F{row['index']} {NAMES.get(row.get('state_name'), '확인 불가')}"
                for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)
                and row.get("id") and type(row.get("index")) is int and 1 <= row["index"] <= 12]
        lines.append("  /  ".join(keys) or "배정된 세션이 없습니다.")
    else:
        lines.append("Orca의 현재 세션 상태를 확인할 수 없습니다.")
    if transport == "host_writes_accepted_unverified" and fresh(data.get("last_host_write_at"), 15):
        lines.append("Mac에서 전송했습니다. Bluetooth 수신 여부는 키보드에서 확인하세요.")
    elif transport == "disconnected_or_error" and "0xe00002e2" in str(data.get("error")):
        lines.append("macOS에서 전송을 거부했습니다. " + (
            "보안 입력을 마친 뒤 약 10초 기다리세요." if secure else "자동 재전송 중입니다."))
    elif transport == "disconnected_or_error":
        lines.append("전송 오류가 있습니다. 메뉴에서 연결·권한 확인…을 여세요.")
    else:
        lines.append("전송 대기 중입니다.")
    return lines


def main():
    previous = None
    print("Orca LED  ·  설치된 앱의 연결 진단  ·  종료는 Control+C")
    while True:
        try:
            data = json.loads(STATUS.read_text())
        except (OSError, ValueError):
            data = {}
        secure, owner = secure_input()
        lines = describe(data if isinstance(data, dict) else {}, time.time(), secure, owner)
        if lines != previous:
            print(time.strftime("\n%H:%M:%S"), *lines, sep="\n", flush=True)
            previous = lines
        if "--once" in sys.argv:
            return
        time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
