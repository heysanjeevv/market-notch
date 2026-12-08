#!/bin/zsh
# Puts a "Market Notch" app on your Desktop that starts the notch from this folder (double-click to start).
DIR="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Desktop/Market Notch.app"
mkdir -p "$APP/Contents/MacOS"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Market Notch</string>
<key>CFBundleDisplayName</key><string>Market Notch</string>
<key>CFBundleIdentifier</key><string>local.marketnotch.launcher</string>
<key>CFBundleExecutable</key><string>run</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSUIElement</key><true/>
</dict></plist>
EOF
cat > "$APP/Contents/MacOS/run" <<EOF
#!/bin/zsh
# Market Notch launcher: stops a running copy, then starts the notch.
LOG="\$HOME/Library/Application Support/MarketNotch/app.log"
mkdir -p "\$(dirname "\$LOG")"
pkill -if -- "-m marketnotch" 2>/dev/null
sleep 1
cd "$DIR" || exit 1
nohup /bin/zsh ./start.sh >> "\$LOG" 2>&1 &
osascript -e 'display notification "The notch is starting at the top of the screen." with title "Market Notch"' >/dev/null 2>&1
EOF
chmod +x "$APP/Contents/MacOS/run"
echo "Done: double-click \"Market Notch\" on your Desktop to start it."
