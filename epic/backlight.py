"""Backlight of the HyperPixel 2.1 Round: GPIO 19.

The Pimoroni overlay drives GPIO 19 as a plain on/off "gpio-backlight". For
dimming, GPIO 19 is switched to its PWM1 function (ALT5) and the BCM2835's PWM
block is programmed directly through /dev/mem, as the old brightness.sh did
with WiringPi's gpio tool (which Bookworm no longer has). Audio is off in
config.txt, so nothing else uses the PWM block.

If the PWM block does not start (its clock does not run, or a register does
not take the value written), GPIO 19 becomes a plain output instead: on/off
only, the same as "pinctrl set 19 op dh". Without /dev/mem (not root, not a
Pi) it falls back to on/off through /sys/class/backlight, and on a PC it does
nothing.
"""
import glob
import logging
import mmap
import os
import struct
import time

log = logging.getLogger(__name__)

PIN = 19
GPIO_OFF, PWM_OFF, CLK_OFF = 0x200000, 0x20C000, 0x101000
CM_PASSWD = 0x5A000000
CM_PWMCTL, CM_PWMDIV = 0xA0, 0xA4
PWM_CTL, PWM_RNG2, PWM_DAT2 = 0x00, 0x20, 0x24
GPSET0, GPCLR0 = 0x1C, 0x28
PWM_CHANNEL = 1                       # GPIO 19 is PWM1
PWM_DIR = f"/sys/class/pwm/pwmchip0/pwm{PWM_CHANNEL}"
PWM_PERIOD_NS = 1000000               # 1 kHz
PWEN2, MSEN2 = 1 << 8, 1 << 15
RANGE = 1024
CLOCK_DIV = 32            # 19.2 MHz / 32 / 1024: about 590 Hz, no visible flicker


def peripheral_base():
    """0x20000000 on the Zero W (BCM2835), 0x3F000000 on a Zero 2 W / Pi 3."""
    try:
        with open("/proc/device-tree/soc/ranges", "rb") as f:
            ranges = f.read()
        base = struct.unpack(">I", ranges[4:8])[0]
        if base == 0:   # 64-bit address cells (Pi 4)
            base = struct.unpack(">I", ranges[8:12])[0]
        return base
    except (OSError, struct.error):
        return 0x20000000


