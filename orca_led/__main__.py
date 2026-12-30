import argparse
from contextlib import ExitStack
import json
import signal
import sys
import threading
import time
from pathlib import Path
from . import protocol
from .controller import Controller, atomic_json
from .native import NativeClient, BluetoothWriter
from .lock import DeviceLock


def connection_options(parser):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sessions", action="store_true", help="Map local Orca sessions directly (default)")
    mode.add_argument("--ui-snapshot", type=Path, help="Legacy workspace mode using a live UI file")
    mode.add_argument("--cdp-port", type=int, help="Legacy workspace mode using Orca's debugging port")


def orca_client(args):
    from .orca import LocalUIFileProvider, OrcaClient
    if args.ui_snapshot is not None:
        return OrcaClient(ui_provider=LocalUIFileProvider(args.ui_snapshot))
    if args.cdp_port is not None:
        from .cdp_ui import CDPUIProvider
        return OrcaClient(ui_provider=CDPUIProvider(port=args.cdp_port))
    from .orca_compat import OrcaBundle
    from .sessions import SessionClient
    status = args.status_file if args.command == "run" else None
    cache = status.with_name("user-sessions.json") if status else None
    policy = (status.parent if status else Path("runtime")) / "session-compat.json"
    return SessionClient(installed_version=OrcaBundle().version, cache=cache, previous_status=status,
                         local_policy=policy)


