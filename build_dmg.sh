#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_NAME="AnyPath"
BUNDLE_ID="com.m1kasaz.anypath"
ARCH="$(uname -m)"

VENV_PYTHON="$PROJECT_DIR/.venv/bin/python"
PYTHON_REAL="$(readlink -f "$VENV_PYTHON")"
PYTHON_HOME="$(cd "$(dirname "$PYTHON_REAL")/.." && pwd)"
PY_VER="$("$VENV_PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
APP_VER="$("$VENV_PYTHON" -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["version"])')"
SITE_PACKAGES="$PROJECT_DIR/.venv/lib/python${PY_VER}/site-packages"

DIST_DIR="$PROJECT_DIR/dist"
STAGE_DIR="$DIST_DIR/dmg_stage"
APP_BUNDLE="$STAGE_DIR/${APP_NAME}.app"
DMG_PATH="$DIST_DIR/${APP_NAME}-${APP_VER}-${ARCH}.dmg"

echo "==> Building standalone ${APP_NAME}.app v${APP_VER} (${ARCH})"
echo "    Python Home:   $PYTHON_HOME"
echo "    Site-packages: $SITE_PACKAGES"

rm -rf "$STAGE_DIR" "$DMG_PATH"
mkdir -p \
  "$APP_BUNDLE/Contents/MacOS" \
  "$APP_BUNDLE/Contents/Resources/app" \
  "$APP_BUNDLE/Contents/Resources/python/lib" \
  "$APP_BUNDLE/Contents/Resources/site-packages"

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

# 2. Bundle trimmed, relocatable CPython runtime
BUNDLE_PY="$APP_BUNDLE/Contents/Resources/python"
cp "$PYTHON_HOME/lib/libpython${PY_VER}.dylib" "$BUNDLE_PY/lib/libpython${PY_VER}.dylib"
chmod u+w "$BUNDLE_PY/lib/libpython${PY_VER}.dylib"
install_name_tool -id "@rpath/libpython${PY_VER}.dylib" "$BUNDLE_PY/lib/libpython${PY_VER}.dylib"

rsync -a \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='*.pyo' \
  --exclude='/test' \
  --exclude='/idlelib' \
  --exclude='/tkinter' \
  --exclude='/turtledemo' \
  --exclude='/ensurepip' \
  --exclude='/lib2to3' \
  --exclude='/config-*' \
  --exclude='_tkinter*.so' \
  "$PYTHON_HOME/lib/python${PY_VER}/" \
  "$BUNDLE_PY/lib/python${PY_VER}/"

# 3. Bundle site-packages (rumps + PyObjC)
rsync -a \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='*.pyo' \
  --exclude='pip*' \
  --exclude='_virtualenv*' \
  "$SITE_PACKAGES/" \
  "$APP_BUNDLE/Contents/Resources/site-packages/"

# 4. Bundle AnyPath application source
rsync -a \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='*.pyo' \
  "$PROJECT_DIR/macos/" \
  "$APP_BUNDLE/Contents/Resources/app/macos/"

# 5. Compile relocatable native Mach-O launcher
clang -O2 \
  -DANYPATH_STANDALONE=1 \
  -I"$PYTHON_HOME/include/python${PY_VER}" \
  -L"$BUNDLE_PY/lib" \
  -Wl,-rpath,@executable_path/../Resources/python/lib \
  "$PROJECT_DIR/packaging/launcher.c" \
  -l"python${PY_VER}" \
  -o "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"

# Ensure launcher references @rpath/libpython (never host absolute path)
install_name_tool -change \
  "$PYTHON_HOME/lib/libpython${PY_VER}.dylib" \
  "@rpath/libpython${PY_VER}.dylib" \
  "$APP_BUNDLE/Contents/MacOS/${APP_NAME}" 2>/dev/null || true

# 6. Write Info.plist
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
  <string>AnyPath 需要读取访达 (Finder) 或浏览器当前标签页，以便复制为纯文本路径。</string>
</dict>
</plist>
EOF

# 7. Verify zero host-specific dynamic library links
echo "==> Verifying relocatable Mach-O links..."
BAD_LINKS="$(otool -L "$APP_BUNDLE/Contents/MacOS/${APP_NAME}" "$BUNDLE_PY/lib/libpython${PY_VER}.dylib" | grep -v ':$' | grep -E '/Users/|/opt/homebrew/' || true)"
if [[ -n "$BAD_LINKS" ]]; then
  echo "ERROR: Found non-relocatable links:"
  echo "$BAD_LINKS"
  exit 1
fi

# 8. Ad-hoc deep sign the standalone bundle
codesign --force --deep --sign - --identifier "$BUNDLE_ID" "$APP_BUNDLE"

# 9. Smoke-test the standalone binary before packaging
echo "==> Running standalone bundle self-test..."
"$APP_BUNDLE/Contents/MacOS/${APP_NAME}" --self-test

# 10. Create compressed macOS DMG with Applications symlink
ln -s /Applications "$STAGE_DIR/Applications"
echo "==> Creating DMG at $DMG_PATH ..."
hdiutil create \
  -volname "${APP_NAME} ${APP_VER}" \
  -srcfolder "$STAGE_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH" >/dev/null

rm -rf "$STAGE_DIR"
ls -lh "$DMG_PATH"
echo "==> Done! DMG ready at $DMG_PATH"
