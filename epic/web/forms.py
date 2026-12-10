"""Reading and checking what the settings page and the Wi-Fi page post.

The checks on the values themselves are in config.normalize(), shared with the
config file; this module turns form fields into config values.
"""
from .. import wifi as wifi_mod
from ..config import LIMITS, TOGGLES, normalize
from .widgets import fmt

CHOICE_FIELDS = ("source", "earth_collection", "sun_channel", "sun_resolution", "night_from", "night_to",
                 "rotation", "update_channel", "auto_update_every", "language")
# wifi_setup is not on the form (it is a config-file option): keep its value.
FORM_TOGGLES = tuple(k for k in TOGGLES if k != "wifi_setup")
UPDATE_CHANNELS = ("stable", "alpha")


def first(form, name, default=""):
    """The first value of a form field, as parse_qs gives them."""
    return form.get(name, [default])[0]


def form_to_config(form, current):
    """Settings form fields -> (cfg, errors, raw values to show again on error)."""
    data = dict(current)
    raw = {}
    for key in LIMITS:
        if key == "web_port":
            continue
        raw[key] = first(form, key, fmt(current[key])).strip().replace(",", ".")
        data[key] = raw[key]
    for key in CHOICE_FIELDS:
        raw[key] = first(form, key, str(current[key])).strip()
        data[key] = raw[key]
    for key in FORM_TOGGLES:
        data[key] = first(form, key, "on" if current[key] else "off") == "on"
    cfg, errors = normalize(data)
    return cfg, errors, raw


def update_channel(form):
    """The channel picked on the page (it counts at once, also before SAVE), or None."""
    channel = first(form, "channel")
    return channel if channel in UPDATE_CHANNELS else None


def wifi_form(form):
    """Wi-Fi page -> (ssid, password, hidden, errors)."""
    from ..i18n import t
    ssid = first(form, "ssid_manual").strip() or first(form, "net")
    password = first(form, "password")
    errors = {}
    if not 1 <= len(ssid.encode("utf-8")) <= 32:
        errors["ssid"] = t("err_wifi_ssid")
    if not wifi_mod.valid_password(password):
        errors["password"] = t("err_wifi_password")
    return ssid, password, first(form, "hidden") == "on", errors
