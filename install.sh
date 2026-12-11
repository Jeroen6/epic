#!/usr/bin/env bash
# EPIC viewer installer.
#
# 1. Brings up the Pimoroni HyperPixel 2.1 Round (display + touch) on a
#    Raspberry Pi Zero W running Raspberry Pi OS Lite 32-bit (Bookworm).
# 2. Installs the viewer (epic.service) and its config file.
#
# The display runs on the legacy firmware DPI path (no vc4 KMS), because the
# kernel KMS driver for the Round has no touch support. Touch then shows up as
# a normal evdev device ("generic ft5x06") through the i2c-gpio bus in the
# Pimoroni overlay.
#
# Usage:  sudo bash install.sh [--yes] [--reboot] [--force] [--app-only]
#   --yes       do not ask before changing config.txt
#   --reboot    reboot when done
#   --force     continue even if pre-flight checks fail
#   --app-only  only (re)install the viewer; leave the display setup alone
#
# Safe to run more than once. Undo with: sudo bash uninstall.sh

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="/opt/epic"
VENDOR_DIR="$PREFIX/vendor/hyperpixel2r"
PIMORONI_REPO="https://github.com/pimoroni/hyperpixel2r"
# Pinned so a change upstream cannot silently break the install.
PIMORONI_COMMIT="2af6cafbdaf4a8e44509ae45517a373f488adc02"
APP_DIR="$PREFIX/app"
SRC_DIR="$PREFIX/src"   # git checkout that epic-update keeps up to date
DEFAULT_REMOTE="https://github.com/Jeroen6/epic.git"
ETC_DIR="/etc/epic"

MARK_BEGIN="# >>> EPIC viewer display (managed by install.sh, do not edit) >>>"
MARK_END="# <<< EPIC viewer display <<<"
DISABLED_TAG="#epic-disabled# "

ASSUME_YES=0
DO_REBOOT=0
FORCE=0
APP_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        --reboot) DO_REBOOT=1 ;;
        --force) FORCE=1 ;;
        --app-only) APP_ONLY=1 ;;
        -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

info()  { printf '\033[36m==>\033[0m %s\n' "$*"; }
ok()    { printf '\033[32m ok\033[0m %s\n' "$*"; }
warn()  { printf '\033[33m !!\033[0m %s\n' "$*" >&2; }
die()   { printf '\033[31mERR\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run as root: sudo bash install.sh"

install_display() {
# --- Locate boot partition -------------------------------------------------
if [ -f /boot/firmware/config.txt ]; then
    BOOT_DIR=/boot/firmware
elif [ -f /boot/config.txt ]; then
    BOOT_DIR=/boot
else
    die "Cannot find config.txt in /boot/firmware or /boot"
fi
CONFIG="$BOOT_DIR/config.txt"
OVERLAY_DIR="$BOOT_DIR/overlays"

# --- Pre-flight checks -----------------------------------------------------
info "Pre-flight checks"
preflight_fail=0

arch="$(dpkg --print-architecture 2>/dev/null || echo unknown)"
if [ "$arch" != "armhf" ]; then
    warn "Architecture is '$arch'; this setup is tested on 32-bit (armhf) Raspberry Pi OS."
    preflight_fail=1
else
    ok "32-bit Raspberry Pi OS (armhf)"
fi

model="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo unknown)"
case "$model" in
    *"Zero W"*|*"Zero 2 W"*) ok "Board: $model" ;;
    *) warn "Board is '$model'; expected a Raspberry Pi Zero W."; preflight_fail=1 ;;
esac

if [ -d /sys/bus/platform/drivers/bcm2708_fb ]; then
    ok "Legacy framebuffer driver (bcm2708_fb) present"
else
    warn "Legacy framebuffer driver bcm2708_fb not found in this kernel; the display will likely stay black."
    preflight_fail=1
fi

if [ "$preflight_fail" -eq 1 ] && [ "$FORCE" -eq 0 ]; then
    die "Pre-flight checks failed. Re-run with --force to continue anyway."
fi

if [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ]; then
    echo
    echo "This will:"
    echo "  - install packages (git, device-tree-compiler, python3-rpi.gpio, evtest, python3-pygame)"
    echo "  - remove python3-rpi-lgpio if present (it conflicts with RPi.GPIO)"
    echo "  - build and install the HyperPixel 2.1 Round overlay"
    echo "  - disable vc4 KMS, SPI and I2C in $CONFIG (a backup is made)"
    echo "  - install the viewer as epic.service (and turn off the console login on tty1)"
    echo
    read -r -p "Continue? [y/N] " answer
    case "$answer" in y|Y|yes|YES) ;; *) die "Aborted." ;; esac
