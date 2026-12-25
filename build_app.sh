#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_NAME="AnyPath"
BUNDLE_ID="com.m1kasaz.anypath"
DIST_DIR="$PROJECT_DIR/dist"
APP_BUNDLE="$DIST_DIR/${APP_NAME}.app"
INSTALL_PATH="/Applications/${APP_NAME}.app"

VENV_PYTHON="$PROJECT_DIR/.venv/bin/python"
PYTHON_REAL="$(readlink -f "$VENV_PYTHON")"
PYTHON_HOME="$(cd "$(dirname "$PYTHON_REAL")/.." && pwd)"
PY_VER="$("$VENV_PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
APP_VER="$("$VENV_PYTHON" -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"
SITE_PACKAGES="$PROJECT_DIR/.venv/lib/python${PY_VER}/site-packages"

echo "==> Building ${APP_NAME}.app"
echo "    Project:       $PROJECT_DIR"
echo "    Python Home:   $PYTHON_HOME"
echo "    Site-packages: $SITE_PACKAGES"

rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

# 1. Generate AppIcon.icns
TMP_ICON_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_ICON_DIR"' EXIT
ICONSET="$TMP_ICON_DIR/AppIcon.iconset"
mkdir -p "$ICONSET"

"$VENV_PYTHON" "$PROJECT_DIR/packaging/make_icns.py" "$TMP_ICON_DIR/icon1024.png"
for sz in 16 32 128 256 512; do
  sips -z "$sz" "$sz" "$TMP_ICON_DIR/icon1024.png" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
  dbl=$((sz * 2))
  sips -z "$dbl" "$dbl" "$TMP_ICON_DIR/icon1024.png" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

# 2. Compile native Mach-O launcher embedding libpython
clang -O2 \
  -DANYPATH_PROJECT_DIR="\"$PROJECT_DIR\"" \
  -DANYPATH_PYTHON_HOME="\"$PYTHON_HOME\"" \
  -DANYPATH_SITE_PACKAGES="\"$SITE_PACKAGES\"" \
  -I"$PYTHON_HOME/include/python${PY_VER}" \
  -L"$PYTHON_HOME/lib" \
  -Wl,-rpath,"$PYTHON_HOME/lib" \
  "$PROJECT_DIR/packaging/launcher.c" \
  -l"python${PY_VER}" \
  -o "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"

# 3. Write Info.plist (LSUIElement=true keeps it strictly in the menu bar with no Dock icon)
cat > "$APP_BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleDisplayName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleExecutable</key>
  <string>${APP_NAME}</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>${BUNDLE_ID}</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>${APP_NAME}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${APP_VER}</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppleEventsUsageDescription</key>
  <string>AnyPath 需要读取访达 (Finder) 选中的文件路径，以便复制为纯文本路径。</string>
</dict>
</plist>
EOF

# 4. Ad-hoc sign with a stable bundle identifier for macOS TCC Accessibility
codesign --force --deep --sign - --identifier "$BUNDLE_ID" "$APP_BUNDLE"

# 5. Install into /Applications
if [[ "${1:-}" != "--no-install" ]]; then
  rm -rf "$INSTALL_PATH"
  ditto "$APP_BUNDLE" "$INSTALL_PATH"
  echo "==> Installed to $INSTALL_PATH"
else
  echo "==> Built at $APP_BUNDLE"
fi
