"""The settings page and the Wi-Fi pages, one function per section.

Each function returns HTML; every text comes from t() (lang/en.py, lang/nl.py),
so the page has one set of templates for all languages. The HTTP side is in
server.py.
"""
import json
from html import escape as e

from .. import i18n
from .. import update
from .. import wifi as wifi_mod
from ..i18n import t
from ..sources import SUN_CHANNELS
from . import templates
from .netinfo import local_ip, mac_address
from .widgets import Fields, choice

# Status box: status key -> label st_<key>. The page's script updates these by id (st-<key>).
STATUS_ROWS = ("address", "showing", "pictures", "downloads", "last_check", "next_check", "screen", "uptime")


def page(title, body, js="", bar=None):
    """bar: the slim bar pinned to the top; by default the app's name and the page's title."""
    if bar is None:
        bar = f'<span class="app">{e(t("app_name"))}</span><span class="sub">{e(title.upper())}</span>'
    return templates.fill("page.html", lang=i18n.language(), title=e(title), css=templates.text("style.css"),
                          body=body, js=js, bar=bar)


# --- Settings page ---------------------------------------------------------------
def render_page(cfg, status, errors=None, raw=None, saved=False, wifi=None, failed=False):
    """The settings page. errors/raw: after a failed save, the messages and what
    was typed. wifi: None where Wi-Fi setup isn't available (desktop), else (ssid, signal)."""
    f = Fields(cfg, raw, errors)
    src = cfg["source"]
    bar = (f'<span class="app">{e(t("app_name"))}</span>'
           f'<div class="seg bar-src" role="group" aria-label="{e(t("h_pictures"))}">'
           + "".join(f'<button type="button" id="bar-{k}" class="{"on" if k == src else ""}" '
                     f'onclick="setSource(\'{k}\')">{e(t("mn_" + k))}</button>' for k in ("earth", "sun"))
           + f'</div><div id="st-health" class="badge {e(status.get("health_level", ""))}">'
           f'{e(status.get("health", t("health_waiting")))}</div>')
    body = (
        banner(saved, failed, f.errors)
        + section_gallery()
        + section_status(status)
        + '<form method="post" action="/">'
        + section_pictures(f)
        + section_display(f)
        + f'<section><h2>{t("h_wifi")}</h2>{section_wifi(wifi)}</section>'
        + section_software(f)
        + f'<button type="submit" class="save">{t("save")}</button></form>'
        + f'<footer>{t("footer", version=e(update.version()))}</footer>'
    )
    js = f"const T={js_texts()};\n" + templates.text("app.js")
    return page(t("settings_title"), body, js, bar=bar)


def js_texts():
    """Texts for app.js as a JavaScript object (safe inside <script>)."""
    texts = i18n.texts("js_")
    texts.update((c, t(c)) for c in ("stable", "alpha"))
    return json.dumps(texts, ensure_ascii=False).replace("</", "<\\/")


def banner(saved, failed, errors):
    if saved:
        return f'<div class="banner ok">{t("banner_saved")}</div>'
    if failed:
        return f'<div class="banner fail">{t("banner_save_failed")}</div>'
    if errors:
        return f'<div class="banner caution">{t("banner_check_fields")}</div>'
    return ""


def section_gallery():
    """The kept pictures, side by side to swipe through (filled in by app.js
    from /pictures.json), and the details of the one in the middle."""
    return (f'<div class="gallery" aria-label="{e(t("h_gallery"))}"><div id="snap" class="snap"></div>'
            f'<p id="g-empty" class="hint" hidden>{t("g_empty")}</p></div>'
            f'<section id="detail"><div class="row dim"><span id="d-pos"></span><span id="d-on"></span></div>'
            f'<dl class="stats" id="d-rows"></dl>'
            f'<div class="buttons"><button type="button" class="primary" id="d-show" onclick="showPic()">'
            f'{t("btn_show")}</button>'
            f'<button type="button" onclick="act(\'play\')">{t("btn_play")}</button>'
            f'<button type="button" onclick="act(\'check\')">{t("btn_check")}</button></div>'
            f'<div id="actmsg" class="hint" role="status"></div></section>')


