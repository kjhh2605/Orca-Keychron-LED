import AppKit

// The menu is tested without a bridge, HID access, or permission prompts.
final class Helper {
    var grants: [String: Bool] = [:]
    var requests: [[String: Any]] = []
    var grantOnRequest = false
    func permissions() -> [String: Any] { grants }
    func discover() throws -> [String] { [] }
    func describe(_ value: String) -> [String: Any] { fatalError() }
    func sessionStatus() -> [String: Any] { fatalError() }
    func dispatch(_ operation: [String: Any]) throws -> [String: Any] {
        precondition(operation["op"] as? String == "request-permissions")
        requests.append(operation)
        if grantOnRequest {
            for key in operation.keys where key != "op" { grants[key] = true }
        }
        return permissions()
    }
    func shutdown() { fatalError() }
}
func transport(_ value: String) -> String { fatalError() }

_ = NSApplication.shared
typealias Check = StatusAppDelegate.Check
let app = StatusAppDelegate(helper: Helper())
app.connection = .sessions
app.brightness = 72
app.startedAt = 90
let menu = app.menu
let longTitle = String(repeating: "길이가 아주 긴 세션 이름 ", count: 10) + "끝"
func render(_ count: Int, running: Bool = true, captured: Double = 100, verified: Bool = true,
            transport: String = "host_writes_accepted_unverified", checks: [Check] = []) {
    let slots: [[String: Any]] = (1...12).map { key in
        if key > count { return ["index": key, "id": NSNull(), "label": "", "state": 0] }
        return ["index": key, "id": String(key), "label": key == 1 ? longTitle : "세션 \(key)",
                "state": key == 4 ? 3 : key == 5 ? 5 : 2]
    }
    let snapshot: [String: Any] = ["supported": true, "app_running": true, "captured_at": captured,
                                    "compatibility": verified ? "verified" : "unverified",
                                    "selected_id": "2", "slots": slots]
    let status: [String: Any] = ["updated_at": 100.0, "transport": transport, "snapshot": snapshot]
    app.populateMenu(status: status, checks: checks, running: running, now: 100)
}
func find(_ title: String, in parent: NSMenu = menu) -> NSMenuItem? {
    parent.items.first { $0.title.hasPrefix(title) }
}
func keys(_ parent: NSMenu) -> [NSMenuItem] { parent.items.filter { $0.title.hasPrefix("F") } }

