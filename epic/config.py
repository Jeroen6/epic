"""Settings (the config file the settings page writes) and state (things the app
remembers by itself, like when it last checked for new images)."""
import json
import logging
import os
import re
import sys
import threading

from .i18n import LANGUAGES, t

log = logging.getLogger(__name__)

DEFAULTS = {
    # What to show: "earth" (DSCOVR EPIC) or "sun" (SDO AIA / HMI).
    "source": "earth",
    # Earth: "natural" or "enhanced" (colour-enhanced) images from the EPIC API.
    "earth_collection": "natural",
    "earth_keep": 14,             # images kept on the SD card, newest first
    "earth_check_minutes": 120,   # NASA publishes new images about once a day
    "earth_crop": True,           # zoom in so the earth fills the round screen
    "earth_slide_seconds": 20.0,
    "earth_fade_seconds": 1.0,
    # Sun: SDO channel (see sources.SUN_CHANNELS) and download size (512 or 1024 px).
    "sun_channel": "0193",
    "sun_resolution": 512,
    "sun_keep": 144,              # about a day at SDO's 10-minute cadence
    "sun_check_minutes": 10,
    "sun_remove_text": True,      # hide the caption SDO puts at the bottom
    "sun_slide_seconds": 0.6,
    "sun_fade_seconds": 0.5,
    # Tap to play all kept images as a short film; seconds per image.
    "play_frame_seconds": 0.15,
    # Frame rate during fades and playback. Between fades nothing is drawn.
    "fps": 15,
    # Date and time of the image along the bottom edge.
    "show_date": False,
    # Backlight, percent. Night: screen off between these local times.
    "brightness": 50,
    # Dimming drives the backlight pin (GPIO 19) with PWM. Off: the pin is left
    # to the kernel, as in PiZeroAirRadar, and the screen is simply on.
    "dimming": False,
    "night_off": False,
    "night_from": "23:00",
    "night_to": "07:00",
    # Turn the picture clockwise for a display mounted rotated in its case.
    "rotation": 0,
    # Only needed if touch turns out mirrored or rotated in the case.
    "touch_swap_xy": False,
    "touch_invert_x": False,
    "touch_invert_y": False,
    # Open the EPIC-setup-XXXX Wi-Fi when there is no network after boot, or on request.
    "wifi_setup": True,
    # Updates from GitHub: "stable" = newest release tag like v3.0.0, "alpha" = newest commit on main.
    "update_channel": "stable",
    "auto_update": False,
    "auto_update_every": "weekly",
    # Settings page: http://epic.local/ (0 turns it off).
    "web_port": 80,
    "language": "en",
}

SOURCES = ("earth", "sun")
COLLECTIONS = ("natural", "enhanced")
SUN_RESOLUTIONS = (512, 1024)

SYSTEM_CONFIG = "/etc/epic/config.json"
SYSTEM_STATE_DIR = "/var/lib/epic"

# Number limits, shared by the config file and the settings page.
LIMITS = {
    "earth_keep": (1, 100),
    "earth_check_minutes": (30, 1440),
    "earth_slide_seconds": (1.0, 3600.0),
    "earth_fade_seconds": (0.0, 10.0),
    "sun_keep": (2, 500),
    "sun_check_minutes": (5, 1440),
    "sun_slide_seconds": (0.2, 3600.0),
    "sun_fade_seconds": (0.0, 10.0),
    "play_frame_seconds": (0.05, 2.0),
    "fps": (5, 30),
    "brightness": (5, 100),
    "web_port": (0, 65535),
}
INTEGERS = ("earth_keep", "earth_check_minutes", "sun_keep", "sun_check_minutes", "fps", "brightness", "web_port")
TOGGLES = ("earth_crop", "sun_remove_text", "show_date", "dimming", "night_off", "touch_swap_xy", "touch_invert_x",
           "touch_invert_y", "wifi_setup", "auto_update")
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def default_config_path():
    env = os.environ.get("EPIC_CONFIG")
    if env:
        return env
    for path in (SYSTEM_CONFIG, "config.json"):
        if os.path.isfile(path):
            return path
    return None


def state_dir():
    """Where images and state go: /var/lib/epic on the Pi, ~/.epic elsewhere."""
    if sys.platform != "win32" and os.access(SYSTEM_STATE_DIR, os.W_OK):
        return SYSTEM_STATE_DIR
    d = os.path.join(os.path.expanduser("~"), ".epic")
    os.makedirs(d, exist_ok=True)
    return d


