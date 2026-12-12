"""Drawing with pygame: the picture (with a fade to the next one), the date
along the bottom edge, the quick menu and full-screen text pages (Wi-Fi setup).

Nothing is drawn unless something changed: between fades the frame stays as
it is and the display is not touched, so the Pi Zero's CPU is idle.
"""
import math
import os

import pygame

from .i18n import t as tr
from .qr import qr_matrix

W = H = 480
CX = CY = 240
SCREEN = pygame.Rect(0, 0, W, H)
R_FACE = 239      # visible round face
R_EDGE = 226      # text curved along the bottom edge
EDGE_SIZE = 16

# Glass-cockpit colours, the same as the settings page.
K = {
    "bg": (0, 0, 0),
    "line": (58, 63, 69),
    "divider": (43, 48, 54),
    "dim": (154, 163, 173),
    "off": (107, 115, 124),
    "white": (255, 255, 255),
    "cyan": (0, 229, 255),
    "green": (51, 255, 119),
    "amber": (255, 176, 0),
    "red": (255, 59, 48),
    "sun": (255, 184, 28),     # the sun icon is always yellow-orange
}

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fonts")
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
# Inter Tight (SIL OFL), a free Helvetica-style grotesque, the same as the settings page.
FACES = {"sans": "InterTight-Medium.ttf", "bold": "InterTight-Bold.ttf", "mono": "InterTight-SemiBold.ttf",
         "light": "InterTight-Regular.ttf"}


def polar(r, deg):
    a = math.radians(deg)
    return CX + r * math.sin(a), CY - r * math.cos(a)


def load_picture(path):
    """A 480x480 picture from disk, in the fastest format to blit."""
    img = pygame.image.load(path)
    if img.get_size() != (W, H):
        img = pygame.transform.smoothscale(img, (W, H))
    out = pygame.Surface((W, H))        # same format as Screen.frame: the fastest blits
    out.blit(img, (0, 0))
    return out


def data_picture(name):
    return load_picture(os.path.join(DATA_DIR, name))


class Text:
    """Font and rendered-text cache (font.render is the slow part)."""

    def __init__(self):
        pygame.font.init()
        self.fonts = {}
        self.cache = {}

    def font(self, size, face="sans"):
        f = self.fonts.get((size, face))
        if f is None:
            try:
                f = pygame.font.Font(os.path.join(FONT_DIR, FACES[face]), size)
            except (OSError, FileNotFoundError):
                f = pygame.font.Font(None, round(size * 1.3))
            self.fonts[(size, face)] = f
        return f

    def render(self, text, size, color, face="sans"):
        key = (text, size, color, face)
        s = self.cache.get(key)
        if s is None:
            if len(self.cache) > 300:
                self.cache.clear()
            s = self.cache[key] = self.font(size, face).render(text, True, color)
        return s

    def arc(self, text, at=180, color=K["white"], size=EDGE_SIZE, radius=R_EDGE):
        """Text curved along the bottom edge, centred on bearing at, reading left
        to right with the tops towards the centre, with a dark outline so it
        reads over any picture. Returns (surface with alpha, rect) or (None, rect)."""
        glyphs = [(self.render(ch, size, color), self.render(ch, size, K["bg"])) for ch in text]
        total = sum(g.get_width() for g, _ in glyphs)
        deg = at + math.degrees(total / 2 / radius)   # bearing decreases left to right
        parts = []
        for g, shadow in glyphs:
            half = math.degrees(g.get_width() / 2 / radius)
            deg -= half
            if g.get_width() and g.get_bounding_rect().size != (0, 0):
                rg = pygame.transform.rotozoom(g, 180 - deg, 1)
                rs = pygame.transform.rotozoom(shadow, 180 - deg, 1)
                parts.append((rg, rs, rg.get_rect(center=polar(radius, deg))))
            deg -= half
        if not parts:
            return None, pygame.Rect(0, 0, 0, 0)
        rect = parts[0][2].unionall([r for _, _, r in parts[1:]]).inflate(4, 4)
        surf = pygame.Surface(rect.size, pygame.SRCALPHA)
        for rg, rs, r in parts:
            r = r.move(-rect.x, -rect.y)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                surf.blit(rs, r.move(dx, dy))
            surf.blit(rg, r)
        return surf, rect


