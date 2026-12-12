"""EPIC viewer main loop.

On the Pi (run by epic.service):   python3 -m epic
On a PC, in a 480x480 window:      py -m epic
Without downloading:               py -m epic --offline
Self-test (used by epic-update):   python3 -m epic --headless --offline --benchmark 3
"""
import argparse
import datetime
import logging
import os
import signal
import sys
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402,F401  (import early so the env vars above apply)

from . import i18n, update  # noqa: E402
from .config import State, default_config_path, load_config, save_config, state_dir, writable_config_path  # noqa: E402
from .display import Rotator  # noqa: E402
from .mdns import Alias  # noqa: E402
from .i18n import t  # noqa: E402
from .render import Menu, Screen, Text, load_picture, status_picture  # noqa: E402
from .sources import Fetcher, Library, make_source  # noqa: E402
from .web import local_ip  # noqa: E402

log = logging.getLogger("epic")
STATS_EVERY_S = 300.0
SPLASH_S = 2.0              # the start-up picture shows at least this long
NIGHT_WAKE_S = 60.0         # a tap at night lights the screen this long
BRIGHTNESS_LEVELS = (25, 50, 75, 100)   # the menu's brightness hexagon steps through these


def parse_args(argv):
    p = argparse.ArgumentParser(prog="epic", description="DSCOVR EPIC (earth) and SDO (sun) picture frame.")
    p.add_argument("--config", help="config JSON (default: /etc/epic/config.json or ./config.json)")
    p.add_argument("--state-dir", help="where pictures and state are kept (default /var/lib/epic or ~/.epic)")
    out = p.add_mutually_exclusive_group()
    out.add_argument("--desktop", action="store_true", help="show in a window (default on Windows and macOS)")
    out.add_argument("--headless", action="store_true", help="draw without showing anything (tests)")
    p.add_argument("--fb", default="/dev/fb0", help="framebuffer device (default /dev/fb0)")
    p.add_argument("--source", choices=("earth", "sun"), help="override the configured source")
    p.add_argument("--offline", action="store_true", help="show the kept pictures, download nothing")
    p.add_argument("--web-port", type=int, metavar="PORT",
                   help="settings page port (default: config web_port, 8080 in a desktop window; 0 = off)")
    p.add_argument("--benchmark", type=float, metavar="SECONDS",
                   help="fade between two pictures as fast as possible for SECONDS, print frame times, exit")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def windowed(args):
    return args.desktop or (sys.platform in ("win32", "darwin") and not args.headless)


def make_display(args, cfg):
    if args.headless:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        from .display import HeadlessDisplay
        return HeadlessDisplay()
    if windowed(args):
        from .display import WindowDisplay
        return WindowDisplay()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from .display import FramebufferDisplay
    from .touch import Touch
    touch = Touch(swap_xy=cfg["touch_swap_xy"], invert_x=cfg["touch_invert_x"], invert_y=cfg["touch_invert_y"])
    return FramebufferDisplay(args.fb, touch=touch)


def fmt_duration(s):
    s = int(max(0, s))
    if s < 120:
        return f"{s} s"
    if s < 7200:
        return f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60} min" if s < 172800 else t("days", n=s // 86400)


def in_night(cfg, now=None):
    """True between night_from and night_to (local time; the window may span midnight)."""
    if not cfg["night_off"]:
        return False
    now = now or datetime.datetime.now()
    m = now.hour * 60 + now.minute
    a = int(cfg["night_from"][:2]) * 60 + int(cfg["night_from"][3:])
    b = int(cfg["night_to"][:2]) * 60 + int(cfg["night_to"][3:])
    if a == b:
        return False
    return a <= m < b if a < b else (m >= a or m < b)


def picture_label(source, path, with_date=True):
    """Local date and time of a picture, for the bottom edge and the settings page."""
    when = source.picture_time(os.path.basename(path)) if path else None
    if when is None:
        return ""
    return when.astimezone().strftime("%Y-%m-%d %H:%M")


def picture_clock(source, path):
    """("13:12", "8 DEC 2026"): the picture's local time, for the middle of the menu."""
    when = source.picture_time(os.path.basename(path)) if path else None
    if when is None:
        now = datetime.datetime.now()
        return now.strftime("%H:%M"), t("mn_now")
    when = when.astimezone()
    return when.strftime("%H:%M"), f"{when.day} {t('months').split()[when.month - 1]} {when.year}"