fi

# --- Packages ----------------------------------------------------------------
info "Installing packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
if dpkg -s python3-rpi-lgpio >/dev/null 2>&1; then
    # rpi-lgpio replaces RPi.GPIO with a shim that cannot drive the bit-banged
    # SPI the panel init needs on the Zero W.
    apt-get remove -y -qq python3-rpi-lgpio
fi
apt-get install -y -qq git device-tree-compiler python3 python3-rpi.gpio evtest
ok "Packages installed"

# --- Pimoroni HyperPixel 2.1 Round files -------------------------------------
info "Fetching Pimoroni hyperpixel2r at ${PIMORONI_COMMIT:0:7}"
mkdir -p "$PREFIX/vendor"
if [ ! -d "$VENDOR_DIR/.git" ]; then
    rm -rf "$VENDOR_DIR"
    git clone -q "$PIMORONI_REPO" "$VENDOR_DIR"
fi
git -C "$VENDOR_DIR" fetch -q origin
git -C "$VENDOR_DIR" -c advice.detachedHead=false checkout -q "$PIMORONI_COMMIT"
ok "Pimoroni files in $VENDOR_DIR"

info "Building device tree overlay"
# Pimoroni's overlay drives the backlight (GPIO 19) with the on/off
# "gpio-backlight" driver. Our copy uses "pwm-backlight" on the PWM block
# instead (GPIO 19 = PWM1, given to the PWM block by the same overlay), so
# the kernel itself offers brightness 0..100 in
# /sys/class/backlight and nobody fights over the pin. The Zero W has no
# analogue audio, so the PWM block is free.
python3 - "$VENDOR_DIR/src/hyperpixel2r-overlay.dts" "$PREFIX/vendor/hyperpixel2r-epic.dts" <<'PYEOF'
import re, sys
s = open(sys.argv[1]).read()
new, n = re.subn(r'compatible = "gpio-backlight";\s*gpios = <&gpio 19 0>;\s*default-on;',
                 'compatible = "pwm-backlight";\n'
                 '                pwms = <&pwm 1 1000000 0>;\n'
                 '                brightness-levels = <0 100>;\n'
                 '                num-interpolated-steps = <100>;\n'
                 '                default-brightness-level = <100>;', s)
if n != 1:
    sys.exit("backlight node not found in Pimoroni's overlay")
# Switch the PWM block on and give it GPIO 19 (PWM1, Alt5) in this same
# overlay, rather than relying on a second dtoverlay=pwm line.
pwm = """    fragment@5 {
        target = <&gpio>;
        __overlay__ {
            epic_pwm_pins: epic_pwm_pins {
                brcm,pins = <19>;
                brcm,function = <2>;
            };
        };
    };
    fragment@6 {
        target = <&pwm>;
        __overlay__ {
            pinctrl-names = "default";
            pinctrl-0 = <&epic_pwm_pins>;
            status = "okay";
        };
    };
    __overrides__ {"""
new, n = re.subn(r"    __overrides__ \{", lambda m: pwm, new)
if n != 1:
    sys.exit("__overrides__ not found in Pimoroni's overlay")
open(sys.argv[2], "w").write(new)
PYEOF
dtc -q -@ -I dts -O dtb -o "$OVERLAY_DIR/hyperpixel2r.dtbo" "$PREFIX/vendor/hyperpixel2r-epic.dts"
ok "Installed $OVERLAY_DIR/hyperpixel2r.dtbo (backlight through pwm-backlight)"

info "Installing panel init script and service"
# A copy left by Pimoroni's own installer would run a second init; ours replaces it.
if [ -f /usr/bin/hyperpixel2r-init ]; then
    rm -f /usr/bin/hyperpixel2r-init
    warn "Removed /usr/bin/hyperpixel2r-init from Pimoroni's installer; ours is in /usr/local/bin."
