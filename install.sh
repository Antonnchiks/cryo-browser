#!/usr/bin/env bash
# Установка Браузера Крио на Ubuntu (запускать: bash install.sh)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="$HOME/.local/share/cryo-browser"

echo "❄ Устанавливаю зависимости…"
sudo apt update
sudo apt install -y python3 python3-pyqt6 python3-pyqt6.qtwebengine python3-cryptography

echo "❄ Копирую файлы…"
rm -rf "$TARGET"
mkdir -p "$TARGET" "$HOME/.local/bin" "$HOME/.local/share/applications"
cp -r "$DIR/cryo_browser/." "$TARGET/"

cat > "$HOME/.local/bin/cryo-browser" <<EOF
#!/usr/bin/env bash
exec python3 "$TARGET/main.py" "\$@"
EOF
chmod +x "$HOME/.local/bin/cryo-browser"

cat > "$HOME/.local/share/applications/cryo-browser.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Браузер Крио
GenericName=Web Browser
Comment=Ледяной браузер без рекламы
Exec=$HOME/.local/bin/cryo-browser %U
Icon=$TARGET/icon.png
Terminal=false
Categories=Network;WebBrowser;
StartupWMClass=cryo-browser
EOF

update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "✅ Готово! Ищи «Браузер Крио» в меню приложений или запусти: cryo-browser"