def status_screen(text, source, st, kept):
    """(key, picture) for the start-up / no-connection screen."""
    if source.kind == "sun":
        ch = source.channel
        sub = f"SDO · AIA {ch.lstrip('0')}" if ch[0].isdigit() else "SDO · HMI"
    else:
        sub = "DSCOVR · EPIC"
    title = t("mn_" + source.kind)
    tone, progress = "normal", None
    if kept:
        line = t("ld_kept").format(n=kept)
    elif st["state"] == "error":
        line, tone = t("ld_offline"), "warn"
    elif st["state"] == "downloading" and "/" in st["progress"]:
        done, total = st["progress"].split("/", 1)
        line = t("ld_downloading").format(p=st["progress"])
        try:
            progress = int(done) / max(1, int(total))
        except ValueError:
            pass
    elif st["state"] in ("checking", "downloading"):
        line = t("ld_connecting")
    else:
        line = t("ld_waiting")
    key = (source.folder_name, line, tone, progress)
    return key, status_picture(text, source.kind, title, sub, line, tone, progress)


class Player:
    """Which picture shows when: a slideshow through the kept pictures (oldest
    to newest, then again), or "play": all of them quickly, once, ending on
    the newest. The next picture is loaded ahead, while nothing moves."""

    def __init__(self, screen):
        self.screen = screen
        self.files = []
        self.version = -1
        self.path = None           # the picture on screen
        self.next_at = 0.0
        self.playing = None        # paths still to play
        self.picked = None         # chosen on the settings page, shown next
        self.ahead = (None, None)  # (path, surface) loaded for the next step

    def reset(self, now):
        self.files, self.version, self.path, self.playing = [], -1, None, None
        self.picked = None
        self.ahead = (None, None)
        self.next_at = now + SPLASH_S

    def update_files(self, version, files):
        if version == self.version:
            return
        self.version, self.files = version, files
        if self.playing is not None:
            self.playing = [p for p in self.playing if p in files]

    def _load(self, path):
        if self.ahead[0] == path:
            pic = self.ahead[1]
        else:
            pic = load_picture(path)
        self.ahead = (None, None)
        return pic

    def _following(self):
        if self.picked:
            return self.picked
        if self.playing:
            return self.playing[0]
        if not self.files:
            return None
        if self.path in self.files:
            return self.files[(self.files.index(self.path) + 1) % len(self.files)]
        return self.files[0]

    def step(self, now, source, cfg):
        """Advance when it is time. Returns True when a picture changed."""
        if now < self.next_at:
            return False
        if not self.files:
            self.next_at = now + 1.0
            return False
        path = self._following()
        self.picked = None
        if self.playing:
            self.playing.pop(0)
            fade, wait = 0.0, cfg["play_frame_seconds"]
            if not self.playing:
                self.playing = None
                wait = source.slide_s
        else:
            fade, wait = source.fade_s, source.slide_s
        try:
            pic = self._load(path)
        except (pygame.error, OSError) as e:
            log.warning("Cannot show %s: %s", path, e)
            self.next_at = now + 1.0
            return False
        self.path = path
        self.screen.show(pic, now, fade)
        self.next_at = now + wait
        return True

    def preload(self):
        """Load the next picture now, while nothing moves on screen."""
        path = self._following()
        if path and self.ahead[0] != path:
            try:
                self.ahead = (path, load_picture(path))
            except (pygame.error, OSError):
                self.ahead = (None, None)

    def show_path(self, path, now):
        """The settings page asked for this picture: show it next, then go on from there."""
        if path in self.files:
            self.playing = None
            self.picked = path        # shown with the normal fade, unlike play
            self.next_at = now

    def next(self, now):
        self.playing = None
        self.next_at = now

    def play(self, now):
        if self.files:
            self.playing = list(self.files)
            self.next_at = now


def start_web(args, cfg, config_path, get_status, get_current, force_port=None):
    port = args.web_port if args.web_port is not None else (8080 if windowed(args) or args.headless else cfg["web_port"])
    port = force_port or port
    if not port or args.benchmark:
        return None
    from .web import WebServer
    # On a PC only this computer can reach the page; on the Pi the whole home network.
    bind = "127.0.0.1" if windowed(args) or args.headless else "0.0.0.0"
    web = WebServer(port, bind, writable_config_path(config_path), cfg, get_status, get_current)
    try:
        web.start()
    except OSError as e:
        log.warning("Settings page not started on port %d: %s", port, e)
        return None
    return web


