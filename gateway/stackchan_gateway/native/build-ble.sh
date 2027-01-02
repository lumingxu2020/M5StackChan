#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
APP=data/StackChanBLE.app
mkdir -p "$APP/Contents/MacOS"
cp -X stackchan_gateway/native/StackChanBLE-Info.plist "$APP/Contents/Info.plist"
swiftc -O -swift-version 5 -module-cache-path "${TMPDIR:-/tmp}/mousse-swift-cache" \
 stackchan_gateway/native/StackChanBLE.swift -o "$APP/Contents/MacOS/StackChanBLE" \
 -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker stackchan_gateway/native/StackChanBLE-Info.plist
# Clear quarantine/Finder metadata only on our own generated bundle.
xattr -cr "$APP"
codesign --force --sign - --identifier com.mousse.stackchan.ble "$APP"
