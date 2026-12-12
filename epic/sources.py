"""Where the pictures come from, and the folder of pictures kept on the SD card.

earth: NASA's DSCOVR EPIC camera, https://epic.gsfc.nasa.gov/about/api
       A dozen or so images a day, published about once a day.
sun:   NASA's Solar Dynamics Observatory, https://sdo.gsfc.nasa.gov/data/
       A new image every 10 to 15 minutes per channel.

Every picture is cropped and scaled to 480x480 once, when it is downloaded, and
kept as a JPEG; the slideshow only loads ready-made pictures. The Fetcher runs
in its own thread at low priority, so a slow or stalled connection never
holds up the screen.
"""
import datetime
import http.client
import io
import json
import logging
import math
import os
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request

import pygame

log = logging.getLogger(__name__)

SIZE = 480
USER_AGENT = "epic-viewer/3 (Raspberry Pi photo frame; github.com/Jeroen6/epic)"
TIMEOUT_S = 30
MAX_DOWNLOAD = 16 * 1024 * 1024
RETRY_S = 300            # after a failed check, or while there are no pictures yet

EPIC_URL = "https://epic.gsfc.nasa.gov"
SDO_URL = "https://sdo.gsfc.nasa.gov"

# Earth crop: the earth's size in the picture follows from DSCOVR's distance
# (it moves in a Lissajous orbit around L1) and the camera's field of view.
EARTH_DIAMETER_KM = 12742
EPIC_FOV_DEG = 0.62
CROP_MARGIN_PX = 3       # in the 1080 px original

# SDO channels: AIA wavelengths in angstrom, and HMI products.
SUN_CHANNELS = ("0193", "0171", "0211", "0304", "0131", "0094", "0335", "1600", "1700",
                "HMIIC", "HMII", "HMIIF", "HMIB", "HMIBC", "HMID")
SUN_CAPTION_ROWS = 24    # of 512: the caption at the bottom left of every SDO picture


class FetchError(Exception):
    pass


CONNECT_S = 6           # per address; then the next one


def _connect(host, port, timeout):
    """IPv4 first, a short connect timeout per address. sdo.gsfc.nasa.gov
    publishes an IPv6 address that does not answer: a plain connect waits
    21 s or more on it for every request before trying IPv4."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    infos.sort(key=lambda i: i[0] != socket.AF_INET)
    err = OSError(f"cannot connect to {host}")
    for family, kind, proto, _, addr in infos:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(min(CONNECT_S, timeout))
            sock.connect(addr)
            sock.settimeout(timeout)
            return sock
        except OSError as e:
            err = e
            sock.close()
    raise err


class _HTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        sock = _connect(self.host, self.port, self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=ssl.create_default_context())


_opener = urllib.request.build_opener(_HTTPSHandler)


def http_get(url, timeout=TIMEOUT_S):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with _opener.open(req, timeout=timeout) as r:
            data = r.read(MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as e:
        raise FetchError(f"HTTP {e.code} from {urllib.request.urlparse(url).netloc}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        raise FetchError(f"{urllib.request.urlparse(url).netloc}: {reason}") from None
    if len(data) > MAX_DOWNLOAD:
        raise FetchError(f"{url}: too large")
    return data


THUMB = 160               # px, for the gallery on the settings page
THUMBS = "thumbs"         # subfolder of a source's folder


def save_jpeg(surface, folder, name):
    """Write atomically: a half-written file is never picked up by the slideshow."""
    tmp = os.path.join(folder, "." + name)
    pygame.image.save(surface, tmp)
    os.replace(tmp, os.path.join(folder, name))


def save_picture(surface, folder, name, details):
    """The 480 px picture, its thumbnail and its details (name.json next to it).
    The picture is written last: once it is there, so are the others."""
    thumbs = os.path.join(folder, THUMBS)
    os.makedirs(thumbs, exist_ok=True)
    save_jpeg(pygame.transform.smoothscale(surface, (THUMB, THUMB)), thumbs, name)
    tmp = os.path.join(folder, "." + name[:-4] + ".json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(details, f)
    os.replace(tmp, os.path.join(folder, name[:-4] + ".json"))
    save_jpeg(surface, folder, name)


# --- Earth -------------------------------------------------------------------------
def earth_crop_factor(meta):
    """Earth diameter / picture width, from DSCOVR's position in the metadata."""
    p = meta["dscovr_j2000_position"]
    distance_km = math.sqrt(p["x"] ** 2 + p["y"] ** 2 + p["z"] ** 2)
    field_km = 2 * distance_km * math.tan(math.radians(EPIC_FOV_DEG) / 2)
    return EARTH_DIAMETER_KM / field_km


