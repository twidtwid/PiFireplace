#!/bin/bash
# Runs once on the Pi's first boot (hooked in by prepare_card.sh) and installs
# the fireplace player from this folder on the boot partition.
#   firstboot.sh          -> register a one-shot service that runs on the next boot
#   firstboot.sh now      -> also start it now (when network is already up)
#   firstboot.sh run      -> what that service runs
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BOOT="$(dirname "$HERE")"
UNIT=/etc/systemd/system/fireplace-firstboot.service

if [ "${1:-}" = run ]; then
  exec > >(tee -a /var/log/fireplace-install.log "$BOOT/fireplace-install.log") 2>&1
  echo "=== Fireplace setup $(date)"
  for i in $(seq 1 120); do              # wait up to 10 min for Wi-Fi + DNS
    curl -fsS --max-time 5 -o /dev/null http://deb.debian.org/ && break
    echo "waiting for network ($i)"; sleep 5
  done
  USER_NAME="$(getent passwd 1000 | cut -d: -f1)"
  if SUDO_USER="${USER_NAME:-pi}" bash "$HERE/install.sh"; then
    systemctl disable fireplace-firstboot.service
    rm -f "$UNIT"
    echo "=== Setup finished, rebooting $(date)"
    sync; sleep 3; reboot
  else
    echo "=== Setup failed; it will retry on the next boot. Log: /var/log/fireplace-install.log"
  fi
  exit 0
fi

cat > "$UNIT" <<EOF
[Unit]
Description=Fireplace player first-boot setup
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash $HERE/firstboot.sh run
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
EOF
systemctl enable fireplace-firstboot.service 2>/dev/null \
  || ln -sf "$UNIT" /etc/systemd/system/multi-user.target.wants/fireplace-firstboot.service
if [ "${1:-}" = now ]; then
  systemctl start --no-block fireplace-firstboot.service
fi
exit 0
