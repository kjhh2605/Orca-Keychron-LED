# Orca × Keychron LED

**See which tasks need your attention on the keyboard. Press a function key to open the session.**

Each Orca session you start gets its own key on the Keychron K10 Pro’s F1–F12 row. Sessions in the same workspace get separate keys, and subagents do not take up extra keys.

![A Keychron K10 Pro showing session states in green and white on the function row](docs/public/keyboard-photo.png)

*Press a green key to open the chat or terminal pane that finished its turn, even in another workspace.*

![Orca LED Settings showing the F1–F12 preview and controls for color, brightness and effects](docs/public/settings-preview.png)

*Choose a lighting pattern for each state. In this example, F1 is running, F2 needs approval, F3 has finished, and F4 shows a completed session you’ve already viewed.*

**Orca LED 1.0.0** · Session mode verified with Orca 1.4.324 · Apple Silicon Mac · Keychron K10 Pro ANSI RGB

[한국어](README.md) · [Quick start](#quick-start) · [Key assignments](#key-assignments) · [LED patterns](#led-patterns) · [Troubleshooting](#troubleshooting) · [Build from source](#build-from-source)

> **The keyboard needs this project's custom firmware.** If basic Orca lighting already works, updating the Mac app is enough to get per-session keys and left alignment.

## Quick start

The tested setup uses a **Keychron K10 Pro ANSI RGB** (USB `3434:02A0`), macOS 14 or later on Apple Silicon, Python 3.9 or later, and Orca in `/Applications/Orca.app`. Other K10 models, ISO/JIS layouts and white-backlight variants are untested.

**First-time firmware installation** requires a USB data cable. Read the [installation and recovery guide in Korean](docs/public/INSTALL.md) before writing to the keyboard. Confirm the exact board, back up your keymap, macros and lighting, then read and verify two copies of your own device's original flash. Installation can reset these settings. Keep the cable connected through verification and the return to normal USB mode. Only your verified original image can be used for [stock firmware recovery](docs/public/INSTALL.md#6-원래-펌웨어로-복원).

**With the custom firmware installed**, follow these steps. The menu labels below match the Korean UI.

1. Quit any older copy using **⌨ LED → Orca LED 종료**. Check [GitHub Releases](https://github.com/kjhh2605/Orca-Keychron-LED/releases) for `Orca-LED-1.0.0-macos-arm64.zip` or [build this version](#build-from-source). Move `Orca LED.app` to Applications. The settings app is included.
2. Switch the keyboard to **BT**, connect it to the Mac and open `Orca LED.app`. The app connects to an existing Orca process or launches Orca normally. The default mode requires no debugging port.
3. Allow Orca LED under **System Settings → Privacy & Security → Accessibility** and **Input Monitoring**. Open **⌨ LED** and choose the button for each missing permission. **손쉬운 사용** opens Accessibility (also labeled **기기 제어 및 데이터 접근**), and **입력 모니터링** opens Input Monitoring. The pending connection starts once both grants are detected.
4. Choose **⌨ LED → Orca 연결 → 내가 시작한 세션**. A previous installation may retain its old workspace setting. Keep a single Orca window open for key navigation.
5. Wait about seven seconds. Open **⌨ LED** to see the first three assigned keys. With four or more, choose **전체 배정** to see the full list. A checkmark identifies the current session. Open Orca LED again after logging back into your Mac.

## Key assignments

| Action | F1 | F2 | F3 | F4 |
|---|---|---|---|---|
| Start with four sessions | Review docs | Fix a bug | Run tests | Plan release |
| Close “Fix a bug” | Review docs | **Run tests** | **Plan release** | Unassigned |
| Open “Analyze logs” | Review docs | Run tests | Plan release | **Analyze logs** |

- **Closing a session shifts the remaining keys left.** Their relative order stays the same. Newly displayed sessions go at the end. Restarting only the bridge reuses the previous order when the Orca runtime is unchanged.
- **Up to 12 sessions** are chosen across workspaces. Requests for input or approval come first, followed by active work and then recent activity. Waiting and running sessions already on the keyboard win ties against newcomers in the same group.
- **Eligible sessions** include local chats created in the Orca desktop UI and local Codex terminal sessions with a verified user origin. A session resumed in multiple panes gets one key.
- **Excluded sessions** include subagents, delegated workers, bots, remote sessions, ordinary shells, sleeping terminals and older chats whose creation records are unavailable. See [how sessions are identified](docs/public/STATUS.md#세션별-키-배정).

Press an assigned key to bring Orca forward and select that exact tab or split pane. Press the key for the currently visible session again to minimize Orca. Unassigned keys and combinations with Fn or modifiers retain their normal behavior.

A single status update takes about three seconds. When assignments change, navigation pauses while the app sends the new layout, typically about seven seconds. **연동 중지** stops the bridge while leaving Orca sessions running.

## LED patterns

| Default pattern | Meaning |
|---|---|
| Orange double pulse | Waiting for a reply or approval |
| Blue breathing | Running |
| Blinking green | The response turn ended. Check the actual result before relying on it. |
| Steady green | You viewed the completed session. Requires verified theme protocol 2. |
| Red triple pulse | A failure was reported |
| Dim white | Idle, cancelled or interrupted |
| Blinking purple | Missing, stale or inconclusive state evidence |
| Off | Unassigned, or configured with zero brightness or the off effect |

Select **⌨ LED → 색상과 효과 설정…** to edit color, brightness, effect and period. Choose **저장 및 적용** to save and apply. A full theme takes about two minutes to transmit. The Mac saves the settings. The keyboard keeps them in RAM until power-off.

To check theme support, stop the bridge, plug in a USB data cable and switch to **Cable**. Select **연결 상태 및 문제 해결 → USB 펌웨어 확인…**, switch back to **BT**, then select **연동 시작**. Until protocol 2 is confirmed, viewed and unviewed completions share the same LED pattern. See the [sample theme](examples/theme.json).

## Troubleshooting

- **Lights turn off and navigation stops.** macOS Secure Input can temporarily block keyboard writes with `IOKit error 0xe00002e2`. After the last valid update, normal function keys return after 15 seconds and the original lighting after 30 seconds. Once secure entry ends, allow about ten seconds for the automatic retry.
- **The menu shows Bluetooth transmission.** This reports writes accepted by the Mac. There is no Bluetooth acknowledgement from the keyboard. Check the lights directly. If needed, reconnect over BT and restart the bridge.
- **Permissions fail after an upgrade.** A new ad-hoc signature can invalidate earlier grants. Check **연결 상태 및 문제 해결 → 연결·권한 확인…**, remove the stale entry if necessary, add the installed app again and reopen Orca LED.
- **The lights work but keys do not switch sessions.** Wait for the new layout to finish sending, keep one Orca window open and check for **미검증**. Navigation is disabled for unverified versions even when state monitoring still works.

From the repository root, run `./scripts/check-led.command --once` to check the installed app's assignments, transport status and Secure Input owner when available. Omit `--once` for live updates. Press Control+C to stop the diagnostic.

## Build from source

Install Xcode Command Line Tools with Swift 6 support. Run the following from a new checkout, or run just the build command from the project root.

```sh
git clone https://github.com/kjhh2605/Orca-Keychron-LED.git
cd Orca-Keychron-LED
./scripts/build-release.sh
```

The build produces `dist/Orca LED.app` and a versioned ZIP. Local builds are not notarized by default. See the [build guide](docs/public/INSTALL.md#1-앱-빌드) for local signing and development builds.

Session mode uses Orca's local socket and read-only metadata. Legacy workspace mode was verified with Orca 1.4.223 and 1.4.241. Only its debugging option uses port `19347`. See the [compatibility list](orca_led/orca_compat.json).

To check session compatibility without updating that list, select an eligible session in the only Orca window and run the first command. The remaining commands run tests without writing to the keyboard.

```sh
./scripts/verify-orca-version.py --sessions --dry-run
python3 -m unittest discover -s tests -q
python3 -m unittest discover -s tests/firmware -p 'test_*.py' -q
./tests/menu/run.sh
./tests/firmware/run.sh
```

The installed app stores data in `~/Library/Application Support/Orca LED/runtime/`. Development builds use the checkout's `runtime/` directory. Status files may contain session titles and IDs. Keep runtime data and device backups private.

[Session mapping](orca_led/sessions.py) · [Origin checks](orca_led/origins.py) · [Protocol](docs/protocol.md) · [Publishing guide](docs/public/PUBLISHING.md)

## License

This is an independent open source project, unaffiliated with Orca or Keychron. The project source is licensed under **GPL-2.0-or-later**. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for details.
