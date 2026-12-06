#!/usr/bin/env bash
# Install earlyoom with the JetRover config (needs sudo; run by the user). troubleshooting/069.
# 한글: earlyoom 설치·설정(사용자가 sudo로 실행).
set -euo pipefail
cd "$(dirname "$0")"
sudo apt-get install -y earlyoom
# Back up the packaged default only once, so a re-run keeps it. / 패키지 원본은 한 번만 백업(재실행 시 유지).
[ -e /etc/default/earlyoom.orig ] || sudo cp /etc/default/earlyoom /etc/default/earlyoom.orig
sudo install -m 644 earlyoom.default /etc/default/earlyoom
sudo systemctl enable --now earlyoom
sudo systemctl restart earlyoom
systemctl status earlyoom --no-pager | head -5
journalctl -u earlyoom -n 5 --no-pager
