"""The web server: routes each request to a page, a JSON answer or a file.

Standard library only (http.server), so nothing extra to install on the Pi.
The page writes the config file; the main loop picks the new settings up
within a fraction of a second, so saving needs no restart.
"""
import json
import logging
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .. import i18n
from .. import update
from .. import wifi as wifi_mod
from ..config import save_config
from ..i18n import t
from . import forms
from .netinfo import local_ip
from .pages import picture_list, render_page, render_wifi

log = logging.getLogger(__name__)
MAX_BODY = 16 * 1024

FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fonts")
FONTS = {"it-400.ttf": "InterTight-Regular.ttf", "it-500.ttf": "InterTight-Medium.ttf",
         "it-600.ttf": "InterTight-SemiBold.ttf", "it-700.ttf": "InterTight-Bold.ttf"}
POST_PATHS = ("/", "/action", "/wifi", "/wifi/setup", "/update/check", "/update/install")
ACTIONS = ("next", "play", "check", "show", "source")
PICTURE_NAME = re.compile(r"^[A-Za-z0-9_]+\.jpg$")


class Handler(BaseHTTPRequestHandler):
    """One request. self.app is the WebServer (set on a subclass in WebServer.start)."""
    server_version = "EPIC"
    sys_version = ""
    app = None

    def log_message(self, fmt_, *args):
        log.debug("%s %s", self.address_string(), fmt_ % args)

    # --- Answers -------------------------------------------------------------
    def _send(self, code, body, ctype="text/html; charset=utf-8", headers=()):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, obj, **kw):
        self._send(200, json.dumps(obj, **kw), "application/json")

    def _not_found(self):
        self._send(404, "Not found", "text/plain")

    def _redirect(self, code, location):
        self._send(code, "", headers=[("Location", location)])

    def _send_file(self, path, ctype, cache="max-age=604800"):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except (OSError, TypeError):
            return self._not_found()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_picture(self, path):
        kind, _, name = path[1:].partition("/")
        lib, _src = self.app.get_library()
        if not PICTURE_NAME.match(name) or not lib.has(name):
            return self._not_found()
        file = lib.thumb(name) if kind == "thumb" else os.path.join(lib.folder, name)
        self._send_file(file, "image/jpeg", cache="max-age=86400")

    # --- Wi-Fi state ---------------------------------------------------------
    def _setup_mode(self):
        return self.app.wifi is not None and self.app.wifi.mode == "setup"

    def _current_wifi(self):
        return wifi_mod.current_wifi() if self.app.wifi is not None else (None, None)

    def _settings_page(self, code=200, **kw):
        app = self.app
        wifi = self._current_wifi() if app.wifi is not None else None
        self._send(code, render_page(app.current(), app.get_status(), wifi=wifi, **kw))

    # --- GET -----------------------------------------------------------------
    def do_GET(self):
        i18n.set_language(self.app.current().get("language"))
        url = urlsplit(self.path)
        path = url.path
        if self._setup_mode():
            # Captive portal: every page a phone asks for leads to the Wi-Fi page.
            host = self.headers.get("Host", "").split(":")[0]
            if (path != "/wifi" and not path.startswith("/fonts/")) or host != wifi_mod.AP_IP:
                return self._redirect(302, f"http://{wifi_mod.AP_IP}/wifi")
        if path == "/wifi":
            self._send(200, render_wifi(self.app.wifi, self._current_wifi()))
        elif path == "/":
            self._settings_page(saved="saved=1" in (url.query or ""))
        elif path.startswith("/fonts/") and path[7:] in FONTS:
            self._send_file(os.path.join(FONT_DIR, FONTS[path[7:]]), "font/ttf")
        elif path == "/current.jpg":
            self._send_file(self.app.get_current(), "image/jpeg", cache="no-store")
        elif path == "/pictures.json":
            lib, src = self.app.get_library()
            self._json(picture_list(lib, src, self.app.get_current()))
        elif path.startswith(("/picture/", "/thumb/")):
            self._send_picture(path)
        elif path == "/status.json":
            self._json(self.app.get_status())
        elif path == "/update.json":
            self._json(dict(update.last_status(), installed=update.version()))
        elif path == "/config.json":
            self._json(self.app.current(), indent=2)
        else:
            self._not_found()

    do_HEAD = do_GET

    # --- POST ----------------------------------------------------------------
    def do_POST(self):
        i18n.set_language(self.app.current().get("language"))
        path = urlsplit(self.path).path
        if path not in POST_PATHS:
            return self._not_found()
        # Refuse posts made by other web sites in the visitor's browser.
        origin = self.headers.get("Origin")
        if origin and origin != "null" and urlsplit(origin).netloc != self.headers.get("Host", ""):
            return self._send(403, "Forbidden", "text/plain")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            return self._send(413, "Too large", "text/plain")
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"), keep_blank_values=True)
        {"/": self._post_settings,
         "/action": self._post_action,
         "/wifi": self._post_wifi,
         "/wifi/setup": self._post_wifi_setup,
         "/update/check": self._post_update_check,
         "/update/install": self._post_update_install}[path](form)

    def _post_settings(self, form):
        app = self.app
        cfg, errors, raw = forms.form_to_config(form, app.current())
        if errors:
            return self._settings_page(400, errors=errors, raw=raw)
        try:
            app.save(cfg)
        except OSError as e:
            log.error("Cannot save settings: %s", e)
            errors = {"save": t("err_cannot_write", path=app.config_path, error=e)}
            return self._settings_page(500, errors=errors, raw=raw, failed=True)
        self._redirect(303, "/?saved=1")

    def _post_action(self, form):
        what = forms.first(form, "do")
        if what not in ACTIONS:
            return self._send(400, "Unknown action", "text/plain")
        value = forms.first(form, "v")
        if what == "show":
            lib, _src = self.app.get_library()
            if not PICTURE_NAME.match(value) or not lib.has(value):
                return self._send(400, "Unknown picture", "text/plain")
            self.app.request(("show", os.path.join(lib.folder, value)))
        elif what == "source":
            if value not in ("earth", "sun"):
                return self._send(400, "Unknown source", "text/plain")
            cfg = self.app.current()
            if cfg["source"] != value:
                cfg["source"] = value
                try:
                    self.app.save(cfg)
                except OSError as e:
                    return self._json({"message": t("err_cannot_write", path=self.app.config_path, error=e)})
        else:
            self.app.request(what)
        self._json({"message": t("act_" + what)})

    def _post_update_check(self, form):
        self._json(update.check(forms.update_channel(form)))

    def _post_update_install(self, form):
        channel = forms.update_channel(form)
        cfg = self.app.current()
        if channel and cfg.get("update_channel") != channel:
            cfg["update_channel"] = channel   # the updater service reads it from the config file
            try:
                self.app.save(cfg)
            except OSError as e:
                return self._json({"error": t("err_save_channel", error=e)})
        err = update.start_install()
        self._json({"error": err} if err else {"started": True})

    def _post_wifi_setup(self, form):
        if self.app.wifi is None:
            return self._not_found()
        self.app.wifi.start_setup()
        self._send(200, render_wifi(None, (None, None), done=t("wifi_starting", ssid=wifi_mod.AP_SSID)))

    def _post_wifi(self, form):
        wifi = self.app.wifi
        if not self._setup_mode():
            return self._send(409, render_wifi(wifi, self._current_wifi()))
        ssid, password, hidden, errors = forms.wifi_form(form)
        if errors:
            return self._send(400, render_wifi(wifi, (None, None), errors))
        wifi.join(ssid, password, hidden=hidden)
        self._send(200, render_wifi(wifi, (None, None), done=t("wifi_joining", ssid=ssid, ap=wifi_mod.AP_SSID)))