class Backlight:
    def __init__(self, dimming=False):
        self.mem = None
        self.level = None
        self.sysfs = None
        self.max = None
        if self._sysfs_pwm():
            # GPIO 19 belongs to the PWM block (dtoverlay=pwm,pin=19,func=2) and
            # no kernel backlight driver claims it: dim through /sys/class/pwm.
            self.on_off = False
            self.mem = None
            log.info("Backlight: PWM through %s", PWM_DIR)
            return
        if not dimming and not glob.glob("/sys/class/backlight/*") and os.path.isdir("/proc/device-tree"):
            # No kernel backlight driver (our overlay leaves it out) and no
            # /sys/class/pwm: GPIO 19 may sit in its PWM function with the PWM
            # block off, which is dark. Make it a plain output, on.
            try:
                self._map()
                self.mem = "gpio"
                self.on_off = False
                self._gpio_output()
                log.warning("Backlight: no PWM in /sys/class/pwm; GPIO 19 on/off only")
                return
            except OSError as e:
                log.warning("Backlight: cannot switch GPIO 19 on (%s)", e)
        if not dimming:
            # As PiZeroAirRadar: GPIO 19 stays with the kernel and the screen is on.
            # Only "screen off at night" switches it, through the kernel's own driver.
            paths = glob.glob("/sys/class/backlight/*/bl_power")
            self.sysfs = paths[0] if paths else None
            self.on_off = True
            log.info("Backlight: left to the kernel (dimming off)%s",
                     f"; night off through {self.sysfs}" if self.sysfs else "")
            return
        self.on_off = False
        try:
            base = peripheral_base()
            if base not in (0x20000000, 0x3F000000):
                raise OSError(f"peripheral base {base:#x} has a different PWM clock")
            self._map(base)
            self.mem = True
            self._kernel_on()
            if self._setup():
                log.info("Backlight: PWM on GPIO %d", PIN)
            else:
                self.mem = "gpio"
                self._gpio_output()
                log.warning("Backlight: PWM did not start (%s); GPIO %d on/off only, no dimming",
                            self._registers(), PIN)
        except (OSError, ValueError) as e:
            self.mem = None
            paths = glob.glob("/sys/class/backlight/*/bl_power")
            self.sysfs = paths[0] if paths else None
            if self.sysfs:
                log.info("Backlight: on/off only through %s (%s)", self.sysfs, e)
            elif os.name == "posix" and os.path.exists("/proc/device-tree"):
                log.warning("Backlight: no control (%s)", e)

    def _map(self, base=None):
        base = base or peripheral_base()
        fd = os.open("/dev/mem", os.O_RDWR | getattr(os, "O_SYNC", 0))
        try:
            self.gpio = mmap.mmap(fd, 4096, offset=base + GPIO_OFF)
            self.pwm = mmap.mmap(fd, 4096, offset=base + PWM_OFF)
            self.clk = mmap.mmap(fd, 4096, offset=base + CLK_OFF)
        finally:
            os.close(fd)

    def _sysfs_pwm(self):
        """Export PWM1 (GPIO 19), set a 1 kHz period, full on, enable. False if
        any step fails (then the other ways below are tried)."""
        chip = "/sys/class/pwm/pwmchip0"
        if not os.path.isdir(chip):
            return False
        try:
            if not os.path.isdir(PWM_DIR):
                with open(os.path.join(chip, "export"), "w") as f:
                    f.write(str(PWM_CHANNEL))
                for _ in range(50):         # udev makes the files writable shortly after
                    if os.access(os.path.join(PWM_DIR, "period"), os.W_OK):
                        break
                    time.sleep(0.02)
            self._pwm_write("duty_cycle", 0)            # must not exceed the period
            self._pwm_write("period", PWM_PERIOD_NS)
            self._pwm_write("duty_cycle", PWM_PERIOD_NS)
            self._pwm_write("enable", 1)
            self.max = PWM_PERIOD_NS
            return True
        except OSError as e:
            log.warning("Backlight: /sys/class/pwm did not work (%s)", e)
            return False

    @staticmethod
    def _pwm_write(name, value):
        with open(os.path.join(PWM_DIR, name), "w") as f:
            f.write(str(value))

    @staticmethod
    def _kernel_on():
        """Tell the kernel's gpio-backlight driver (from the overlay) that the
        backlight is on. That driver still owns GPIO 19: whenever it applies its
        own state (screen blanking, fb events) it switches the pin back to a
        plain output, and with its state "off" that turns the screen dark, which
        PiZeroAirRadar never runs into because it leaves GPIO 19 alone."""
        for d in glob.glob("/sys/class/backlight/*"):
            for name, value in (("bl_power", "0"), ("brightness", None)):
                try:
                    if value is None:
                        with open(os.path.join(d, "max_brightness")) as f:
                            value = f.read().strip()
                    with open(os.path.join(d, name), "w") as f:
                        f.write(value)
                except OSError:
                    pass

    @staticmethod
    def _rd(m, off):
        return struct.unpack_from("<I", m, off)[0]

    @staticmethod
    def _wr(m, off, value):
        struct.pack_into("<I", m, off, value & 0xFFFFFFFF)

    def _setup(self):
        # GPIO 19 -> ALT5 (PWM1). Function select register 1, bits 27..29.
        sel = self._rd(self.gpio, 0x04)
        sel = (sel & ~(7 << 27)) | (2 << 27)
        self._wr(self.gpio, 0x04, sel)
        # Channel 2 off, then the PWM clock: oscillator (19.2 MHz) / CLOCK_DIV.
        self._wr(self.pwm, PWM_CTL, self._rd(self.pwm, PWM_CTL) & ~0xFF00)
        self._wr(self.clk, CM_PWMCTL, CM_PASSWD | (self._rd(self.clk, CM_PWMCTL) & ~0x10 & 0xFFF))
        for _ in range(100):
            if not self._rd(self.clk, CM_PWMCTL) & 0x80:   # BUSY
                break
            time.sleep(0.001)
        self._wr(self.clk, CM_PWMDIV, CM_PASSWD | (CLOCK_DIV << 12))
        self._wr(self.clk, CM_PWMCTL, CM_PASSWD | 0x10 | 1)
        time.sleep(0.001)
        self._wr(self.pwm, PWM_RNG2, RANGE)
        self._wr(self.pwm, PWM_DAT2, RANGE)
        self._wr(self.pwm, PWM_CTL, (self._rd(self.pwm, PWM_CTL) & ~0xFF00) | PWEN2 | MSEN2)
        time.sleep(0.001)
        return self._running()

    def _running(self):
        """The clock runs (BUSY), the channel is on and the registers hold what was written."""
        return (self._rd(self.clk, CM_PWMCTL) & 0x80 != 0
                and self._rd(self.pwm, PWM_CTL) & (PWEN2 | MSEN2) == (PWEN2 | MSEN2)
                and self._rd(self.pwm, PWM_RNG2) == RANGE
                and (self._rd(self.gpio, 0x04) >> 27) & 7 == 2)

    def _registers(self):
        return (f"clk ctl {self._rd(self.clk, CM_PWMCTL):#x} div {self._rd(self.clk, CM_PWMDIV):#x}, "
                f"pwm ctl {self._rd(self.pwm, PWM_CTL):#x} sta {self._rd(self.pwm, 0x04):#x} "
                f"rng2 {self._rd(self.pwm, PWM_RNG2)}, fsel1 {self._rd(self.gpio, 0x04):#x}")

    def _gpio_output(self):
        """GPIO 19 as a plain output (function 001), switched on."""
        sel = self._rd(self.gpio, 0x04)
        self._wr(self.gpio, 0x04, (sel & ~(7 << 27)) | (1 << 27))
        self._wr(self.gpio, GPSET0, 1 << PIN)

    def set(self, percent):
        """0 = off, 100 = full."""
        percent = max(0, min(100, int(percent)))
        if self.max:
            if percent == self.level:
                return
            self.level = percent
            try:
                self._pwm_write("duty_cycle", round(self.max * percent / 100))
            except OSError as e:
                log.warning("Cannot set the backlight: %s", e)
            return
        if self.on_off:
            # Write only when switching to or from off: never touch it otherwise.
            if (percent == 0) != (self.level == 0 if self.level is not None else False):
                self.level = percent
                if self.sysfs:
                    try:
                        with open(self.sysfs, "w") as f:
                            f.write("4" if percent == 0 else "0")
                    except OSError as e:
                        log.warning("Cannot switch the backlight: %s", e)
            else:
                self.level = percent
            return
        if self.mem is True and not self._running():
            # Something switched GPIO 19 back (the kernel's gpio-backlight
            # driver, e.g. when the console blanks): take it again.
            log.warning("Backlight: GPIO 19 was switched away from PWM (%s); setting it up again", self._registers())
            self._setup()
            self.level = None
        if percent == self.level:
            return
        self.level = percent
        if self.mem == "gpio":
            self._wr(self.gpio, GPSET0 if percent else GPCLR0, 1 << PIN)
        elif self.mem:
            self._wr(self.pwm, PWM_DAT2, RANGE * percent // 100)
        elif self.sysfs:
            try:
                with open(self.sysfs, "w") as f:
                    f.write("1" if percent == 0 else "0")
            except OSError as e:
                log.warning("Cannot switch the backlight: %s", e)

    def close(self):
        """Leave the screen lit (the console may want it)."""
        if self.on_off and self.level != 0:
            return
        self.set(100)


def main():
    """Test by hand (stop the viewer first): sudo systemctl stop epic, then
    sudo PYTHONPATH=/opt/epic/app python3 -m epic.backlight"""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    b = Backlight(dimming=True)
    mode = ("PWM through " + PWM_DIR if b.max else
            {True: "PWM", "gpio": "GPIO on/off"}.get(b.mem, "sysfs on/off" if b.sysfs else "none"))
    print(f"Mode: {mode}")
    if b.mem:
        print("Registers:", b._registers())
    for pct in (100, 50, 10, 0, 100):
        print(f"{pct}% for 3 s")
        b.set(pct)
        time.sleep(3)


if __name__ == "__main__":
    main()