def section_status(status):
    rows = "".join(f'<dt>{e(t("st_" + k))}</dt><dd id="st-{k}">{e(str(status.get(k, "")))}</dd>'
                   for k in STATUS_ROWS)
    rows += (f'<dt>{t("st_ip")}</dt><dd>{e(local_ip() or t("none"))}</dd>'
             f'<dt>{t("st_mac")}</dt><dd>{e(mac_address())}</dd>')
    return f'<section><h2>{t("h_status")}</h2><dl class="stats">{rows}</dl></section>'


def _when(text, fallback):
    """'2026-12-08 13:12:50' (UTC) or a datetime -> '8 DEC 2026 · 13:12' in local time."""
    import datetime
    when = fallback
    try:
        when = datetime.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        pass
    if when is None:
        return ""
    when = when.astimezone()
    return f"{when.day} {t('months').split()[when.month - 1]} {when.year} · {when:%H:%M}"


def picture_list(library, source, current_path):
    """For the gallery: every kept picture with what is known about it."""
    import os
    out = []
    for name in library.names():
        d = library.details(name)
        rows = [(t("pic_taken"), _when(d.get("taken"), source.picture_time(name)))]
        if source.kind == "earth":
            if "lat" in d and "lon" in d:
                rows.append((t("pic_centre"), f'{abs(d["lat"]):.1f}° {"N" if d["lat"] >= 0 else "S"}, '
                                               f'{abs(d["lon"]):.1f}° {"E" if d["lon"] >= 0 else "W"}'))
            if "distance_km" in d:
                rows.append((t("pic_distance"), f'{d["distance_km"]:,} km'.replace(",", " ")))
            kind = t("col_" + d.get("collection", source.cfg["earth_collection"]))
        else:
            kind = t("ch_" + d.get("channel", source.channel)).split(" · ")[0]
            if "resolution" in d:
                rows.append((t("pic_size"), f'{d["resolution"]} px'))
        out.append({"name": name, "kind": kind, "rows": rows})
    return {"source": source.kind, "current": os.path.basename(current_path or ""), "pictures": out}


def section_pictures(f):
    cfg = f.cfg
    channels = [(c, t("ch_" + c)) for c in SUN_CHANNELS]
    earth = (f'<fieldset id="box-earth" class="sourcebox"{"" if cfg["source"] == "earth" else " hidden"}>'
             f'<legend>{t("h_earth")}</legend>'
             f'<div class="hint credit">{t("credit_earth")} · '
             f'<a href="https://epic.gsfc.nasa.gov/" target="_blank" rel="noopener">epic.gsfc.nasa.gov</a></div>'
             f'<div class="label">{t("lbl_collection")}</div>'
             + choice("earth_collection", [("natural", t("col_natural")), ("enhanced", t("col_enhanced"))],
                      cfg["earth_collection"])
             + f'<div class="hint">{t("hint_collection")}</div>'
             + f.toggle("earth_crop")
             + '<div class="grid">'
             + f.number("earth_slide_seconds", "0.1", " (s)") + f.number("earth_fade_seconds", "0.1", " (s)")
             + f.number("earth_keep") + f.number("earth_check_minutes", "1", " (min)")
             + f'</div><div class="hint">{t("hint_earth")}</div></fieldset>')
    sun = (f'<fieldset id="box-sun" class="sourcebox"{"" if cfg["source"] == "sun" else " hidden"}>'
           f'<legend>{t("h_sun")}</legend>'
           f'<div class="hint credit">{t("credit_sun")} · '
           f'<a href="https://sdo.gsfc.nasa.gov/" target="_blank" rel="noopener">sdo.gsfc.nasa.gov</a></div>'
           f'<label for="sun_channel">{t("lbl_channel")}</label>' + f.select("sun_channel", channels)
           + f'<div class="hint">{t("hint_channel")}</div>'
           + f'<div class="label">{t("lbl_resolution")}</div>'
           + choice("sun_resolution", [("512", "512 PX"), ("1024", "1024 PX")], str(cfg["sun_resolution"]))
           + f.toggle("sun_remove_text")
           + '<div class="grid">'
           + f.number("sun_slide_seconds", "0.1", " (s)") + f.number("sun_fade_seconds", "0.1", " (s)")
           + f.number("sun_keep") + f.number("sun_check_minutes", "1", " (min)")
           + f'</div><div class="hint">{t("hint_sun")}</div></fieldset>')
    return (f'<section><h2>{t("h_pictures")}</h2>'
            + choice("source", [("earth", t("src_earth")), ("sun", t("src_sun"))], cfg["source"],
                     onchange="showSource()")
            + earth + sun
            + '<div class="grid">' + f.number("play_frame_seconds", "0.05", " (s)") + f.number("fps")
            + f'</div><div class="hint">{t("hint_play")}</div></section>')


