#!/usr/bin/env bash
# Сборка .deb пакета: bash build_deb.sh  →  cryo-browser_1.5.1_all.deb
set -e
VER="1.5.1"
DIR="$(cd "$(dirname "$0")" && pwd)"
PKG="$(mktemp -d)/cryo-browser_${VER}_all"

mkdir -p "$PKG/DEBIAN" "$PKG/opt/cryo-browser" "$PKG/usr/bin" \
         "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps"

cp -r "$DIR/cryo_browser/." "$PKG/opt/cryo-browser/"
find "$PKG/opt/cryo-browser" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$DIR/cryo_browser/icon.png" "$PKG/usr/share/icons/hicolor/256x256/apps/cryo-browser.png"

cat > "$PKG/usr/bin/cryo-browser" <<'EOF'
#!/usr/bin/env bash
exec python3 /opt/cryo-browser/main.py "$@"
EOF
chmod 755 "$PKG/usr/bin/cryo-browser"

cat > "$PKG/usr/share/applications/cryo-browser.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Браузер Крио
GenericName=Web Browser
Comment=Ледяной браузер без рекламы
Exec=cryo-browser %U
Icon=cryo-browser
Terminal=false
Categories=Network;WebBrowser;
MimeType=text/html;x-scheme-handler/http;x-scheme-handler/https;
StartupWMClass=cryo-browser
EOF

cat > "$PKG/DEBIAN/control" <<EOF
Package: cryo-browser
Version: ${VER}
Section: web
Priority: optional
Architecture: all
Depends: python3, python3-pyqt6, python3-pyqt6.qtwebengine, python3-cryptography
Maintainer: Cryo Browser <cryo@localhost>
Description: Cryo Browser - an icy ad-free web browser
 A Qt WebEngine browser styled after Genshin Impact: ad and tracker
 blocking (including YouTube) with auto-updating filter lists, seven
 element themes, custom tab wallpapers, vertical tabs, containers,
 an encrypted password manager and reader mode.
EOF

dpkg-deb --build --root-owner-group "$PKG" "$DIR/cryo-browser_${VER}_all.deb"
echo "✅ Готово: $DIR/cryo-browser_${VER}_all.deb"
echo "Установка: sudo apt install ./cryo-browser_${VER}_all.deb"