def writable_config_path(path):
    """Where the settings page saves: the loaded file, else the system or local one."""
    if path:
        return path
    if sys.platform != "win32" and os.access(os.path.dirname(SYSTEM_CONFIG), os.W_OK):
        return SYSTEM_CONFIG
    return "config.json"


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def normalize(data):
    """Merge data over DEFAULTS and check it. Returns (cfg, errors); cfg is
    usable even when there are errors (bad values fall back to defaults)."""
    from .sources import SUN_CHANNELS
    cfg = dict(DEFAULTS)
    errors = {}
    for key, value in data.items():
        if key.startswith("_"):
            continue  # comments
        if key not in DEFAULTS:
            log.warning("Unknown config key %r ignored", key)
            continue
        cfg[key] = value

    def bad(key, msg):
        errors[key] = msg
        cfg[key] = DEFAULTS[key]

    for key, (lo, hi) in LIMITS.items():
        try:
            v = float(cfg[key])
            if v != v or not lo <= v <= hi:
                raise ValueError
            cfg[key] = int(round(v)) if key in INTEGERS else v
        except (TypeError, ValueError):
            bad(key, t("cfg_number", lo=f"{lo:g}", hi=f"{hi:g}"))
    if cfg["source"] not in SOURCES:
        bad("source", t("cfg_choice"))
    if cfg["earth_collection"] not in COLLECTIONS:
        bad("earth_collection", t("cfg_choice"))
    if cfg["sun_channel"] not in SUN_CHANNELS:
        bad("sun_channel", t("cfg_choice"))
    try:
        cfg["sun_resolution"] = int(cfg["sun_resolution"])
        if cfg["sun_resolution"] not in SUN_RESOLUTIONS:
            raise ValueError
    except (TypeError, ValueError):
        bad("sun_resolution", t("cfg_choice"))
    for key in ("night_from", "night_to"):
        m = TIME_RE.match(str(cfg[key]).strip())
        if m:
            cfg[key] = f"{int(m.group(1)):02d}:{m.group(2)}"
        else:
            bad(key, t("cfg_time"))
    try:
        cfg["rotation"] = int(float(cfg["rotation"]))
        if cfg["rotation"] not in (0, 90, 180, 270):
            raise ValueError
    except (TypeError, ValueError):
        bad("rotation", t("cfg_rotation"))
    cfg["update_channel"] = {"release": "stable", "main": "alpha"}.get(cfg["update_channel"], cfg["update_channel"])
    if cfg["update_channel"] not in ("stable", "alpha"):
        bad("update_channel", t("cfg_choice"))
    if cfg["auto_update_every"] not in ("daily", "weekly", "monthly"):
        bad("auto_update_every", t("cfg_choice"))
    if cfg["language"] not in LANGUAGES:
        bad("language", t("cfg_choice"))
    for key in TOGGLES:
        cfg[key] = bool(cfg[key])
    return cfg, errors


def load_config(path):
    data = {}
    if path:
        try:
            data = _read_json(path)
            log.info("Config: %s", path)
        except (OSError, ValueError) as e:
            log.error("Cannot read config %s (%s); using defaults", path, e)
    else:
        log.info("No config file; using defaults")
    cfg, errors = normalize(data)
    for key, msg in errors.items():
        log.error("Config %s: %s; using the default", key, msg)
    return cfg


def save_config(path, cfg):
    """Write cfg atomically, keeping any _comment keys already in the file."""
    out = {}
    try:
        out = {k: v for k, v in _read_json(path).items() if k.startswith("_")}
    except (OSError, ValueError):
        pass
    out.update({k: cfg[k] for k in DEFAULTS})
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class State:
    """Small JSON file for what the app remembers by itself (last check times)."""

    def __init__(self, path):
        self.path = path
        self.data = {}
        self.lock = threading.Lock()
        try:
            self.data = _read_json(path)
        except (OSError, ValueError):
            pass

    def get(self, key, default=None):
        with self.lock:
            return self.data.get(key, default)

    def set(self, key, value):
        with self.lock:
            self.data[key] = value
            tmp = self.path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.data, f)
                os.replace(tmp, self.path)
            except OSError as e:
                log.warning("Cannot save state to %s: %s", self.path, e)