def benchmark(args, display, screen, rotator):
    """Fade between two pictures as fast as possible; also draws the menu and a
    text page once, so the self-test touches every drawing path."""
    a = status_picture(screen.text, "earth", "EARTH", "DSCOVR · EPIC", "CONNECTING", progress=0.5)
    b = status_picture(screen.text, "sun", "SUN", "SDO", "NO CONNECTION", "warn")
    screen.set_page([(t("ws_title"), 22, "title"), (("SSID", "x"), 17, "pair"), ([[1, 0], [0, 1]], 6, "qr")])
    screen.draw(0.0)
    screen.set_page(None)
    screen.set_menu(Menu(screen.text, {"source": "earth", "brightness": 50, "wifi": True,
                                       "clock": ("13:12", "8 DEC 2026")}, 0.0))
    screen.draw(0.0)
    screen.set_menu(None)
    t0 = time.monotonic()
    frames = 0
    pics = (a, b)
    while time.monotonic() - t0 < args.benchmark:
        now = time.monotonic()
        if not screen.fading():
            screen.show(pics[frames % 2], now, 0.5)
        dirty = screen.draw(now)
        surface, dirty = rotator.frame(screen.frame, dirty)
        display.present(surface, dirty)
        frames += 1
    el = time.monotonic() - t0
    print(f"Benchmark: {frames} frames in {el:.1f} s, {1000 * el / max(frames, 1):.1f} ms/frame")
    return 0


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    log.info("EPIC viewer %s", update.version())
    config_path = args.config or default_config_path()
    cfg = load_config(config_path)
    if args.source:
        cfg["source"] = args.source
    i18n.set_language(cfg["language"])
    sdir = args.state_dir or state_dir()
    os.makedirs(sdir, exist_ok=True)
    state = State(os.path.join(sdir, "state.json"))

    display = make_display(args, cfg)
    screen = Screen(Text())
    rotator = Rotator(cfg["rotation"])
    if args.benchmark:
        try:
            return benchmark(args, display, screen, rotator)
        finally:
            display.close()

    on_pi = not (args.headless or windowed(args))
    backlight = None
    if on_pi:
        from .backlight import Backlight
        backlight = Backlight(cfg["dimming"])

    def start_source(cfg):
        src = make_source(cfg)
        lib = Library(os.path.join(sdir, "pictures", src.folder_name))
        f = Fetcher(src, lib, state, offline=args.offline)
        f.start()
        log.info("Source %s: %d pictures kept in %s", src.folder_name, len(lib.names()), lib.folder)
        return src, lib, f

    source, library, fetcher = start_source(cfg)
    player = Player(screen)
    t0 = time.monotonic()
    shown_status = [None]

    def show_status(now, force=False):
        """While there are no pictures (or right after start): the start-up
        screen, with what the downloads are doing."""
        key, pic = status_screen(screen.text, source, fetcher.status(), len(library.names()))
        if force or key != shown_status[0]:
            shown_status[0] = key
            screen.show(pic, now, 0.3 if force else 0.0)

    player.reset(t0)
    show_status(t0, force=True)

    started = t0
    status = {}   # for the settings page; replaced (not mutated) once a second

    def get_status():
        return status

    def get_current():
        return player.path

    web = start_web(args, cfg, config_path, get_status, get_current)

    wifi = None
    if on_pi and cfg["wifi_setup"]:
        from . import wifi as wifi_mod
        if wifi_mod.available():
            wifi = wifi_mod.WifiManager()
            wifi.start()
        else:
            log.info("nmcli not found: Wi-Fi setup is off")
    if web:
        web.wifi = wifi
        web.get_library = lambda: (library, source)
    auto_update = update.AutoUpdate() if on_pi else None
    alias = Alias()

    def mdns_name():
        return alias.name()

    running = [True]

    def stop(*_):
        running[0] = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def persist():
        try:
            save_config(writable_config_path(config_path), cfg)
        except OSError as e:
            log.warning("Cannot save settings: %s", e)
        if web:
            web.sync(cfg)

    def menu_state():
        ip = local_ip()
        return {"source": cfg["source"], "brightness": cfg["brightness"], "wifi": wifi is not None,
                "clock": picture_clock(source, player.path), "ip": ip,
                "url": f"http://{mdns_name()}{'' if cfg['web_port'] in (80, 0) else ':%d' % cfg['web_port']}/"}

    def change_source(new_cfg, now):
        nonlocal source, library, fetcher
        fetcher.stop()
        source, library, fetcher = start_source(new_cfg)
        player.reset(now)
        show_status(now, force=True)

    night_wake_until = 0.0
    screen_on = True
    next_status = 0.0
    next_slow = 0.0
    next_stats = started + STATS_EVERY_S
    frames = 0
    work = 0.0
    try:
        while running[0]:
            now = time.monotonic()

            # Settings saved on the web page: apply without a restart.
            new = web.take_pending() if web else None
            if new:
                old, cfg = cfg, new
                i18n.set_language(cfg["language"])
                if not source.same_as(cfg):
                    change_source(cfg, now)
                else:
                    source.cfg = cfg
                    fetcher.reschedule()
                    if old[f"{source.kind}_keep"] != cfg[f"{source.kind}_keep"]:
                        library.prune(source.keep)
                touch = getattr(display, "touch", None)
                if touch:
                    touch.swap_xy, touch.invert_x, touch.invert_y = (
                        cfg["touch_swap_xy"], cfg["touch_invert_x"], cfg["touch_invert_y"])
                rotator = Rotator(cfg["rotation"])
                if screen.menu is not None:
                    screen.menu.update(menu_state())
                screen.changed = True
                next_slow = 0.0
                log.info("New settings: source %s, %s", cfg["source"], source.folder_name)

            for what in (web.take_requests() if web else []):
                if isinstance(what, tuple) and what[0] == "show":
                    player.show_path(what[1], now)
                elif what == "next":
                    player.next(now)
                elif what == "play":
                    player.play(now)
                elif what == "check":
                    fetcher.check_now()

            # Wi-Fi setup takes over the screen until it is done.
            lines = wifi.screen() if wifi else None
            if lines:
                if web is None:
                    web = start_web(args, cfg, config_path, get_status, get_current, force_port=80)
                    if web:
                        web.wifi = wifi
                        web.get_library = lambda: (library, source)
                if backlight:
                    backlight.set(cfg["brightness"])
                for ev in display.poll():
                    if ev[0] == "tap":
                        wifi.cancel()
                    elif ev[0] == "quit":
                        running[0] = False
                screen.set_page(lines)
                dirty = screen.draw(now)
                surface, dirty = rotator.frame(screen.frame, dirty)
                display.present(surface, dirty)
                time.sleep(0.1)
                continue
            screen.set_page(None)

            # Touch.
            for ev in display.poll():
                if ev[0] == "quit":
                    running[0] = False
                    continue
                if not screen_on:          # first tap at night only lights the screen
                    if ev[0] in ("tap", "longpress"):
                        night_wake_until = now + NIGHT_WAKE_S
                        next_slow = 0.0
                    continue
                if ev[0] == "longpress":
                    screen.set_menu(Menu(screen.text, menu_state(), now))
                elif ev[0] == "key":
                    (player.next if ev[1] == "next" else player.play)(now)
                elif ev[0] == "tap":
                    x, y = rotator.tap(ev[1], ev[2])
                    menu = screen.menu
                    if menu is None:
                        # Earth: next picture; sun: play the kept pictures as a film.
                        (player.play if source.kind == "sun" else player.next)(now)
                        continue
                    action = menu.hit(x, y)
                    menu.touch(now)
                    if action == "close":
                        screen.set_menu(None)
                    elif action == "wifi-menu":
                        menu.open_wifi()
                        screen.changed = True
                        continue
                    elif action == "wifi-reset" and wifi:
                        screen.set_menu(None)
                        wifi.start_setup()
                    elif action in ("next", "play"):
                        screen.set_menu(None)
                        (player.next if action == "next" else player.play)(now)
                    elif action == "toggle-source":
                        screen.set_menu(None)
                        cfg = dict(cfg, source="sun" if cfg["source"] == "earth" else "earth")
                        persist()
                        change_source(cfg, now)
                    elif action == "bright":     # 25, 50, 75, 100, then 25 again
                        level = next((v for v in BRIGHTNESS_LEVELS if v > cfg["brightness"]), BRIGHTNESS_LEVELS[0])
                        cfg = dict(cfg, brightness=level)
                        persist()
                        next_slow = 0.0
                    if screen.menu is not None:
                        screen.menu.update(menu_state())
                        screen.changed = True
            if screen.menu is not None and now > screen.menu.until:
                screen.set_menu(None)

            # Once a second: backlight, bottom-edge text, status for the settings page.
            if now >= next_slow:
                next_slow = now + 1.0
                if int(now) % 30 == 0 or alias.proc is None:
                    alias.tick(local_ip())
                screen_on = not in_night(cfg) or now < night_wake_until
                if backlight:
                    backlight.set(cfg["brightness"] if screen_on else 0)
                if screen.menu is not None or player.path is None:
                    # Menu open, or the start-up screen: how to reach the settings page.
                    ver = update.version()
                    ip = local_ip()
                    where = f"{ip}  ·  {mdns_name()}" if ip else t("scr_no_network")
                    screen.set_edge(f"{'v' if ver[:1].isdigit() else ''}{ver}  ·  {where}")
                elif cfg["show_date"]:
                    screen.set_edge(picture_label(source, player.path))
                else:
                    screen.set_edge("")
            if web and now >= next_status:
                next_status = now + 1.0
                status = make_status(cfg, source, library, fetcher, player, screen_on, now - started)
                status["address"] = "http://" + mdns_name() + "/"

            if not screen_on:
                time.sleep(0.2)            # dark: no drawing, only touch
                continue

            player.update_files(*library.snapshot())
            if player.path is None and not screen.fading():
                show_status(now)
            changed = player.step(now, source, cfg)
            if changed and cfg["show_date"] and screen.menu is None:
                screen.set_edge(picture_label(source, player.path))
            dirty = screen.draw(now)
            if dirty:
                surface, dirty = rotator.frame(screen.frame, dirty)
                display.present(surface, dirty)
                frames += 1
                work += time.monotonic() - now

            if now >= next_stats:
                el = now - next_stats + STATS_EVERY_S
                log.info("%d frames drawn in %.0f s (%.1f ms each), %d pictures", frames, el,
                         1000 * work / max(frames, 1), len(player.files))
                frames, work = 0, 0.0
                next_stats = now + STATS_EVERY_S
                if auto_update:
                    auto_update.tick(cfg)

            # Pace: frame rate while something moves; otherwise sleep until the next picture.
            if screen.fading() or player.playing:
                delay = 1.0 / cfg["fps"] - (time.monotonic() - now)
            else:
                player.preload()
                delay = min(0.05, player.next_at - time.monotonic())
            if delay > 0:
                time.sleep(delay)
    finally:
        fetcher.stop()
        alias.stop()
        if web:
            web.stop()
        if backlight:
            backlight.close()
        display.close()
    return 0


