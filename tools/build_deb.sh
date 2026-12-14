#!/usr/bin/env bash
# Build a self-contained .deb for HH Auto Agent inside a clean Ubuntu.
# Expects ~/hha_src.tar (a tarball of the project without .venv/.git/dist/build/release).
set -euo pipefail

SRC_TAR="${HOME}/hha_src.tar"
WORK="${HOME}/hha"

cd "$HOME"
rm -rf "$WORK" deb
mkdir -p "$WORK"
tar -xf "$SRC_TAR" -C "$WORK"
cd "$WORK"

VERSION="$(python3 -c 'import src; print(src.__version__)')"
echo "VERSION=${VERSION}"

export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -y
sudo apt-get install -y \
  python3-venv python3-pip dpkg-dev fakeroot \
  libgl1 libglib2.0-0 libxkbcommon-x11-0 libfontconfig1 libdbus-1-3 \
  libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
  libxcb-shape0 libxcb-xinerama0 libxcb-xkb1

python3 -m venv .venv
# shellcheck disable=SC1091
. .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt

QT_QPA_PLATFORM=offscreen pyinstaller --noconfirm --clean --onefile --windowed \
  --name HHAutoAgent \
  --add-data "assets:assets" \
  --hidden-import keyring.backends.SecretService \
  --exclude-module playwright \
  --exclude-module greenlet \
  hh_auto_agent.py

QT_QPA_PLATFORM=offscreen python - <<'PY'
import sys
from PyQt6.QtWidgets import QApplication
from src.gui.icons import app_icon

app = QApplication.instance() or QApplication(sys.argv[:1])
app_icon(256).pixmap(256, 256).save("assets/hh-auto-agent.png", "PNG")
print("icon written")
PY

D="${HOME}/deb/hh-auto-agent"
mkdir -p "$D/DEBIAN" "$D/opt/hh-auto-agent" "$D/usr/bin" \
  "$D/usr/share/applications" "$D/usr/share/icons/hicolor/256x256/apps"
cp dist/HHAutoAgent "$D/opt/hh-auto-agent/HHAutoAgent"
chmod 755 "$D/opt/hh-auto-agent/HHAutoAgent"
ln -sf /opt/hh-auto-agent/HHAutoAgent "$D/usr/bin/hh-auto-agent"
cp assets/hh-auto-agent.png "$D/usr/share/icons/hicolor/256x256/apps/hh-auto-agent.png"

cat > "$D/usr/share/applications/hh-auto-agent.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=HH Auto Agent
Comment=hh.ru vacancy assistant
Exec=/opt/hh-auto-agent/HHAutoAgent
Icon=hh-auto-agent
Terminal=false
Categories=Utility;Office;
EOF

cat > "$D/DEBIAN/control" <<EOF
Package: hh-auto-agent
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: amd64
Maintainer: HH Auto Agent contributors <noreply@example.com>
Depends: libc6, libglib2.0-0, libgl1, libxkbcommon-x11-0, libfontconfig1, libdbus-1-3, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-xinerama0, libxcb-xkb1
Description: HH Auto Agent - hh.ru vacancy assistant
 Desktop assistant: search vacancies, generate cover letters via DeepSeek,
 tailored resume, and manual applications.
EOF

OUT="${HOME}/hh-auto-agent_${VERSION}_amd64.deb"
sudo dpkg-deb --build "$D" "$OUT"
sudo chown "$(id -u):$(id -g)" "$OUT"
ls -l "$OUT"
echo "BUILD_DONE ${OUT}"