def section_display(f):
    cfg = f.cfg
    return (f'<section><h2>{t("h_display")}</h2>'
            f'<div class="label">Language / Taal</div>'
            + choice("language", list(i18n.LANGUAGES.items()), cfg["language"])
            + f'<div class="field"><label for="brightness">{t("nf_brightness")} '
              f'<output id="brightness-out">{e(f.value("brightness"))}</output>%</label>'
              f'<input type="range" id="brightness" name="brightness" min="5" max="100" step="5" '
              f'value="{f.value("brightness")}" oninput="$(\'brightness-out\').value=this.value">'
              f'{f.error("brightness")}</div>'
            + f.toggle("dimming")
            + f'<div class="hint">{t("hint_dimming")}</div>'
            + f.toggle("show_date")
            + f.toggle("night_off")
            + '<div class="grid">' + f.time("night_from") + f.time("night_to") + "</div>"
            + f'<div class="hint">{t("hint_night")}</div>'
            + f'<div class="label">{t("lbl_rotation")}</div>'
            + choice("rotation", [(str(d), f"{d}°") for d in (0, 90, 180, 270)], str(cfg["rotation"]))
            + f.error("rotation")
            + f'<details><summary>{t("h_touch")}</summary>'
              f'<div style="display:flex;flex-direction:column;gap:10px">'
              f'<p class="hint" style="margin:0">{t("hint_touch")}</p>'
            + f.toggle("touch_swap_xy") + f.toggle("touch_invert_x") + f.toggle("touch_invert_y")
            + "</div></details></section>")


def section_wifi(wifi):
    """wifi: None on a desktop, else (ssid, signal) of the current network."""
    if wifi is None:
        return f'<p class="hint">{t("wifi_only_pi")}</p>'
    ssid, signal = wifi
    if ssid:
        now = f'<span>{e(ssid)}</span><span style="color:var(--green)">{e(t("wifi_connected", signal=signal))}</span>'
    else:
        now = f'<span>{t("wifi_none")}</span><span style="color:var(--amber)">{t("wifi_not_connected")}</span>'
    confirm = e(json.dumps(t("wifi_confirm", ap=wifi_mod.AP_SSID)))
    return (f'<div class="row">{now}</div>'
            f'<button type="submit" class="caution" formaction="/wifi/setup" formnovalidate '
            f'onclick="return confirm({confirm})">{t("wifi_start")}</button>'
            f'<div class="hint" style="color:var(--amber)">{t("wifi_caution")}</div>')


def section_software(f):
    if update.available():
        last = update.last_status()
        last_failed = ""
        if last.get("state") == "failed":
            msg = t("last_update_failed", message=last.get("message", ""))
            last_failed = f'<div class="hint caution-text">{e(msg)}</div>'
        upd = (f'{last_failed}<div id="updmsg" class="hint" role="status"></div>'
               f'<button type="button" onclick="checkUpdate()">{t("upd_check")}</button>'
               f'<button type="button" id="updinst" class="caution" hidden onclick="installUpdate()">'
               f'{t("upd_install")}</button>')
    else:
        upd = f'<p class="hint">{t("upd_unavailable")}</p>'
    return (f'<section><h2>{t("h_software")}</h2>'
            f'<div class="row"><span>{t("version")}</span><span id="st-version">{e(update.version())}</span></div>'
            + upd
            + f'<div class="label">{t("lbl_channel_upd")}</div>'
            + choice("update_channel", [(c, t(c)) for c in ("stable", "alpha")], f.cfg["update_channel"])
            + f'<div class="hint">{t("hint_channel_upd")}</div>'
            + f.toggle("auto_update")
            + f'<div class="label">{t("lbl_every")}</div>'
            + choice("auto_update_every", [(c, t(c)) for c in ("daily", "weekly", "monthly")],
                     f.cfg["auto_update_every"])
            + f'<div class="hint">{t("hint_auto_update")}</div></section>')