# --- Hexagons and icons -------------------------------------------------------------
SS = 2                    # shapes are drawn at twice the size and scaled down: smooth edges
HEX_R = 70                # circumradius of a menu hexagon (flat top)
HEX_GAP = 16
HEX_H = math.sqrt(3) * HEX_R
HEX_STEP = HEX_H + HEX_GAP
# Flat-top honeycomb: the middle, then clockwise from the top.
HEX_CENTRES = [(CX, CY)] + [(CX + HEX_STEP * math.cos(math.radians(a)), CY + HEX_STEP * math.sin(math.radians(a)))
                            for a in (-90, -30, 30, 90, 150, 210)]

TONES = {   # line, fill (RGBA), text
    "normal": (K["cyan"], (0, 0, 0, 220), K["cyan"]),
    "on": (K["green"], (0, 36, 14, 230), K["green"]),
    "warn": (K["amber"], (0, 0, 0, 220), K["amber"]),
    "info": (K["line"], (0, 0, 0, 230), K["white"]),
    "quiet": (K["dim"], (0, 0, 0, 220), K["white"]),
    "off": (K["divider"], (0, 0, 0, 200), K["off"]),
    "sun": (K["sun"], (40, 26, 0, 230), K["sun"]),
}


def hex_points(cx, cy, r, scale=1):
    return [((cx + r * math.cos(math.radians(a))) * scale, (cy + r * math.sin(math.radians(a))) * scale)
            for a in range(0, 360, 60)]


def in_hex(x, y, cx, cy, r):
    dx, dy = abs(x - cx), abs(y - cy)
    h = math.sqrt(3) / 2 * r
    return dy <= h and dx <= r - dy / math.sqrt(3)


def draw_hex(big, cx, cy, r, line, fill, width=2):
    """On a surface SS times the screen size: outline line, inside fill."""
    pygame.draw.polygon(big, line, hex_points(cx, cy, r, SS))
    pygame.draw.polygon(big, fill, hex_points(cx, cy, r - width * 1.16, SS))


def draw_icon(big, name, cx, cy, size, color, dim=False):
    """Line icons on a 24-unit grid (the same as the settings page), centred on
    (cx, cy) screen pixels, drawn on the SS-sized surface."""
    k = size / 24 * SS
    ox, oy = cx * SS - 12 * k, cy * SS - 12 * k
    w = max(1, round(1.6 * k))

    def P(x, y):
        return ox + x * k, oy + y * k

    def line(*pts):
        pygame.draw.lines(big, color, False, [P(*q) for q in pts], w)

    def circle(x, y, r, width=None):
        pygame.draw.circle(big, color, P(x, y), r * k, w if width is None else width)

    if name == "sun" and not dim:
        color = K["sun"]
    if name == "earth":
        circle(12, 12, 9)
        line((3, 12), (21, 12))
        pygame.draw.ellipse(big, color, pygame.Rect(P(7.5, 3), (9 * k, 18 * k)), w)
    elif name == "sun":
        circle(12, 12, 4)
        for a in range(0, 360, 45):
            c, s_ = math.cos(math.radians(a)), math.sin(math.radians(a))
            line((12 + 7 * c, 12 + 7 * s_), (12 + 9.5 * c, 12 + 9.5 * s_))
    elif name == "next":
        pygame.draw.polygon(big, color, [P(5, 5), P(14, 12), P(5, 19)], w)
        line((18, 5), (18, 19))
    elif name == "play":
        pygame.draw.polygon(big, color, [P(7, 4), P(20, 12), P(7, 20)], w)
    elif name == "close":
        line((6, 6), (18, 18))
        line((18, 6), (6, 18))
    elif name == "wifi":
        for r in (13, 9, 5):
            rect = pygame.Rect(0, 0, 2 * r * k, 2 * r * k)
            rect.center = P(12, 21)
            pygame.draw.arc(big, color, rect, math.radians(48), math.radians(132), w)
        circle(12, 19, 1.3, 0)
    elif name == "bright":
        circle(12, 12, 9)
        pts = [P(12 + 9 * math.cos(math.radians(a)), 12 + 9 * math.sin(math.radians(a))) for a in range(90, 271, 10)]
        pygame.draw.polygon(big, color, pts)


