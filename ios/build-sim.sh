#!/usr/bin/env bash
# Builds the test shell for the iOS Simulator, unsigned (an ad-hoc signature only, which the simulator accepts).
# Needs a Mac with Xcode (the GitHub macOS runner has it). Output: ios/build/MementoMori.app
set -euo pipefail
cd "$(dirname "$0")"
APP=build/MementoMori.app
rm -rf build && mkdir -p "$APP"
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
xcrun --sdk iphonesimulator swiftc -target "$(uname -m)-apple-ios16.4-simulator" -sdk "$SDK" -O \
  -o "$APP/MementoMori" MementoMori/main.swift
cp MementoMori/Info.plist "$APP/Info.plist"
codesign --force --sign - "$APP"
echo "built $APP"