def verify_sessions():
    from .orca_compat import OrcaBundle
    from .sessions import SessionClient, can_verify_session
    version = OrcaBundle().version
    snapshot = SessionClient(installed_version=version).snapshot()
    if not snapshot["supported"]:
        print("Orca를 실행하고 업데이트 후 다시 열었는지 확인하세요. (" + snapshot["reason"] + ")")
        return 1
    if not can_verify_session(snapshot):
        print("Orca 창을 하나만 열고 F키가 배정된 세션 탭을 선택한 뒤 다시 시도하세요.")
        return 2
    atomic_json(Path("runtime/session-compat.json"), {"schema": 1, "verified_session_versions": [version]})
    print(f"Orca {version} · 세션 모드에서 F키 이동을 사용할 수 있습니다.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Orca × Keychron K10 Pro")
    parser.add_argument("--helper", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("verify-sessions", help="Verify the active session and save this Orca version locally")
    sub.add_parser("devices", help="Read-only keyboard and permission diagnostics")
    usb = sub.add_parser("verify-usb", help="Query the custom firmware identity over USB")
    usb.add_argument("--receipt-file", type=Path, help="Also record USB theme capability")
    verify_theme = sub.add_parser("verify-theme", help="Query USB theme support and save a local capability receipt")
    verify_theme.add_argument("--receipt-file", type=Path, default=Path("runtime/theme-firmware.json"))
    usb_demo = sub.add_parser("usb-demo", help="Send and read back a test map on verified custom USB firmware")
    usb_demo.add_argument("--brightness", type=int, default=72)
    orca_status = sub.add_parser("orca-status", help="Read actual Orca integration diagnostics")
    connection_options(orca_status)
    demo = sub.add_parser("demo", help="Encode or send a 12-key LED test frame")
    demo.add_argument("--write", action="store_true", help="Send to an already flashed keyboard")
    demo.add_argument("--firmware-installed", action="store_true")
    demo.add_argument("--brightness", type=int, default=72)
    demo.add_argument("--hold-seconds", type=int, default=0, help="Maintain the visual test for up to 600 seconds, then restore lighting")
    demo.add_argument("--high-ms", type=int, default=150)
    demo.add_argument("--low-ms", type=int, default=100)
    demo.add_argument("--symbol-method", choices=["individual", "multiple", "transaction"], default="transaction")
    run = sub.add_parser("run", help="Run foreground bridge; Ctrl+C to stop")
    run.add_argument("--firmware-installed", action="store_true")
    connection_options(run)
    run.add_argument("--status-file", type=Path, default=Path("runtime/status.json"))
    run.add_argument("--theme-file", type=Path, help="Theme JSON; default: theme.json beside the status file")
    run.add_argument("--brightness", type=int, default=72)
    run.add_argument("--high-ms", type=int, default=120)
    run.add_argument("--low-ms", type=int, default=80)
    args = parser.parse_args()
    if getattr(args, "receipt_file", None) and args.helper is None:
        parser.error("Recording theme support requires --helper pointing to a helper with theme query support")
    if args.command == "demo" and not 0 <= args.hold_seconds <= 600:
        parser.error("--hold-seconds must be between 0 and 600")
    if args.command == "demo" and not args.write:
        data = protocol.snapshot([2,3,4,5,1,6,2,3,4,5,1,0], args.brightness)
        print(json.dumps({"mode":"dry_run", "packet":list(data), "symbols":protocol.symbols(data),
                          "estimated_wire_seconds":(len(protocol.symbols(data))*(args.high_ms+args.low_ms)+args.low_ms)/1000}, indent=2))
        return 0
    if args.command in ("run", "demo") and not args.firmware_installed:
        parser.error("Install and verify this project's firmware first; then use --firmware-installed. Stock firmware is unsupported.")
    if args.command == "verify-sessions":
        return verify_sessions()
    if args.command == "orca-status":
        print(json.dumps(orca_client(args).snapshot(), ensure_ascii=False, indent=2))
        return 0
    stack = ExitStack()
    try:
        if args.command in ("run", "demo", "usb-demo", "verify-usb", "verify-theme"):
            stack.enter_context(DeviceLock())
        native = NativeClient(args.helper)
        stack.callback(native.close)
        if args.command == "devices":
            print(json.dumps({"devices":native.call("devices"),"permissions":native.call("permissions"),"session":native.call("session")}, ensure_ascii=False, indent=2))
        elif args.command in ("verify-usb", "usb-demo", "verify-theme"):
            devices = native.call("devices")["devices"]
            targets = [d for d in devices if d.get("vendor_id") == 0x3434 and d.get("product_id") == 0x02A0
                       and d.get("transport") == "USB" and d.get("usage_page") == 0xFF60]
            if len(targets) != 1:
                raise RuntimeError("Connect exactly one K10 Pro ANSI RGB by USB in Cable mode.")
            native.call("open", product_id=0x02A0, transport="USB", registry_id=targets[0]["registry_id"])
            result = native.call("query")
            if getattr(args, "receipt_file", None):
                if (result.get("firmware_verified") is not True or type(result.get("version")) is not int
                        or result["version"] != 1 or result.get("transport") != "USB"):
                    raise RuntimeError("The USB reply did not verify this project's OL v1 firmware.")
                level = result.get("theme_protocol")
                if type(level) is not int or level not in (1, 2):
                    level = 0  # Invalidate any earlier USB receipt.
                atomic_json(args.receipt_file, {"schema": 1, "theme_protocol": level,
                    "verified_via": "usb_query", "verified_at": time.time(),
                    "vendor_id": 0x3434, "product_id": 0x02A0})
                result["receipt_file"] = str(args.receipt_file)
                if args.command == "verify-theme" and not level:
                    raise RuntimeError("This keyboard did not confirm theme protocol 1 or 2. Use the theme firmware and a newly built helper.")
            if args.command == "usb-demo":
                desired = [2,3,4,5,1,6,2,3,4,5,1,0]
                native.call("raw", bytes=protocol.raw_report(protocol.snapshot(desired, args.brightness)))
                result = native.call("query")
                if result.get("states") != desired or not result.get("mode_active"):
                    raise RuntimeError("USB write was not confirmed by the keyboard's state reply.")
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "demo":
            native.call("open", product_id=0x02A0, transport="Bluetooth")
            stop = threading.Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            writer = BluetoothWriter(native, args.high_ms, args.low_ms, stop, args.symbol_method)
            try:
                started = time.monotonic()
                writer.send(protocol.snapshot([2,3,4,5,1,6,2,3,4,5,1,0], args.brightness))
                print(json.dumps({"host_writes_accepted": True, "device_acknowledged": False,
                                  "full_frame_seconds": round(time.monotonic()-started, 3),
                                  "hold_seconds": args.hold_seconds}), flush=True)
                deadline = time.monotonic() + args.hold_seconds
                while args.hold_seconds and time.monotonic() < deadline:
                    if stop.wait(min(5, max(0, deadline-time.monotonic()))):
                        break
                    if time.monotonic() < deadline:
                        writer.send(protocol.heartbeat())
            except InterruptedError:
                pass
            finally:
                if args.hold_seconds or stop.is_set():
                    BluetoothWriter(native, args.high_ms, args.low_ms, symbol_method=args.symbol_method).send(protocol.disable())
        elif args.command == "run":
            permissions = native.call("permissions")
            if not permissions.get("input_monitoring") or not permissions.get("accessibility"):
                raise RuntimeError("Grant Input Monitoring and Accessibility to the native helper in macOS settings before running the bridge.")
            orca = orca_client(args)
            initial = orca.snapshot()
            if not initial.get("supported"):
                raise RuntimeError(initial.get("reason", "Orca state unavailable"))
            controller = Controller(orca, native, args.status_file, args.brightness, args.high_ms, args.low_ms, args.theme_file)
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: controller.stop.set())
            controller.run()
        return 0
    finally:
        stack.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"Orca LED: {exc}", file=sys.stderr)
        sys.exit(1)