fi
# Upstream script starts with '#!/usr/bin/env python'; Bookworm has no 'python'.
sed '1s|^#!.*python.*$|#!/usr/bin/python3|' "$VENDOR_DIR/dist/hyperpixel2r-init" > /usr/local/bin/hyperpixel2r-init
chmod 755 /usr/local/bin/hyperpixel2r-init
install -m 644 "$REPO_DIR/system/hyperpixel2r-init.service" /etc/systemd/system/hyperpixel2r-init.service
systemctl daemon-reload
systemctl enable -q hyperpixel2r-init.service
ok "hyperpixel2r-init.service enabled"

# --- config.txt ----------------------------------------------------------------
info "Updating $CONFIG"
backup="$CONFIG.epic-backup-$(date +%Y%m%d-%H%M%S)"
cp "$CONFIG" "$backup"
ok "Backup: $backup"

# Comment out lines that conflict with the DPI display (tagged so uninstall can restore them).
disable_line() {
    local pattern="$1"
    if grep -Eq "^${pattern}" "$CONFIG"; then
        sed -i -E "s|^(${pattern}.*)$|${DISABLED_TAG}\\1|" "$CONFIG"
        ok "Disabled: $(grep -E "^${DISABLED_TAG}${pattern}" "$CONFIG" | head -1 | sed "s|^${DISABLED_TAG}||")"
    fi
}
disable_line 'dtoverlay=vc4-kms-v3d'
disable_line 'dtoverlay=vc4-fkms-v3d'
disable_line 'dtparam=spi=on'
disable_line 'dtparam=i2c_arm=on'
disable_line 'dtparam=audio=on'
# Pimoroni's installer appends these loose lines; drop them, the block below owns them.
sed -i -E '/^(dtoverlay=hyperpixel2r|enable_dpi_lcd=1|dpi_group=2|dpi_mode=87|dpi_output_format=0x7f216|dpi_timings=480 0 10 16 55)/d' "$CONFIG"

# Replace our managed block.
sed -i "/^${MARK_BEGIN//\//\\/}\$/,/^${MARK_END//\//\\/}\$/d" "$CONFIG"
cat >> "$CONFIG" <<EOF
$MARK_BEGIN
[all]
dtoverlay=hyperpixel2r
enable_dpi_lcd=1
display_default_lcd=1
dpi_group=2
dpi_mode=87
dpi_output_format=0x7f216
dpi_timings=480 0 10 16 55 480 0 15 60 15 0 0 0 60 0 19200000 6
$MARK_END
EOF
ok "Display block written"

# The console would blank the screen after 10 minutes, and the kernel's
# gpio-backlight driver then switches the backlight pin away from the viewer.
CMDLINE="$BOOT_DIR/cmdline.txt"
if [ -f "$CMDLINE" ] && ! grep -q 'consoleblank=0' "$CMDLINE"; then
    cp "$CMDLINE" "$CMDLINE.epic-backup-$(date +%Y%m%d-%H%M%S)"
    sed -i '1 s/$/ consoleblank=0/' "$CMDLINE"
    ok "Console blanking off (consoleblank=0 in cmdline.txt)"
fi

# --- Tools ---------------------------------------------------------------------
info "Installing display check"
install -m 755 "$REPO_DIR/tools/epic-check" /usr/local/bin/epic-check
ok "epic-check"
}