class WebServer:
    """Runs in a daemon thread. get_status() -> dict for the page, get_current()
    -> path of the picture on screen. The main loop calls take_pending() and
    take_requests() to receive saved settings and button presses."""

    def __init__(self, port, bind, config_path, cfg, get_status, get_current):
        self.port = port
        self.bind = bind
        self.config_path = config_path
        self.cfg = dict(cfg)
        self.get_status = get_status
        self.get_current = get_current
        self.wifi = None           # WifiManager on the Pi
        self.get_library = None    # () -> (Library, Source) of the pictures on screen
        self._lock = threading.Lock()
        self._pending = None
        self._requests = []
        self.httpd = None

    def start(self):
        handler = type("EpicHandler", (Handler,), {"app": self})
        self.httpd = ThreadingHTTPServer((self.bind, self.port), handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="web").start()
        host = "localhost" if self.bind.startswith("127.") else (local_ip() or "this device")
        port = "" if self.port == 80 else f":{self.port}"
        log.info("Settings page: http://%s%s/", host, port)

    def current(self):
        with self._lock:
            return dict(self.cfg)

    def save(self, cfg):
        save_config(self.config_path, cfg)
        with self._lock:
            self.cfg = dict(cfg)
            self._pending = dict(cfg)
        log.info("Settings saved to %s", self.config_path)

    def sync(self, cfg):
        """Settings changed on the touchscreen: show them here, no re-apply."""
        with self._lock:
            self.cfg = dict(cfg)

    def take_pending(self):
        with self._lock:
            cfg, self._pending = self._pending, None
            return cfg

    def request(self, what):
        with self._lock:
            self._requests.append(what)

    def take_requests(self):
        with self._lock:
            out, self._requests = self._requests, []
            return out

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