for count in 0...12 {
    render(count)
    precondition(menu.items.first?.title == "LED 연동 중")
    precondition(keys(menu).count == min(3, count))
    precondition(menu.size.width < 400 && menu.size.height < 425)
    precondition(find("연동 시작") == nil && find("연동 중지")?.isEnabled == true)
    let full = find("전체 배정")
    if count <= 3 {
        precondition(full == nil)
    } else {
        precondition(keys(full!.submenu!).count == count && full!.title.contains("질문·승인 대기 1"))
        precondition(full!.title.contains("오류 1") == (count >= 5))
    }
    if count > 0 { precondition(keys(menu)[0].toolTip == longTitle) }
    if count > 1 { precondition(keys(menu)[1].state == .on) }
}
precondition(find("LED 밝기")?.submenu?.items.filter { $0.action != nil }.map(\.tag) == [0, 72, 128, 192, 255])
precondition(find("Orca 연결")?.submenu?.items.filter { $0.action != nil }.map(\.tag) == [2, 1, 0])
let tools = find("연결 상태 및 문제 해결")!.submenu!
precondition(find("USB 펌웨어 확인", in: tools)?.isEnabled == false)
precondition(find("실행 기록 열기", in: tools)?.action == #selector(StatusAppDelegate.openLog))
precondition(find("색상과 효과 설정")?.action == #selector(StatusAppDelegate.openSettings))

for time in [94.0, 103.0] {
    render(4, captured: time)
    precondition(keys(menu).isEmpty && find("전체 배정") == nil)
    let old = keys(find("마지막 키 배정")!.submenu!)
    precondition(old.count == 4 && old.allSatisfy { $0.state == .off && $0.title.contains("확인 불가") })
}
render(3, running: false)
precondition(!menu.items.contains { $0.action == #selector(StatusAppDelegate.stopBridge) })
precondition(find("연동 시작")?.isEnabled == true)
precondition(find("USB 펌웨어 확인", in: find("연결 상태 및 문제 해결")!.submenu!)?.isEnabled == true)
render(3, verified: false)
precondition(find("LED만 연동 중") != nil && keys(menu).count == 3)
precondition(find("현재 버전 검증")?.action == #selector(StatusAppDelegate.verifyVersion))
app.verifyingVersion = true
render(3, verified: false)
precondition(find("현재 버전 검증 중")?.isEnabled == false)
app.verifyingVersion = false
app.connection = .cdp
render(3, verified: false)
precondition(find("현재 버전 검증") == nil)
app.connection = .sessions
render(3, transport: "disconnected_or_error", checks: [Check(kind: .keyboard, detail: "전송 실패", level: .error)])
precondition(find("Bluetooth 연결 확인 필요") != nil && keys(menu).isEmpty)
precondition(find("연결·권한 확인")?.action == #selector(StatusAppDelegate.showDiagnostics))

// Exercise real selectors, with both OS requests and Settings navigation intercepted.
var opened: [URL] = []
app.openPermissionPane = { opened.append($0); return true }
let destinations = ["accessibility": "Privacy_Accessibility", "input_monitoring": "Privacy_ListenEvent"]
for (ax, input, expected) in [(false, false, ["accessibility", "input_monitoring"]),
                              (false, true, ["accessibility"]), (true, false, ["input_monitoring"]),
                              (true, true, [])] {
    app.helper.grants = ["accessibility": ax, "input_monitoring": input]
    app.helper.requests = []
    opened = []
    app.waitingForPermissions = false
    precondition(app.permissionsReady() == expected.isEmpty)
    if !expected.isEmpty {
        app.prepareAndStart()
        app.prepareAndStart()
        precondition(app.waitingForPermissions && !app.starting && app.bridgeProcess == nil)
        precondition(find("연동 대기 취소")?.action == #selector(StatusAppDelegate.stopBridge) && find("연동 시작") == nil)
    } else {
        render(3, checks: [.permissions(app.helper.permissions())])
        precondition(menu.items.first?.title == "LED 연동 중")
    }
    precondition(app.helper.requests.isEmpty && opened.isEmpty)
    for parent in [menu, find("연결 상태 및 문제 해결")!.submenu!] {
        let buttons = parent.items.filter { $0.action == #selector(StatusAppDelegate.requestPermission(_:)) }
        precondition(buttons.compactMap { $0.representedObject as? String } == expected)
        for (button, key) in zip(buttons, expected) {
            let prior = opened.count
            parent.performActionForItem(at: parent.index(of: button))
            precondition(app.helper.requests.count == prior + 1 && opened.count == prior + 1)
            let request = app.helper.requests.last!
            precondition(request.count == 2 && request[key] as? Bool == true)
            precondition(opened.last?.absoluteString == "x-apple.systempreferences:com.apple.preference.security?" + destinations[key]!)
        }
    }
}
// A stale click must not request a newly granted permission or open another pane.
app.helper.grants = ["accessibility": false, "input_monitoring": true]
app.prepareAndStart()
let axButton = menu.items.first { $0.representedObject as? String == "accessibility" }!
app.helper.grants["accessibility"] = true
app.requestPermission(axButton)
precondition(opened.isEmpty && app.helper.requests.isEmpty)
app.helper.grants["accessibility"] = false
app.helper.grantOnRequest = true
app.requestPermission(axButton)
precondition(opened.isEmpty && app.permissionsReady())
app.refreshMenu()
precondition(find("손쉬운 사용") == nil && find("입력 모니터링") == nil)
print("Status menu tests passed")
