"""Texts in the chosen language, for the settings page and the round screen.

Every text goes through t("key"). lang/en.py has the English for every key,
lang/nl.py the Dutch; a key a language leaves out falls back to English.
The config option "language" picks the language.

To add a language: lang/<code>.py with TEXTS, and an entry in LANGUAGES.
"""
from .lang import en, nl

# Code -> name in its own language, in the order the settings page shows them.
LANGUAGES = {"en": "ENGLISH", "nl": "NEDERLANDS"}
DEFAULT = "en"

TEXTS = {"en": en.TEXTS, "nl": nl.TEXTS}

_language = DEFAULT


def set_language(lang):
    global _language
    _language = lang if lang in LANGUAGES else DEFAULT


def language():
    return _language


def t(key, /, **values):
    """The text for key in the current language (English if not translated),
    with {name} placeholders filled from values. Not HTML-escaped."""
    text = TEXTS[_language].get(key) or TEXTS[DEFAULT][key]
    return text.format(**values) if values else text


def texts(prefix):
    """All texts whose key starts with prefix, in the current language (for app.js)."""
    return {k: t(k) for k in TEXTS[DEFAULT] if k.startswith(prefix)}