# --- Git checkout for epic-update ------------------------------------------------
setup_checkout() {
    command -v git >/dev/null 2>&1 || apt-get install -y -qq git
    # --no-optional-locks: as root, never rewrite the user's .git/index (it would
    # become root-owned and block their next git pull).
    rgit() { git --no-optional-locks -c safe.directory="$REPO_DIR" -C "$REPO_DIR" "$@"; }
    if rgit rev-parse --git-dir >/dev/null 2>&1; then
        rgit describe --tags --always --dirty --match "v[0-9]*" > "$APP_DIR/epic/VERSION" 2>/dev/null || true
    fi
    if [ "$REPO_DIR" = "$SRC_DIR" ] || [ -d "$SRC_DIR/.git" ]; then
        ok "Updates: sudo epic-update (checkout in $SRC_DIR)"
        return
    fi
    if ! rgit rev-parse --git-dir >/dev/null 2>&1; then
        warn "$REPO_DIR is not a git clone (no .git folder): epic-update is not available."
        return
    fi
    url="$(rgit remote get-url origin 2>/dev/null || echo "$DEFAULT_REMOTE")"
    case "$url" in http*|git@*|ssh:*|file:*|/*) ;; *) url="$DEFAULT_REMOTE" ;; esac
    # Cloned from the local copy: works offline and for a private repository.
    git -c safe.directory='*' clone -q --no-hardlinks "$REPO_DIR" "$SRC_DIR"
    git -C "$SRC_DIR" checkout -q --detach "$(rgit rev-parse HEAD)"
    git -C "$SRC_DIR" remote set-url origin "$url"
    ok "Updates: sudo epic-update (from $url)"
}

# --- Viewer --------------------------------------------------------------------
install_app() {
    info "Installing the EPIC viewer"
    need=""
    for pkg in python3-pygame avahi-utils; do dpkg -s "$pkg" >/dev/null 2>&1 || need="$need $pkg"; done
    if [ -n "$need" ]; then
        export DEBIAN_FRONTEND=noninteractive
        [ "$APP_ONLY" -eq 1 ] && apt-get update -qq
        apt-get install -y -qq $need
    fi
    ok "python3-pygame $(dpkg-query -W -f='${Version}' python3-pygame), avahi-utils (announces epic-XXXX.local)"

    mkdir -p "$APP_DIR"
    rm -rf "$APP_DIR/epic"
    cp -r "$REPO_DIR/epic" "$APP_DIR/epic"
    find "$APP_DIR" -name __pycache__ -type d -prune -exec rm -rf {} +
    cat > /usr/local/bin/epic <<'EOF2'
#!/bin/sh
# Run the viewer by hand. Stop the service first: sudo systemctl stop epic
PYTHONPATH=/opt/epic/app PYTHONDONTWRITEBYTECODE=1 exec /usr/bin/python3 -m epic "$@"
EOF2
    chmod 755 /usr/local/bin/epic
    install -m 755 "$REPO_DIR/tools/epic-update.py" /usr/local/bin/epic-update
    install -m 644 "$REPO_DIR/system/epic-update.service" /etc/systemd/system/epic-update.service
    ok "App in $APP_DIR, command: epic"
    setup_checkout

    mkdir -p "$ETC_DIR"
    if [ ! -f "$ETC_DIR/config.json" ]; then
        install -m 644 "$REPO_DIR/config.example.json" "$ETC_DIR/config.json"
        ok "New config $ETC_DIR/config.json (change it on the settings page)"
    else
        ok "Kept existing $ETC_DIR/config.json"
    fi

    # Wi-Fi setup network: NetworkManager's hotspot answers every DNS name with
    # the Pi's own address, so phones open the setup page by themselves.
    if command -v nmcli >/dev/null 2>&1; then
        for pkg in dnsmasq-base iw python3-qrcode; do
            dpkg -s "$pkg" >/dev/null 2>&1 || apt-get install -y -qq "$pkg"
        done
        mkdir -p /etc/NetworkManager/dnsmasq-shared.d
        echo "address=/#/10.42.0.1" > /etc/NetworkManager/dnsmasq-shared.d/epic-captive.conf
        ok "Wi-Fi setup network ready (starts when there is no Wi-Fi, or from the quick menu)"
    else
        warn "NetworkManager (nmcli) not found: the Wi-Fi setup network is not available."
    fi

    install -m 644 "$REPO_DIR/system/epic.service" /etc/systemd/system/epic.service
    systemctl daemon-reload
    systemctl enable -q epic.service
    # The login prompt on the round screen is not needed (SSH still works) and
    # would fight the viewer for the framebuffer.
    systemctl disable -q --now getty@tty1.service 2>/dev/null || true
    if [ -e /dev/fb0 ] && grep -qx '480,480' /sys/class/graphics/fb0/virtual_size 2>/dev/null; then
        systemctl restart epic.service
        ok "epic.service enabled and (re)started"
    else
        ok "epic.service enabled; it starts after the power cycle"
    fi
}

if [ "$APP_ONLY" -eq 1 ]; then
    install_app
    echo
    info "Done. Logs: journalctl -u epic -f"
    exit 0
fi

install_display
install_app

echo
info "Done. Next steps:"
echo "  1. Power-cycle the Pi (unplug for 10 s). A warm reboot can leave the panel black."
echo "     The viewer starts by itself. Logs: journalctl -u epic -f"
echo "  2. Settings: http://$(hostname).local/ (or the Pi's IP address)"
echo "  3. Display trouble? Run epic-check."

if [ "$DO_REBOOT" -eq 1 ]; then
    info "Rebooting"
    systemctl reboot
fi
