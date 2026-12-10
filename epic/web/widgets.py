"""Small pieces of HTML the settings form repeats: fields, toggles, button rows.
Every text that comes from the config or the visitor is escaped."""
from html import escape as e

from ..i18n import t


def fmt(v):
    """A config value as shown in a form field: 10.0 -> "10"."""
    return f"{v:g}" if isinstance(v, float) else str(v)


class Fields:
    """Builds form fields for cfg; after a failed save, shows what was typed
    (raw) and the error for each field."""

    def __init__(self, cfg, raw=None, errors=None):
        self.cfg = cfg
        self.raw = raw or {}
        self.errors = errors or {}

    def value(self, key, default=None):
        """Escaped value for a field: what was typed, else the setting."""
        return e(str(self.raw.get(key, fmt(self.cfg[key]) if default is None else default)))

    def error(self, key):
        return f'<div class="err">{e(self.errors[key])}</div>' if key in self.errors else ""

    def number(self, key, step="1", unit=""):
        return (f'<div class="field"><label for="{key}">{e(t("nf_" + key))}{unit}</label>'
                f'<input type="number" id="{key}" name="{key}" step="{step}" value="{self.value(key)}">'
                f'{self.error(key)}</div>')

    def time(self, key):
        return (f'<div class="field"><label for="{key}">{e(t("nf_" + key))}</label>'
                f'<input type="time" id="{key}" name="{key}" value="{self.value(key)}">{self.error(key)}</div>')

    def toggle(self, key):
        """ON / OFF pair for a True / False setting."""
        label = t("tg_" + key)
        on = "on" if self.cfg[key] else "off"
        return (f'<div class="toggle" role="radiogroup" aria-label="{e(label)}"><span class="label">{e(label)}</span>'
                f'{choice(key, (("on", t("on")), ("off", t("off"))), on)}</div>')

    def select(self, key, options):
        """options: (value, label)."""
        current = str(self.cfg[key])
        opts = "".join(f'<option value="{e(v)}"{" selected" if v == current else ""}>{e(label)}</option>'
                       for v, label in options)
        return f'<select id="{key}" name="{key}">{opts}</select>{self.error(key)}'


def choice(name, options, current, onchange=""):
    """Buttons that act as one choice (radio inputs underneath). options: (value, label)."""
    js = f' onchange="{e(onchange)}"' if onchange else ""
    return '<div class="seg">' + "".join(
        f'<label><input type="radio" name="{name}" value="{e(v)}"{" checked" if v == current else ""}'
        f'{" class=off" if v == "off" else ""}{js}><span>{e(label)}</span></label>'
        for v, label in options) + "</div>"
