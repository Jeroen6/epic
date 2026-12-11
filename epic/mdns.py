"""A name on the local network that is unique to this viewer.

Every Pi answers to its hostname (epic.local, set in Raspberry Pi Imager). With
two viewers on one network both are called epic, and Avahi renames the second
one to epic-2.local, so a fixed "epic.local" on the screen would lead to the
wrong one. So each viewer also announces epic-89ab.local: the last four hex
digits of its Wi-Fi MAC address, the same as its setup network EPIC-setup-89AB.
The screen and the QR code show that name.

Needs avahi-publish (package avahi-utils, installed by install.sh); without it,
or on a PC, the name shown is the hostname.
"""
import logging
import shutil
import socket
import subprocess
import uuid

log = logging.getLogger(__name__)

IFACE = "wlan0"


def device_id():
    """'89ab': the last four hex digits of the Wi-Fi MAC address (any MAC on a PC)."""
    try:
        with open(f"/sys/class/net/{IFACE}/address") as f:
            mac = f.read().strip().replace(":", "")
        if len(mac) == 12:
            return mac[-4:].lower()
    except OSError:
        pass
    return f"{uuid.getnode() & 0xffff:04x}"


def hostname_local():
    return socket.gethostname().split(".")[0].lower() + ".local"


def unique_local():
    return f"epic-{device_id()}.local"


class Alias:
    """Keeps avahi-publish announcing unique_local() for the current IP address.
    tick(ip) once in a while; name() is what to show."""

    def __init__(self):
        self.tool = shutil.which("avahi-publish")
        self.proc = None
        self.ip = None

    def name(self):
        return unique_local() if self.proc is not None and self.proc.poll() is None else hostname_local()

    def tick(self, ip):
        if not self.tool:
            return
        if self.proc is not None and (self.proc.poll() is not None or ip != self.ip):
            self.stop()
        if self.proc is None and ip:
            try:
                self.proc = subprocess.Popen([self.tool, "-a", "-R", unique_local(), ip],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.ip = ip
                log.info("Announcing %s for %s", unique_local(), ip)
            except OSError as e:
                log.warning("avahi-publish: %s", e)
                self.tool = None

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
