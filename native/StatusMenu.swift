import AppKit

extension StatusAppDelegate {
    // Keep real F-key numbers even if a workspace snapshot has gaps.
    struct Assignment {
        let index: Int
        let title: String
        let state: Int
        let selected: Bool

        static func rows(_ snapshot: [String: Any]?, live: Bool) -> [Assignment] {
            let slots = snapshot?["slots"] as? [[String: Any]] ?? []
            return (1...12).compactMap { index -> Assignment? in
                guard let slot = slots.first(where: { $0["index"] as? Int == index }),
                      let id = slot["id"] as? String, !id.isEmpty else { return nil }
                let label = (slot["label"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                return Assignment(index: index, title: label.isEmpty ? "제목 없음" : label,
                                  state: live ? (slot["state"] as? Int ?? 6) : 6,
                                  selected: live && id == snapshot?["selected_id"] as? String)
            }
        }
    }

    private struct Summary {
        let level: Level
        let title: String
        let hint: String
        let shortcut: Selector?

        init(_ level: Level, _ title: String, _ hint: String, shortcut: Selector? = nil) {
            self.level = level
            self.title = title
            self.hint = hint
            self.shortcut = shortcut
        }
    }

    private func summary(checks: [Check], running: Bool, live: Bool, rows: [Assignment],
                         snapshot: [String: Any]?, error: String?) -> Summary {
        func check(_ kind: Check.Kind) -> Check? { checks.first { $0.kind == kind } }
        let diagnose = #selector(showDiagnostics)
        if checkingFirmware { return Summary(.warn, "USB 펌웨어 확인 중", "확인이 끝날 때까지 USB 연결을 유지하세요.") }
        if stopping { return Summary(.off, "연동을 중지하는 중…", "키보드를 기본 동작으로 되돌리고 있습니다.") }
        if let missing = check(.permissions)?.missingPermissions, let first = missing.first {
            let title = missing.count == 1 ? "\(first.name) 권한 필요" : "macOS 권한 2개 필요"
            let whereToAllow = missing.count == 1 ? "아래 설정" : "아래 두 설정"
            let hint = waitingForPermissions ? "\(whereToAllow)에서 Orca LED를 켜면 연동이 시작됩니다."
                                             : "\(whereToAllow)에서 Orca LED를 켜 주세요."
            return Summary(.warn, title, hint)
        }
        if preparingOrca || starting || waitingForPermissions {
            return Summary(.warn, "Orca에 연결하는 중…", preparingOrca ? lastMessage : "연동을 준비하고 있습니다.")
        }
        if check(.orca)?.level == .error {
            return Summary(.error, "Orca를 찾지 못했습니다", "응용 프로그램 폴더에 Orca를 설치하세요.", shortcut: diagnose)
        }
        guard running else {
            return Summary(.off, "연동 중지됨", lastMessage)
        }
        if check(.orca)?.level == .off && connection != .file {
            return Summary(.warn, "Orca 실행 필요", "Orca를 열고 연동이 다시 시작될 때까지 기다리세요.", shortcut: diagnose)
        }
        if let reading = check(.reading), reading.level == .error {
            return Summary(.error, "Orca 상태 확인 필요", reading.detail, shortcut: diagnose)
        }
        if check(.keyboard)?.level == .error {
            if error?.contains("0xe00002e2") == true {
                return Summary(.error, "키보드 전송 일시 중단", "암호 입력을 마친 뒤 잠시 기다리세요. 자동으로 다시 전송합니다.", shortcut: diagnose)
            }
            return Summary(.error, "Bluetooth 연결 확인 필요", "키보드 스위치를 BT로 바꾸고 Mac에 연결하세요.", shortcut: diagnose)
        }
        guard live else {
            return Summary(.warn, "연동 확인 중…", "Orca의 최신 상태와 키보드 전송을 확인하고 있습니다.", shortcut: diagnose)
        }
        if snapshot?["compatibility"] as? String != "verified" {
            return Summary(.warn, "LED만 연동 중", "미검증 Orca 버전에서는 F키로 이동할 수 없습니다.", shortcut: diagnose)
        }
        if error != nil {
            return Summary(.warn, "연동 상태 확인 필요", "‘연결 상태 및 문제 해결’에서 최근 오류를 확인하세요.", shortcut: diagnose)
        }
        if let orca = check(.orca), orca.level == .warn {
            return Summary(.warn, "Orca 연결 확인 필요", orca.detail, shortcut: diagnose)
        }
        let sessions = connection == .sessions
        if rows.isEmpty {
            return Summary(.ok, "LED 연동 중", sessions ? "배정된 세션이 없습니다. Orca에서 새 채팅을 시작하세요." : "Orca에서 작업공간을 열면 F키에 배정됩니다.")
        }
        if sessions, let slots = snapshot?["slots"] as? [[String: Any]],
           slots.contains(where: { $0["id"] is String && $0["selectable"] as? Bool == false }) {
            return Summary(.warn, "LED만 연동 중", "F키로 이동하려면 Orca 창을 하나만 열어 주세요.")
        }
        if brightness == 0 { return Summary(.ok, "연동 중 · 조명 꺼짐", "조명을 켜려면 LED 밝기를 높이세요.") }
        let target = sessions ? "세션" : "작업공간"
        return Summary(.ok, "LED 연동 중", "조명으로 상태를 보고 F키로 Orca \(target)을 여세요.")
    }

    func refreshMenu() {
        let status = runtimeStatus()
        let checks = connectionChecks(includeKeyboard: true, status: status)
        updateStatusButton(checks)
        populateMenu(status: status, checks: checks, running: bridgeProcess?.isRunning == true,
                     now: Date().timeIntervalSince1970)
    }

    func populateMenu(status: [String: Any]?, checks: [Check], running: Bool, now: TimeInterval) {
        menu.removeAllItems()
        menu.autoenablesItems = false
        menu.showsStateColumn = false
        let updated = status?["updated_at"] as? TimeInterval ?? 0
        let snapshot = status?["snapshot"] as? [String: Any]
        let captured = snapshot?["captured_at"] as? TimeInterval ?? 0
        let current = running && updated >= startedAt
        let live = current && !stopping && now - updated >= -2 && now - updated < 6
            && now - captured >= -2 && now - captured < 6
            && snapshot?["supported"] as? Bool == true && snapshot?["app_running"] as? Bool == true
            && status?["transport"] as? String == "host_writes_accepted_unverified"
        let error = current ? (status?["error"] as? String).flatMap { $0.isEmpty ? nil : $0 } : nil
        let rows = Assignment.rows(snapshot, live: live)
        let info = summary(checks: checks, running: running, live: live, rows: rows, snapshot: snapshot, error: error)
        let device = live ? "K10 Pro · Bluetooth" : "K10 Pro"
        let header = item(info.title)
        header.view = MenuInfoView.header(title: info.title, hint: info.hint, device: device, dot: Self.dot(info.level))
        header.setAccessibilityLabel(header.view?.accessibilityLabel())
        if let action = info.shortcut {
            item("연결·권한 확인…", icon: "stethoscope", action: action)
        }
        if connection == .sessions {
            item(verifyingVersion ? "현재 버전 검증 중…" : "현재 버전 검증", icon: "checkmark.shield",
                 action: #selector(verifyVersion), enabled: !verifyingVersion)
        }
        addPermissionItems(checks, to: menu)
        if !rows.isEmpty {
            menu.addItem(.separator())
            addAssignments(rows, live: live)
        }
        menu.addItem(.separator())
        addBrightness()
        item("색상과 효과 설정…", icon: "paintpalette", action: #selector(openSettings))
        menu.addItem(.separator())
        addConnection()
        addTroubleshooting(checks, error: error, running: running)
        if waitingForPermissions {
            item("연동 대기 취소", icon: "xmark.circle", action: #selector(stopBridge))
        } else if running || stopping {
            item("연동 중지", icon: "pause.circle", action: #selector(stopBridge), enabled: !stopping)
        } else {
            item("연동 시작", icon: "play.circle", action: #selector(startFromMenu),
                 enabled: !starting && !checkingFirmware && !preparingOrca)
        }
        menu.addItem(.separator())
        item("Orca LED 종료", icon: "power", action: #selector(quit))
    }

    // AppKit handles keyboard navigation, highlights and submenu tracking.
    private func submenu(_ title: String, icon: String, detail: String = "") -> NSMenu {
        let child = NSMenu(title: title)
        child.autoenablesItems = false
        let entry = item(title, icon: icon)
        entry.isEnabled = true
        entry.submenu = child
        if !detail.isEmpty {
            let style = NSMutableParagraphStyle()
            style.tabStops = [NSTextTab(textAlignment: .right, location: MenuInfoView.width - 86)]
            let text = NSMutableAttributedString(string: title + "\t" + detail,
                                                 attributes: [.paragraphStyle: style, .font: NSFont.menuFont(ofSize: 0)])
            text.addAttribute(.font, value: NSFont.systemFont(ofSize: 12),
                              range: NSRange(location: text.length - detail.utf16.count, length: detail.utf16.count))
            entry.attributedTitle = text
            entry.setAccessibilityLabel(title + ", " + detail)
        }
        return child
    }

    private func addAssignments(_ rows: [Assignment], live: Bool) {
        func add(_ row: Assignment, to parent: NSMenu) {
            let state = Self.stateLabel(row.state)
            // Even with a custom view, long native titles can expand the menu.
            let entry = item("F\(row.index) · \(state)", into: parent)
            entry.state = row.selected ? .on : .off
            entry.toolTip = row.title
            entry.view = MenuInfoView.assignment(row, state: state)
            entry.setAccessibilityLabel(entry.view?.accessibilityLabel())
        }
        let previewCount = 3
        if live {
            for row in rows.prefix(previewCount) { add(row, to: menu) }
            guard rows.count > previewCount else { return }
        }
        let hidden = rows.dropFirst(previewCount)
        let waiting = hidden.filter { $0.state == 3 }.count
        let failed = hidden.filter { $0.state == 5 }.count
        let alerts = [waiting > 0 ? "질문·승인 대기 \(waiting)" : nil, failed > 0 ? "오류 \(failed)" : nil]
            .compactMap { $0 }.joined(separator: " · ")
        let all = live ? submenu("전체 배정 \(rows.count)개", icon: "keyboard", detail: alerts)
                       : submenu("마지막 키 배정", icon: "clock", detail: "현재 상태 미확인")
        all.showsStateColumn = false
        for row in rows { add(row, to: all) }
    }

    private func addBrightness() {
        let percent = Int(round(Double(brightness) / 255 * 100))
        let child = submenu("LED 밝기", icon: "sun.max", detail: brightness == 0 ? "꺼짐" : "\(percent)%")
        for (name, value) in [("꺼짐", 0), ("은은하게 · 28%", 72), ("50%", 128), ("75%", 192), ("100%", 255)] {
            let option = item(name, action: #selector(setBrightness(_:)), enabled: !starting && !stopping, into: child)
            option.tag = value
            option.state = value == brightness ? .on : .off
        }
        child.addItem(.separator())
        note("밝기를 바꾸면 실행 중인 연동을 다시 시작합니다.", in: child)
    }

    private func addConnection() {
        let detail: String
        switch connection {
        case .sessions: detail = connection.title
        case .cdp: detail = "작업공간별 · 개발 연결"
        case .file: detail = "작업공간별 · 파일"
        }
        let child = submenu("Orca 연결", icon: "link", detail: detail)
        for mode in Connection.allCases {
            let option = item(mode.title, action: #selector(setConnection(_:)),
                              enabled: !preparingOrca && !starting && !stopping, into: child)
            option.tag = mode.rawValue
            option.state = mode == connection ? .on : .off
        }
        child.addItem(.separator())
        note("세션별 연결은 Orca를 다시 열 필요가 없습니다.\n하위 에이전트를 제외하고 질문 대기와 진행 중인 세션을 먼저 배정합니다.", in: child)
    }

    private func note(_ text: String, in parent: NSMenu) {
        let entry = item(Self.compact(text, length: 32), into: parent)
        entry.view = MenuInfoView.note(text)
        entry.setAccessibilityLabel(text)
    }

    private func addPermissionItems(_ checks: [Check], to parent: NSMenu) {
        guard let missing = checks.first(where: { $0.kind == .permissions })?.missingPermissions,
              !missing.isEmpty else { return }
        for permission in missing {
            let name = permission.name == permission.paneName ? permission.name : "\(permission.name) · \(permission.paneName)"
            let entry = item(name + " 설정…", icon: permission == .accessibility ? "accessibility" : "keyboard",
                             action: #selector(requestPermission(_:)), into: parent)
            entry.representedObject = permission.rawValue
            entry.toolTip = "시스템 설정 → 개인정보 보호 및 보안 → " + permission.paneName
        }
        if parent !== menu {
            note("이미 켜져 있는데도 권한이 필요하다고 나오면 기존 항목을 제거하고 지금 사용하는 Orca LED.app을 다시 추가하세요.", in: parent)
        }
    }

    private func addTroubleshooting(_ checks: [Check], error: String?, running: Bool) {
        let child = submenu("연결 상태 및 문제 해결", icon: "waveform.path.ecg")
        for check in checks {
            let row = item("\(check.kind.rawValue)  ·  \(check.detail)", into: child)
            row.image = Self.dot(check.level)
            row.isEnabled = true
        }
        if let error {
            let detail = item("최근 오류", into: child)
            detail.view = MenuInfoView.note("최근 오류 · " + Self.compact(error))
            detail.toolTip = error
            detail.view?.toolTip = error
        }
        child.addItem(.separator())
        item("연결·권한 확인…", icon: "stethoscope", action: #selector(showDiagnostics), into: child)
        addPermissionItems(checks, to: child)
        item("USB 펌웨어 확인…", icon: "cable.connector", action: #selector(checkFirmware),
             enabled: !running && !starting && !checkingFirmware, into: child)
        if running { note("연동을 중지한 뒤 USB 펌웨어를 확인할 수 있습니다.", in: child) }
        child.addItem(.separator())
        item("실행 기록 열기", icon: "doc.text", action: #selector(openLog), into: child)
        item(bundled ? "데이터 폴더 열기" : "프로젝트 폴더 열기", icon: "folder", action: #selector(openProject), into: child)
    }
}

// Only informational rows use custom views. No mouse or keyboard actions live here.
private final class MenuInfoView: NSView {
    static let width: CGFloat = 352
    override var isFlipped: Bool { true }

    private convenience init(height: CGFloat, description: String) {
        self.init(frame: NSRect(x: 0, y: 0, width: Self.width, height: height))
        autoresizingMask = [.width]
        setAccessibilityElement(true)
        setAccessibilityRole(.staticText)
        setAccessibilityLabel(description)
    }

    @discardableResult
    private func text(_ value: String, x: CGFloat, y: CGFloat, width: CGFloat,
                      font: NSFont, color: NSColor = .labelColor, trailing: Bool = false) -> NSTextField {
        let label = NSTextField(labelWithString: value)
        label.font = font
        label.textColor = color
        label.lineBreakMode = .byTruncatingTail
        label.maximumNumberOfLines = 1
        label.alignment = trailing ? .right : .left
        label.frame = NSRect(x: x, y: y, width: width, height: ceil(label.intrinsicContentSize.height))
        label.autoresizingMask = trailing ? [.minXMargin] : [.width]
        label.setAccessibilityElement(false)
        addSubview(label)
        return label
    }

    static func note(_ hint: String, top: CGFloat = 5) -> MenuInfoView {
        let help = NSTextField(wrappingLabelWithString: hint)
        help.font = .systemFont(ofSize: 12)
        help.textColor = .secondaryLabelColor
        help.setAccessibilityElement(false)
        help.preferredMaxLayoutWidth = width - 32
        let height = ceil(help.intrinsicContentSize.height)
        let view = MenuInfoView(height: top + height + 7, description: hint)
        help.frame = NSRect(x: 16, y: top, width: width - 32, height: height)
        help.autoresizingMask = [.width]
        view.addSubview(help)
        return view
    }

    static func header(title: String, hint: String, device: String, dot: NSImage?) -> MenuInfoView {
        let view = note(hint, top: 28)
        view.setAccessibilityLabel("\(title), \(device). \(hint)")
        let marker = NSImageView(frame: NSRect(x: 16, y: 10, width: 11, height: 11))
        marker.image = dot
        view.addSubview(marker)
        view.text(title, x: 33, y: 6, width: width - 168, font: .systemFont(ofSize: 14, weight: .semibold))
        view.text(device, x: width - 137, y: 8, width: 121, font: .systemFont(ofSize: 12),
                  color: .secondaryLabelColor, trailing: true)
        return view
    }

    static func assignment(_ row: StatusAppDelegate.Assignment, state: String) -> MenuInfoView {
        let key = "F\(row.index)"
        let selected = row.selected ? "현재 선택, " : ""
        let view = MenuInfoView(height: 29, description: "\(selected)\(key), \(row.title), \(state)")
        view.toolTip = row.title
        if row.selected {
            view.text("✓", x: 9, y: 6, width: 15, font: .systemFont(ofSize: 13, weight: .semibold)).autoresizingMask = []
        }
        let box = NSBox(frame: NSRect(x: 26, y: 5, width: 32, height: 19))
        box.boxType = .custom
        box.cornerRadius = 5
        box.borderWidth = 0.5
        box.borderColor = .separatorColor
        box.fillColor = .quaternaryLabelColor
        box.setAccessibilityElement(false)
        view.addSubview(box)
        let cap = view.text(key, x: 26, y: 7, width: 32, font: .monospacedSystemFont(ofSize: 11, weight: .semibold))
        cap.autoresizingMask = []
        cap.alignment = .center
        let label = view.text(state, x: 0, y: 6, width: 90, font: .systemFont(ofSize: 12, weight: .medium),
                              color: row.state == 5 ? .systemRed : row.state == 3 ? .systemOrange : .secondaryLabelColor,
                              trailing: true)
        let stateWidth = ceil(label.intrinsicContentSize.width) + 12
        label.frame = NSRect(x: width - 16 - stateWidth, y: 6, width: stateWidth, height: label.frame.height)
        let title = row.title.components(separatedBy: .newlines).joined(separator: " ").replacingOccurrences(of: "\t", with: " ")
        view.text(title, x: 66, y: 6, width: label.frame.minX - 76, font: .menuFont(ofSize: 13))
        return view
    }
}
