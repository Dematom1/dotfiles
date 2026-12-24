#!/usr/bin/env bash
# Builds look-still, LookDesktop.app and GateRoom.saver into macos-look/build. No Xcode project needed.
set -euo pipefail
cd "$(dirname "$0")"
OUT=build
rm -rf "$OUT"; mkdir -p "$OUT/still/resources"
SHARED=(Sources/Shared/Settings.swift Sources/Shared/Choreography.swift Sources/Shared/Policy.swift Sources/Shared/Renderer.swift)
SWIFTFLAGS=(-O -swift-version 5 -target arm64-apple-macosx14.0)

# Precompile the shader when the Metal toolchain exists (keeps memory low); otherwise ship the source,
# which the renderer compiles at launch.
shader_into() {
  local dir=$1; mkdir -p "$dir"
  if xcrun -sdk macosx metal -c Sources/Shared/Gate.metal -o "$OUT/Gate.air" 2>/dev/null &&
     xcrun -sdk macosx metallib "$OUT/Gate.air" -o "$dir/Gate.metallib" 2>/dev/null; then
    :
  else
    echo "note: Metal toolchain missing, shipping shader source (run: xcodebuild -downloadComponent MetalToolchain)" >&2
    cp Sources/Shared/Gate.metal "$dir/"
  fi
  cp settings.json "$dir/settings.json"
}

# still exporter
swiftc "${SWIFTFLAGS[@]}" "${SHARED[@]}" Sources/Still/main.swift -o "$OUT/still/look-still"
shader_into "$OUT/still/resources"

# desktop app
APP="$OUT/LookDesktop.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc "${SWIFTFLAGS[@]}" "${SHARED[@]}" Sources/Desktop/main.swift -o "$APP/Contents/MacOS/LookDesktop"
shader_into "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.macoslook.desktop</string>
<key>CFBundleName</key><string>LookDesktop</string>
<key>CFBundleExecutable</key><string>LookDesktop</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
<key>LSMinimumSystemVersion</key><string>14.0</string>
</dict></plist>
P
codesign --force --sign - "$APP"

# screen saver
SAVER="$OUT/GateRoom.saver"
mkdir -p "$SAVER/Contents/MacOS" "$SAVER/Contents/Resources"
swiftc "${SWIFTFLAGS[@]}" -module-name GateRoomSaver -emit-library -Xlinker -bundle -framework ScreenSaver \
  "${SHARED[@]}" Sources/Saver/GateSaverView.swift -o "$SAVER/Contents/MacOS/GateRoom"
shader_into "$SAVER/Contents/Resources"
cat > "$SAVER/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.macoslook.saver</string>
<key>CFBundleName</key><string>GateRoom</string>
<key>CFBundleExecutable</key><string>GateRoom</string>
<key>CFBundlePackageType</key><string>BNDL</string>
<key>NSPrincipalClass</key><string>GateRoomSaver.GateSaverView</string>
</dict></plist>
P
codesign --force --sign - "$SAVER"
echo "built: $OUT"