def earth_picture(data, meta, crop):
    """1080 px EPIC JPEG -> 480x480 surface, cropped to the earth's edge."""
    img = pygame.image.load(io.BytesIO(data), "epic.jpg")
    w, h = img.get_size()
    side = min(w, h)
    if crop:
        try:
            factor = earth_crop_factor(meta)
            side = min(side, round(w * factor + CROP_MARGIN_PX * w / 1080))
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            log.warning("No position in the metadata of %s; not cropped", meta.get("image"))
    img = img.subsurface(((w - side) // 2, (h - side) // 2, side, side))
    return pygame.transform.smoothscale(img, (SIZE, SIZE))


def earth_details(meta, collection):
    """The parts of EPIC's metadata worth showing: time (UTC), the point on the
    earth in the middle of the picture, and DSCOVR's distance."""
    d = {"taken": meta.get("date", ""), "collection": collection}
    c = meta.get("centroid_coordinates") or {}
    if isinstance(c.get("lat"), (int, float)) and isinstance(c.get("lon"), (int, float)):
        d["lat"], d["lon"] = round(c["lat"], 2), round(c["lon"], 2)
    p = meta.get("dscovr_j2000_position") or {}
    try:
        d["distance_km"] = round(math.sqrt(p["x"] ** 2 + p["y"] ** 2 + p["z"] ** 2))
    except (KeyError, TypeError):
        pass
    if isinstance(meta.get("caption"), str):
        d["caption"] = meta["caption"][:300]
    return d


def earth_time(name):
    """epic_1b_20261208003633.jpg -> UTC datetime, or None."""
    m = re.search(r"_(\d{14})\.jpg$", name)
    if not m:
        return None
    return datetime.datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=datetime.timezone.utc)


# --- Sun ---------------------------------------------------------------------------
def sun_picture(data, remove_text):
    """512 or 1024 px SDO JPEG -> 480x480 surface. The caption at the bottom
    left is covered with the mirrored bottom right, where there is no text:
    the corona is about symmetric, so it shows no seam (no OpenCV needed)."""
    img = pygame.image.load(io.BytesIO(data), "sdo.jpg")
    w, h = img.get_size()
    if remove_text:
        rows = max(1, round(h * SUN_CAPTION_ROWS / 512))
        right = img.subsurface((w - w // 2, h - rows, w // 2, rows))
        img.blit(pygame.transform.flip(right, True, False), (0, h - rows))
    side = round(min(w, h) * SIZE / 512)      # same framing at every resolution
    img = img.subsurface(((w - side) // 2, (h - side) // 2, side, side))
    if side != SIZE:
        img = pygame.transform.smoothscale(img, (SIZE, SIZE))
    return img


def sun_time(name):
    """20261210_204717_0193.jpg -> UTC datetime, or None."""
    m = re.match(r"(\d{8}_\d{6})_", name)
    if not m:
        return None
    return datetime.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=datetime.timezone.utc)


# --- Kept pictures -----------------------------------------------------------------
class Library:
    """The pictures of one source in one folder, oldest first (names sort by time)."""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        self.lock = threading.Lock()
        self.files = []
        self.version = 0
        self.refresh()

    def refresh(self):
        try:
            names = sorted(n for n in os.listdir(self.folder) if n.endswith(".jpg") and not n.startswith("."))
        except OSError:
            names = []
        with self.lock:
            if names != self.files:
                self.files = names
                self.version += 1

    def names(self):
        with self.lock:
            return list(self.files)

    def snapshot(self):
        """(version, [full paths]) for the slideshow."""
        with self.lock:
            return self.version, [os.path.join(self.folder, n) for n in self.files]

    def has(self, name):
        with self.lock:
            return name in self.files

    def details(self, name):
        """What is known about a picture (name.json); {} for pictures kept by
        older versions."""
        try:
            with open(os.path.join(self.folder, name[:-4] + ".json"), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def thumb(self, name):
        """Path of the picture's thumbnail, made now if it is missing."""
        path = os.path.join(self.folder, THUMBS, name)
        if not os.path.exists(path) and self.has(name):
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                img = pygame.image.load(os.path.join(self.folder, name))
                save_jpeg(pygame.transform.smoothscale(img, (THUMB, THUMB)), os.path.dirname(path), name)
            except (pygame.error, OSError) as e:
                log.warning("Cannot make a thumbnail of %s: %s", name, e)
                return None
        return path

    def prune(self, keep):
        """Delete the oldest pictures beyond keep (with their details and
        thumbnails), and leftovers of interrupted saves."""
        names = self.names()
        for n in names[:max(0, len(names) - keep)]:
            try:
                os.remove(os.path.join(self.folder, n))
                log.info("Deleted old picture %s", n)
            except OSError as e:
                log.warning("Cannot delete %s: %s", n, e)
        keep_names = set(self.names()) - set(names[:max(0, len(names) - keep)])
        for sub in ("", THUMBS):
            d = os.path.join(self.folder, sub)
            try:
                for n in os.listdir(d):
                    p = os.path.join(d, n)
                    if os.path.isdir(p):
                        continue
                    base = n[:-5] + ".jpg" if n.endswith(".json") else n
                    if n.startswith(".") or (base not in keep_names and (sub or n.endswith(".json"))):
                        os.remove(p)
            except OSError:
                pass
        self.refresh()


# --- Sources -----------------------------------------------------------------------
class Source:
    """What a source needs to tell the rest of the app."""
    kind = ""

    def __init__(self, cfg):
        self.cfg = cfg

    @property
    def folder_name(self):
        raise NotImplementedError

    @property
    def keep(self):
        return self.cfg[f"{self.kind}_keep"]

    @property
    def interval_s(self):
        return 60 * self.cfg[f"{self.kind}_check_minutes"]

    @property
    def slide_s(self):
        return self.cfg[f"{self.kind}_slide_seconds"]

    @property
    def fade_s(self):
        return min(self.cfg[f"{self.kind}_fade_seconds"], 0.9 * self.slide_s)

    def same_as(self, cfg):
        """True when cfg asks for the same downloads (no new Fetcher needed)."""
        return all(cfg[k] == self.cfg[k] for k in self.download_keys)

    def check(self, library, progress):
        """Download what is new into library. progress(text) reports steps.
        Returns the number of new pictures; raises FetchError."""
        raise NotImplementedError


class EarthSource(Source):
    kind = "earth"
    MAX_EXTRA_DAYS = 10
    download_keys = ("source", "earth_collection", "earth_crop")

    @property
    def folder_name(self):
        return f"earth-{self.cfg['earth_collection']}" + ("" if self.cfg["earth_crop"] else "-full")

    @staticmethod
    def picture_time(name):
        return earth_time(name)

    def _earlier_days(self, collection, items, library):
        """The API's default answer is only the latest day (about 10 to 20
        pictures). When that and what is kept are fewer than keep (a cold
        start, or after a long time off), add earlier days until there are
        enough, at most MAX_EXTRA_DAYS of them."""
        have = {m["image"] for m in items} | {n[:-4] for n in library.names()}
        if len(have) >= self.keep:
            return []
        try:
            dates = json.loads(http_get(f"{EPIC_URL}/api/{collection}/all"))
            dates = sorted({d["date"] for d in dates if isinstance(d, dict) and d.get("date")}, reverse=True)
        except (ValueError, TypeError, KeyError):
            return []
        latest = {m.get("date", "")[:10] for m in items}
        extra = []
        for day in [d for d in dates if d not in latest][:self.MAX_EXTRA_DAYS]:
            try:
                more = json.loads(http_get(f"{EPIC_URL}/api/{collection}/date/{day}"))
            except ValueError:
                continue
            more = [m for m in more if isinstance(m, dict) and m.get("image") and m["image"] not in have]
            extra += more
            have |= {m["image"] for m in more}
            if len(have) >= self.keep:
                break
        return extra

    def check(self, library, progress):
        collection = self.cfg["earth_collection"]
        try:
            items = json.loads(http_get(f"{EPIC_URL}/api/{collection}"))
        except ValueError:
            raise FetchError("EPIC API: not JSON") from None
        if not isinstance(items, list):
            raise FetchError("EPIC API: unexpected answer")
        items = [m for m in items if isinstance(m, dict) and m.get("image")]
        items += self._earlier_days(collection, items, library)
        new = [m for m in items if not library.has(m["image"] + ".jpg")]
        # Newest first, and never more than will be kept.
        new.sort(key=lambda m: m["image"], reverse=True)
        new = new[:self.keep]
        done = 0
        for i, meta in enumerate(new):
            progress(f"{i + 1}/{len(new)}")
            try:
                day = datetime.datetime.strptime(meta["date"], "%Y-%m-%d %H:%M:%S")
            except (KeyError, ValueError):
                log.warning("No date for %s; skipped", meta.get("image"))
                continue
            url = f"{EPIC_URL}/archive/{collection}/{day:%Y/%m/%d}/jpg/{meta['image']}.jpg"
            data = http_get(url, timeout=60)
            pic = earth_picture(data, meta, self.cfg["earth_crop"])
            save_picture(pic, library.folder, meta["image"] + ".jpg", earth_details(meta, collection))
            log.info("Downloaded %s", url)
            done += 1
        return done


class SunSource(Source):
    kind = "sun"
    download_keys = ("source", "sun_channel", "sun_resolution", "sun_remove_text")

    @property
    def channel(self):
        return self.cfg["sun_channel"]

    @property
    def folder_name(self):
        return f"sun-{self.channel}" + ("" if self.cfg["sun_remove_text"] else "-caption")

    @staticmethod
    def picture_time(name):
        return sun_time(name)

    def _save(self, library, stamp, url):
        name = f"{stamp}_{self.channel}.jpg"
        if library.has(name):
            return False
        data = http_get(url)
        save_picture(sun_picture(data, self.cfg["sun_remove_text"]), library.folder, name,
                     {"taken": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}",
                      "channel": self.channel, "resolution": self.cfg["sun_resolution"]})
        log.info("Downloaded %s", url)
        return True

    def _browse_url(self, stamp):
        return (f"{SDO_URL}/assets/img/browse/{stamp[:4]}/{stamp[4:6]}/{stamp[6:8]}/"
                f"{stamp}_{self.cfg['sun_resolution']}_{self.channel}.jpg")

    def _listed(self, since):
        """Picture times on SDO's browse pages from since (UTC) until now, oldest first."""
        res, ch = self.cfg["sun_resolution"], self.channel
        pattern = re.compile(rf'href="(\d{{8}}_\d{{6}})_{res}_{re.escape(ch)}\.jpg"')
        day = since.date()
        today = datetime.datetime.now(datetime.timezone.utc).date()
        stamps = set()
        while day <= today:
            page = http_get(f"{SDO_URL}/assets/img/browse/{day:%Y/%m/%d}/", timeout=90).decode("utf-8", "replace")
            stamps.update(pattern.findall(page))
            day += datetime.timedelta(days=1)
        return sorted(s for s in stamps if s > f"{since:%Y%m%d_%H%M%S}")

    def _backfill(self, library, progress):
        """After a gap (first start, power off, no network): fill it from the
        browse pages, one picture per check interval, at most keep."""
        names = library.names()
        now = datetime.datetime.now(datetime.timezone.utc)
        newest = sun_time(names[-1]) if names else None
        earliest = now - datetime.timedelta(seconds=self.keep * self.interval_s)
        if newest is not None and now - newest < datetime.timedelta(seconds=2 * self.interval_s):
            return 0
        since = max(newest, earliest) if newest else earliest
        stamps = self._listed(since)
        picked, last = [], None
        for s in reversed(stamps):          # newest first, spaced one interval apart
            t = datetime.datetime.strptime(s, "%Y%m%d_%H%M%S")
            if last is None or (last - t).total_seconds() >= self.interval_s * 0.9:
                picked.append(s)
                last = t
            if len(picked) >= self.keep:
                break
        done = 0
        for i, s in enumerate(reversed(picked)):
            progress(f"{i + 1}/{len(picked)}")
            if self._save(library, s, self._browse_url(s)):
                done += 1
                if done % 10 == 0:
                    library.refresh()      # the slideshow can start with what is there
        return done

    def check(self, library, progress):
        done = self._backfill(library, progress)
        library.refresh()
        progress("")
        try:
            text = http_get(f"{SDO_URL}/assets/img/latest/times{self.channel}.txt").decode("ascii", "replace")
            m = re.search(r"(\d{8}_\d{6})", text)
            if not m:
                raise FetchError("SDO: no time in times file")
            stamp = m.group(1)
        except FetchError as e:
            log.info("SDO times file: %s", e)
            return done
        try:
            new = self._save(library, stamp, self._browse_url(stamp))
        except FetchError:
            # Not on the browse pages yet: the "latest" picture is the same one.
            new = self._save(library, stamp, f"{SDO_URL}/assets/img/latest/"
                                             f"latest_{self.cfg['sun_resolution']}_{self.channel}.jpg")
        return done + int(new)


def make_source(cfg):
    return SunSource(cfg) if cfg["source"] == "sun" else EarthSource(cfg)


# --- Background downloads ----------------------------------------------------------
class Fetcher(threading.Thread):
    """Checks the source every interval (sooner while there are no pictures or
    after a failure) and keeps at most keep pictures. status() is for the
    settings page."""

    def __init__(self, source, library, state, offline=False):
        super().__init__(daemon=True, name="fetcher")
        self.source = source
        self.library = library
        self.state = state
        self.offline = offline
        self.wake = threading.Event()
        self.force = False
        self.stopping = False
        self.lock = threading.Lock()
        self._status = {"state": "idle", "error": "", "progress": "", "next": 0.0}
        self.state_key = f"last_check_{source.folder_name}"

    def status(self):
        with self.lock:
            st = dict(self._status)
        st["last_check"] = self.state.get(self.state_key, 0)
        st["last_new"] = self.state.get(f"last_new_{self.source.folder_name}", 0)
        return st

    def _set(self, **kw):
        with self.lock:
            self._status.update(kw)

    def check_now(self):
        self.force = True
        self.wake.set()

    def reschedule(self):
        """The check interval changed: work out the next check again."""
        self.wake.set()

    def stop(self):
        self.stopping = True
        self.wake.set()

    def _due(self):
        """Seconds until the next check."""
        last = self.state.get(self.state_key, 0)
        failed = self.state.get(self.state_key + "_failed", False)
        every = RETRY_S if (failed or not self.library.names()) else self.source.interval_s
        return max(0.0, last + every - time.time())

    def run(self):
        try:   # this thread only: be nice to the screen on the single-core Zero
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
        except (AttributeError, OSError):
            pass
        self.library.prune(self.source.keep)
        while not self.stopping:
            if self.offline:          # self-test and --offline: never download
                self._set(next=0.0)
                self.wake.wait()
                self.wake.clear()
                self.force = False
                continue
            wait = self._due()
            self._set(next=time.time() + wait)
            if wait > 0 and not self.force:
                self.wake.wait(wait)
                self.wake.clear()
                if self.stopping:
                    break
                if not self.force and self._due() > 0:
                    continue
            self.force = False
            self._check()

    def _progress(self, p):
        if self.stopping:      # the source was switched: stop between pictures
            raise FetchError("stopped")
        self._set(state="downloading" if p else "checking", progress=p)

    def _check(self):
        src = self.source
        self._set(state="checking", progress="")
        log.info("Checking %s for new pictures", src.folder_name)
        try:
            n = src.check(self.library, self._progress)
            self.state.set(self.state_key + "_failed", False)
            self._set(state="idle", error="", progress="")
            if n:
                self.state.set(f"last_new_{src.folder_name}", time.time())
            log.info("%d new picture(s) for %s", n, src.folder_name)
        except FetchError as e:
            log.warning("Download failed: %s", e)
            self.state.set(self.state_key + "_failed", True)
            self._set(state="error", error=str(e), progress="")
        except (pygame.error, OSError) as e:
            log.exception("Cannot process or save a picture")
            self.state.set(self.state_key + "_failed", True)
            self._set(state="error", error=str(e), progress="")
        self.state.set(self.state_key, time.time())
        self.library.refresh()
        self.library.prune(src.keep)
