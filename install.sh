#!/bin/bash
# Fireplace player installer for Raspberry Pi OS Lite (Bookworm or Trixie), Pi 4.
#   scp -r fireplace <user>@fireplace:~   then on the Pi:
#   cd fireplace && sudo ./install.sh
# Safe to re-run: updates code & built-in videos while keeping settings and custom videos.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then echo "Run with sudo: sudo ./install.sh"; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
RUN_AS="${SUDO_USER:-pi}"
DATA=/var/lib/fireplace
TS_HOSTNAME="${TS_HOSTNAME:-fireplace}"

echo "==> Packages (GStreamer V4L2 hardware decode + KMS zero-copy + ffmpeg)"
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=600 update -q
apt-get -o DPkg::Lock::Timeout=600 install -y -q \
  gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-alsa python3-gst-1.0 \
  ffmpeg python3 alsa-utils v4l-utils curl

echo "==> Code -> /opt/fireplace, videos -> $DATA/videos"
install -d /opt/fireplace
install -m 755 "$SRC/fireplace.py" /opt/fireplace/
install -m 644 "$SRC/index.html" /opt/fireplace/
[ -f "$SRC/og-card.jpg" ] && install -m 644 "$SRC/og-card.jpg" /opt/fireplace/
[ -f "$SRC/apple-touch-icon.png" ] && install -m 644 "$SRC/apple-touch-icon.png" /opt/fireplace/
install -d -o "$RUN_AS" "$DATA" "$DATA/videos"
for f in "$SRC"/videos/*; do
  [ -f "$f" ] || continue
  install -o "$RUN_AS" -m 644 "$f" "$DATA/videos/"
done
usermod -aG video,render,audio "$RUN_AS"

echo "==> Service"
# Remove legacy mpv override if present
rm -f /etc/systemd/system/fireplace.service.d/override.conf 2>/dev/null || true
rmdir /etc/systemd/system/fireplace.service.d 2>/dev/null || true

cat > /etc/systemd/system/fireplace.service <<EOF
[Unit]
Description=Fireplace player
After=network-online.target sound.target
Wants=network-online.target

[Service]
User=$RUN_AS
SupplementaryGroups=video render audio
Environment=FIREPLACE_DATA=$DATA
Environment=FIREPLACE_PORT=80
AmbientCapabilities=CAP_NET_BIND_SERVICE
ExecStart=/usr/bin/python3 -u /opt/fireplace/fireplace.py serve
Restart=always
RestartSec=3
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
EOF

echo "==> Quiet boot: no login prompt or cursor on the TV"
systemctl disable --now getty@tty1.service 2>/dev/null || true
CMDLINE=/boot/firmware/cmdline.txt; [ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
if [ -f "$CMDLINE" ] && ! grep -q "vt.global_cursor_default=0" "$CMDLINE"; then
  cp "$CMDLINE" "$CMDLINE.bak-fireplace"
  sed -i '1 s/$/ consoleblank=0 vt.global_cursor_default=0 logo.nologo/' "$CMDLINE"
fi

systemctl daemon-reload
systemctl enable fireplace.service
systemctl restart fireplace.service

echo "==> Tailscale"
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
if tailscale status >/dev/null 2>&1; then
  tailscale set --hostname="$TS_HOSTNAME" || true
  echo "    Already on your tailnet."
else
  tailscale up --hostname="$TS_HOSTNAME" --timeout=15s 2>&1 | grep -o 'https://login.tailscale.com/[^ ]*' || true
  echo "    To add this Pi to your tailnet, open the link above or the one on http://$TS_HOSTNAME.local/"
fi

echo
echo "Done. Control page: http://$TS_HOSTNAME/  (or http://$(hostname -I | awk '{print $1}')/ at home)"
echo "Logs: journalctl -u fireplace -f"