# --- Wi-Fi pages -----------------------------------------------------------------
def render_wifi(wifi, current, errors=None, done=None):
    """Wi-Fi page: in setup mode a network picker, otherwise the current network.
    wifi: the WifiManager (None on a desktop); current: (ssid, signal);
    done: message after a step was started."""
    if done:
        return page(t("wifi_title"), f'<div class="banner ok">{e(done)}</div><p class="sub">{t("wifi_done")}</p>')
    if wifi is None:
        return page(t("wifi_title"), f'<p class="sub">{t("wifi_only_pi")}</p><p><a href="/">{t("back")}</a></p>')
    st = wifi.status()
    if st["mode"] != "setup":
        return page(t("wifi_title"), wifi_change(current))
    return page(t("wifi_setup_title"), wifi_setup(st, errors or {}))


def wifi_change(current):
    ssid, signal = current
    now = t("wifi_now", ssid=e(ssid), signal=e(str(signal))) if ssid else t("wifi_now_none")
    return (f'<p class="sub">{now}</p><section><h2>{t("h_change_wifi")}</h2>'
            f'<p class="hint">{t("wifi_change_hint", ap=e(wifi_mod.AP_SSID))}</p>'
            f'<form method="post" action="/wifi/setup"><button type="submit" class="caution" style="width:100%">'
            f'{t("wifi_start")}</button></form></section><p><a href="/">{t("back")}</a></p>')


def wifi_setup(st, errors):
    networks = "".join(
        f'<label class="check"><input type="radio" name="net" value="{e(n["ssid"])}"'
        f'{" checked" if i == 0 else ""}> {e(n["ssid"])} <small class="hint">{n["signal"]}%'
        f'{"" if n["secure"] else " &middot; " + t("wifi_open")}</small></label>'
        for i, n in enumerate(st["networks"][:20]))
    if not networks:
        networks = f'<p class="hint">{t("wifi_no_networks")}</p>'
    message = f'<div class="banner caution">{e(st["message"])}</div>' if st["message"] else ""
    errs = "".join(f'<div class="err">{e(v)}</div>' for v in errors.values())
    return (f'<p class="sub">{t("wifi_choose")}</p>{message}<form method="post" action="/wifi">'
            f'<section><h2>{t("h_networks")}</h2>{networks}'
            f'<label for="ssid_manual">{t("wifi_type_name")}</label>'
            f'<input type="text" id="ssid_manual" name="ssid_manual" maxlength="32" autocomplete="off">'
            f'<label class="check" style="border:0"><input type="checkbox" name="hidden"> {t("wifi_hidden")}</label>'
            f'</section><section><h2>{t("h_password")}</h2>'
            f'<input type="password" id="password" name="password" maxlength="63" autocomplete="off">'
            f'<label class="check" style="border:0"><input type="checkbox" '
            f'onclick="password.type=this.checked?\'text\':\'password\'"> {t("wifi_show_password")}</label>'
            f'<div class="hint">{t("wifi_empty_open")}</div>{errs}</section>'
            f'<button type="submit" class="save">{t("wifi_join")}</button></form>')


def self_check():
    """Render every page once in every language with the default settings: fails
    loudly when a text is missing. Run by the updater before it installs."""
    from ..config import normalize
    cfg, _ = normalize({})

    class Wifi:
        def __init__(self, mode):
            self.mode = mode

        def status(self):
            return {"mode": self.mode, "message": "x", "networks": [{"ssid": "x", "signal": 50, "secure": False}]}

    for lang in i18n.LANGUAGES:
        i18n.set_language(lang)
        render_page(cfg, {}, errors={"earth_keep": "x"}, raw={}, wifi=("x", "50"))
        render_page(cfg, {}, wifi=None, saved=True)

        class Lib:
            def names(self):
                return ["epic_1b_20261208131250.jpg"]

            def details(self, name):
                return {"taken": "2026-12-08 13:12:50", "lat": -21.4, "lon": -18.0, "distance_km": 1490000}

        from ..sources import make_source
        json.dumps(picture_list(Lib(), make_source(cfg), None))
        render_wifi(Wifi("setup"), (None, None), errors={"ssid": "x"})
        render_wifi(Wifi("client"), ("x", "50"))
        render_wifi(Wifi("client"), (None, None))
        render_wifi(None, (None, None))
        render_wifi(None, (None, None), done="x")
    i18n.set_language(i18n.DEFAULT)
