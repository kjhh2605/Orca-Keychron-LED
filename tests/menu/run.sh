#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$root/build/module-cache"
xcrun swiftc -swift-version 5 -module-cache-path "$root/build/module-cache" -framework AppKit \
    "$root/native/StatusApp.swift" "$root/native/StatusMenu.swift" "$root/native/menu-tests/main.swift" \
    -o "$root/build/test-status-menu"
"$root/build/test-status-menu"