def shrink(big):
    return pygame.transform.smoothscale(big, (big.get_width() // SS, big.get_height() // SS))


class Menu:
    """Quick menu: a honeycomb of seven hexagons over the darkened picture,
    opened by holding a finger on the screen. The middle shows the picture's
    time; tap outside the hexagons to close. state comes from the main loop:
    {"source", "brightness", "wifi": bool, "clock": (big, small)}."""

    def __init__(self, text, state, now, timeout=15.0):
        self.text = text
        self.state = state
        self.until = now + timeout
        self.timeout = timeout
        self.rect = SCREEN.copy()
        self.cells = []
        self.page = "main"          # or "wifi": QR code of the settings page, reset Wi-Fi
        self.wifi_cells = []
        self.surface = self._build()

    def touch(self, now):
        self.until = now + self.timeout

    def update(self, state):
        self.state = state
        self.surface = self._build()

    def _cells(self):
        st = self.state
        src = st["source"]
        big, small = st.get("clock") or ("", "")
        return [   # the middle, then clockwise from the top
            (None, None, big, small, "info"),
            ("toggle-source", "earth+sun", tr("mn_" + src), "", "sun" if src == "sun" else "on"),
            ("next", "next", tr("mn_next"), "", "normal"),
            ("play", "play", tr("mn_play"), "", "normal"),
            ("close", "close", tr("mn_close"), "", "quiet"),
            ("wifi-menu", "wifi", tr("mn_wifi"), "", "warn"),
            ("bright", "bright", f"{st['brightness']}%", "", "normal"),
        ]

    def open_wifi(self):
        self.page = "wifi"
        self.surface = self._build()

    def _build(self):
        if self.page == "wifi":
            return self._build_wifi()
        t = self.text
        self.cells = self._cells()
        big = pygame.Surface((W * SS, H * SS), pygame.SRCALPHA)
        pygame.draw.circle(big, (0, 0, 0, 175), (CX * SS, CY * SS), R_FACE * SS)
        for (action, icon, label, small, tone), (cx, cy) in zip(self.cells, HEX_CENTRES):
            line, fill, color = TONES[tone]
            draw_hex(big, cx, cy, HEX_R, line, fill)
            if icon == "earth+sun":     # the source toggle: both, the one not showing dimmed
                src = self.state["source"]
                draw_icon(big, "earth", cx - 22, cy - 13, 34, color if src == "earth" else K["off"], dim=src != "earth")
                draw_icon(big, "sun", cx + 22, cy - 13, 34, color if src == "sun" else K["off"], dim=src != "sun")
            elif icon:
                draw_icon(big, icon, cx, cy - (17 if small else 13), 38, color)
        s = shrink(big)
        for (action, icon, label, small, tone), (cx, cy) in zip(self.cells, HEX_CENTRES):
            color = TONES[tone][2]
            if icon:
                g = t.render(label, 16, color, "mono")
                s.blit(g, g.get_rect(center=(cx, cy + (22 if small else 27))))
                if small:
                    g = t.render(small, 12, K["dim"], "sans")
                    s.blit(g, g.get_rect(center=(cx, cy + 40)))
            else:
                g = t.render(label, 34, color, "mono")
                s.blit(g, g.get_rect(center=(cx, cy - 8)))
                g = t.render(small, 14, K["dim"], "sans")
                s.blit(g, g.get_rect(center=(cx, cy + 22)))
        return s

    WIFI_HEX = ((CX - 78, 352), (CX + 78, 352))

    def _build_wifi(self):
        """How to reach the settings page: QR code of its .local address, the
        address and the IP; Close and Reset Wi-Fi below."""
        t = self.text
        st = self.state
        self.wifi_cells = [("close", "close", tr("mn_close"), "quiet"),
                           ("wifi-reset", "wifi", tr("mn_wifi_reset"), "warn") if st.get("wifi")
                           else (None, "wifi", tr("mn_wifi_reset"), "off")]
        big = pygame.Surface((W * SS, H * SS), pygame.SRCALPHA)
        pygame.draw.circle(big, (0, 0, 0, 225), (CX * SS, CY * SS), R_FACE * SS)
        for (action, icon, label, tone), (cx, cy) in zip(self.wifi_cells, self.WIFI_HEX):
            line, fill, color = TONES[tone]
            draw_hex(big, cx, cy, HEX_R - 6, line, fill)
            draw_icon(big, icon, cx, cy - 12, 32, color)
        s = shrink(big)
        for (action, icon, label, tone), (cx, cy) in zip(self.wifi_cells, self.WIFI_HEX):
            g = t.render(label, 14, TONES[tone][2], "mono")
            s.blit(g, g.get_rect(center=(cx, cy + 24)))
        url = st.get("url", "")
        matrix = qr_matrix(url) if url else None
        y = 44
        if matrix:
            px = max(3, min(7, 150 // len(matrix)))
            q = _qr(matrix, px)
            s.blit(q, q.get_rect(midtop=(CX, y)))
            y += q.get_height() + 10
        else:
            y += 70
        for txt, size, color, face in ((url.replace("http://", "").rstrip("/"), 20, K["cyan"], "bold"),
                                       (st.get("ip") or tr("scr_no_network"), 14, K["dim"], "sans")):
            g = t.render(txt, size, color, face)
            s.blit(g, g.get_rect(midtop=(CX, y)))
            y += g.get_height() + 2
        return s

    def hit(self, x, y):
        """Action at (x, y): a hexagon's action, None for the middle (and a
        Wi-Fi hexagon without Wi-Fi setup), "close" outside."""
        if self.page == "wifi":
            for (action, *_), (cx, cy) in zip(self.wifi_cells, self.WIFI_HEX):
                if in_hex(x, y, cx, cy, HEX_R):
                    return action
            return None if (x - CX) ** 2 + (y - CY) ** 2 < 200 ** 2 else "close"
        for (action, *_), (cx, cy) in zip(self.cells, HEX_CENTRES):
            if in_hex(x, y, cx, cy, HEX_R + HEX_GAP / 2):
                return action
        return "close"


def status_picture(text, icon, title, subtitle, line, tone="normal", progress=None):
    """Start-up and no-connection screen in the menu's style: the honeycomb in
    outline with the source's icon in the middle, and a status line."""
    big = pygame.Surface((W * SS, H * SS))
    big.fill(K["bg"])
    pygame.draw.circle(big, K["divider"], (CX * SS, CY * SS), (R_FACE - 1) * SS, 2 * SS)
    accent = TONES["sun" if icon == "sun" and tone == "normal" else tone][0]
    r = 46
    step = math.sqrt(3) * r + 10
    cy0 = 170
    for i, a in enumerate((None, -90, -30, 30, 90, 150, 210)):
        if a is None:
            cx, cy = CX, cy0
        else:
            cx, cy = CX + step * math.cos(math.radians(a)), cy0 + step * math.sin(math.radians(a))
        lit = i == 0 or (progress is not None and i <= round(6 * progress))
        draw_hex(big, cx, cy, r, accent if lit else K["line"], (0, 0, 0) if i == 0 else K["bg"], 2 if i == 0 else 1)
    draw_icon(big, icon, CX, cy0, 40, accent)
    s = shrink(big)
    y = cy0 + 2 * step - 6
    for txt, size, color, face in ((title, 26, K["white"], "bold"), (subtitle, 14, K["dim"], "sans"),
                                   (line, 16, accent, "mono")):
        if txt:
            g = text.render(txt, size, color, face)
            s.blit(g, g.get_rect(midtop=(CX, y)))
            y += g.get_height() + 6
    return s


class Screen:
    """The frame shown on the display. The main loop sets the picture and the
    overlays; draw() composes a new frame only when something changed and
    returns the dirty rectangles."""

    def __init__(self, text):
        self.text = text
        self.frame = pygame.Surface((W, H))
        self.cur = None
        self.nxt = None
        self.fade_t0 = 0.0
        self.fade_s = 0.0
        self.edge = ""
        self._edge_cache = ("", None, None)
        self.menu = None
        self.changed = True
        self.page = None          # full-screen text page (Wi-Fi setup) when set

    def show(self, picture, now, fade_s):
        """Start showing picture, fading from the current one over fade_s."""
        if self.cur is None or fade_s <= 0:
            self.cur, self.nxt = picture, None
        else:
            if self.nxt is not None:       # a fade still running: finish it at once
                self.cur = self.nxt
            self.nxt = picture
            self.fade_t0, self.fade_s = now, fade_s
        self.changed = True

    def fading(self):
        return self.nxt is not None

    def set_edge(self, text):
        if text != self.edge:
            self.edge = text
            self.changed = True

    def set_menu(self, menu):
        self.menu = menu
        self.changed = True

    def set_page(self, lines):
        """Full-screen text page instead of the picture; None to go back."""
        if lines != self.page:
            self.page = lines
            self.changed = True

    def draw(self, now):
        if not (self.changed or self.nxt is not None):
            return []
        self.changed = False
        f = self.frame
        if self.page is not None:
            self._draw_page(self.page)
            return [SCREEN.copy()]
        if self.cur is None:
            f.fill(K["bg"])
        else:
            f.blit(self.cur, (0, 0))
        if self.nxt is not None:
            a = (now - self.fade_t0) / self.fade_s
            if a >= 1.0:
                self.cur, self.nxt = self.nxt, None
                f.blit(self.cur, (0, 0))
            else:
                self.nxt.set_alpha(max(0, min(255, round(255 * a))))
                f.blit(self.nxt, (0, 0))
                self.nxt.set_alpha(None)
        if self.edge:
            if self._edge_cache[0] != self.edge:
                self._edge_cache = (self.edge,) + self.text.arc(self.edge)
            surf, rect = self._edge_cache[1], self._edge_cache[2]
            if surf is not None:
                f.blit(surf, rect)
        if self.menu is not None:
            f.blit(self.menu.surface, self.menu.rect)
        return [SCREEN.copy()]

    def _draw_page(self, lines):
        """A line is (text, size, kind); kind "pair" takes (label, value), "qr" a matrix."""
        styles = {"title": (K["amber"], "bold"), "strong": (K["cyan"], "mono"), "text": (K["white"], "sans"),
                  "mono": (K["white"], "mono"), "warn": (K["amber"], "mono"), "fail": (K["red"], "mono"),
                  "dim": (K["dim"], "sans")}
        f = self.frame
        f.fill(K["bg"])
        pygame.draw.circle(f, K["divider"], (CX, CY), R_FACE - 1, 2)
        surfs = []
        pairs = []
        for i, (t, size, kind) in enumerate(lines):
            if kind == "pair":
                pairs.append((self.text.render(t[0], size, K["dim"], "mono"),
                              self.text.render(t[1], size, K["cyan"], "mono")))
                if i + 1 < len(lines) and lines[i + 1][2] == "pair":
                    continue
                surfs.append(_pairs(pairs))   # consecutive pairs as one aligned block
                pairs = []
            elif kind == "qr":
                surfs.append(_qr(t, size))
            else:
                color, face = styles.get(kind, styles["text"])
                surfs.append(self.text.render(t, size, color, face))
        gap = 6
        y = CY - (sum(s.get_height() for s in surfs) + gap * (len(surfs) - 1)) // 2
        for s in surfs:
            f.blit(s, s.get_rect(midtop=(CX, y)))
            y += s.get_height() + gap


def _pairs(pairs):
    """Label / value rows, labels left-aligned in one column."""
    lw = max(label.get_width() for label, _ in pairs) + 12
    rows = [max(label.get_height(), value.get_height()) for label, value in pairs]
    s = pygame.Surface((lw + max(value.get_width() for _, value in pairs), sum(rows)))
    s.fill(K["bg"])
    y = 0
    for (label, value), h in zip(pairs, rows):
        s.blit(label, (0, y))
        s.blit(value, (lw, y))
        y += h
    return s


def _qr(matrix, px):
    """QR code: dark modules on white, px pixels per module."""
    n = len(matrix)
    s = pygame.Surface((n * px, n * px))
    s.fill((255, 255, 255))
    for y, row in enumerate(matrix):
        x = 0
        while x < n:   # one rectangle per run of dark modules
            if row[x]:
                start = x
                while x < n and row[x]:
                    x += 1
                s.fill((0, 0, 0), (start * px, y * px, (x - start) * px, px))
            else:
                x += 1
    return s
