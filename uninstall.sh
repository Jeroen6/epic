#!/usr/bin/env bash
# Undo install.sh: remove the display block from config.txt, restore lines it
# disabled, and remove the viewer, services, overlay and tools. Packages and
# /etc/epic/config.json are left in place.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash uninstall.sh" >&2; exit 1; }

if [ -f /boot/firmware/config.txt ]; then BOOT_DIR=/boot/firmware; else BOOT_DIR=/boot; fi
CONFIG="$BOOT_DIR/config.txt"
MARK_BEGIN="# >>> EPIC viewer display (managed by install.sh, do not edit) >>>"
MARK_END="# <<< EPIC viewer display <<<"

systemctl disable -q --now epic.service 2>/dev/null || true
rm -f /etc/systemd/system/epic.service /usr/local/bin/epic
rm -f /etc/systemd/system/epic-update.service /usr/local/bin/epic-update
rm -rf /opt/epic/app /opt/epic/src /var/lib/epic
systemctl enable -q getty@tty1.service 2>/dev/null || true
rm -f /etc/NetworkManager/dnsmasq-shared.d/epic-captive.conf
nmcli con delete epic-setup >/dev/null 2>&1 || true

cp "$CONFIG" "$CONFIG.epic-uninstall-$(date +%Y%m%d-%H%M%S)"
sed -i "/^${MARK_BEGIN//\//\\/}\$/,/^${MARK_END//\//\\/}\$/d" "$CONFIG"
sed -i 's|^#epic-disabled# ||' "$CONFIG"
[ -f "$BOOT_DIR/cmdline.txt" ] && sed -i '1 s/ consoleblank=0//' "$BOOT_DIR/cmdline.txt"

systemctl disable -q hyperpixel2r-init.service 2>/dev/null || true
rm -f /etc/systemd/system/hyperpixel2r-init.service /usr/local/bin/hyperpixel2r-init
rm -f "$BOOT_DIR/overlays/hyperpixel2r.dtbo"
rm -f /usr/local/bin/epic-check
rm -rf /opt/epic/vendor/hyperpixel2r
systemctl daemon-reload
echo "Uninstalled. Reboot to return to the normal HDMI/KMS setup."