def make_status(cfg, source, library, fetcher, player, screen_on, uptime_s):
    st = fetcher.status()
    names = library.names()
    now = time.time()
    if st["state"] == "error":
        downloads = t("dl_failed", error=st["error"][:80])
    elif st["state"] == "downloading":
        downloads = t("dl_downloading", n=st["progress"])
    elif st["state"] == "checking":
        downloads = t("dl_checking")
    else:
        downloads = t("dl_ok")
    if not names:
        health = (t("health_no_pictures"), "fail") if st["state"] == "error" else (t("health_waiting"), "caution")
    elif st["state"] == "error":
        health = (t("health_kept"), "caution")
    else:
        health = (t("health_ok"), "ok")
    if source.kind == "earth":
        what = f"{t('src_earth')} · {t('col_' + cfg['earth_collection'])}"
    else:
        what = f"{t('src_sun')} · {t('ch_' + cfg['sun_channel'])}"
    shown = picture_label(source, player.path)
    newest = picture_label(source, names[-1]) if names else ""
    last = st["last_check"]
    nxt = st["next"]
    return {
        "health": health[0],
        "health_level": health[1],
        "showing": what + (f" · {shown}" if shown else ""),
        "pictures": t("st_pictures_n", n=len(names), newest=newest) if names else t("none"),
        "downloads": downloads,
        "last_check": t("ago", time=fmt_duration(now - last)) if last else t("never"),
        "next_check": (t("in_time", time=fmt_duration(nxt - now)) if nxt > now else t("now"))
        if nxt else t("off"),
        "screen": (t("screen_on", pct=cfg["brightness"]) if screen_on else t("screen_night")),
        "uptime": fmt_duration(uptime_s),
        "current": os.path.basename(player.path or ""),
    }


if __name__ == "__main__":
    sys.exit(main())
