"""Drawing with pygame: the picture (with a fade to the next one), the date
along the bottom edge, the quick menu and full-screen text pages (Wi-Fi setup).

Nothing is drawn unless something changed: between fades the frame stays as
it is and the display is not touched, so the Pi Zero's CPU is idle.
"""
import math
import os

import pygame

from .i18n import t as tr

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
}

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fonts")
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
FACES = {"sans": "B612-Regular.ttf", "bold": "B612-Bold.ttf", "mono": "B612Mono-Regular.ttf"}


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
                f = pygame.font.Font(None, round(size * 1.35))   # B612 runs larger per size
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


class Menu:
    """Quick menu drawn over the picture: big touch targets, opened by holding
    a finger on the screen. state comes from the main loop."""

    W, H = 300, 300

    def __init__(self, text, state, now, timeout=15.0):
        self.text = text
        self.state = state   # {"source": "earth", "brightness": 50, "wifi": bool}
        self.until = now + timeout
        self.timeout = timeout
        self.rect = pygame.Rect(0, 0, self.W, self.H)
        self.rect.center = (CX, CY)
        self.targets = []
        self.surface = self._build()

    def touch(self, now):
        self.until = now + self.timeout

    def update(self, state):
        self.state = state
        self.surface = self._build()

    def _build(self):
        t = self.text
        s = pygame.Surface((self.W, self.H))
        s.fill(K["bg"])
        pygame.draw.rect(s, K["dim"], s.get_rect(), 1)
        title = t.render(tr("mn_title"), 15, K["dim"])
        s.blit(title, title.get_rect(midtop=(self.W // 2, 12)))
        self.targets = []
        ox, oy = self.rect.topleft

        def target(r, action):
            self.targets.append((r.move(ox, oy), action))

        def box(r, color, width=1, fill=None, label=None, size=15, face="sans", text_color=None):
            if fill:
                s.fill(fill, r)
            pygame.draw.rect(s, color, r, width)
            if label:
                g = t.render(label, size, text_color or color, face)
                s.blit(g, g.get_rect(center=r.center))

        # Earth | Sun
        y = 40
        half = (self.W - 36 - 8) // 2
        for i, (key, label) in enumerate((("earth", tr("mn_earth")), ("sun", tr("mn_sun")))):
            b = pygame.Rect(18 + i * (half + 8), y, half, 46)
            if self.state["source"] == key:
                box(b, K["green"], 2, label=label, face="mono")
            else:
                box(b, K["line"], 1, label=label, face="mono", text_color=K["white"])
            target(b, "source-" + key)
        # Brightness - 50% +
        y += 58
        s.blit(t.render(tr("mn_brightness"), 15, K["white"]), (18, y + 13))
        for label, x, action in (("−", self.W - 18 - 44 - 8 - 58 - 8 - 44, "dim"),
                                 ("+", self.W - 18 - 44, "bright")):
            b = pygame.Rect(x, y, 44, 44)
            box(b, K["cyan"], label=label, size=22)
            target(b.inflate(12, 12), action)
        v = t.render(f"{self.state['brightness']}%", 16, K["cyan"], "mono")
        s.blit(v, v.get_rect(center=(self.W - 18 - 44 - 8 - 29, y + 22)))
        pygame.draw.line(s, K["divider"], (18, y + 54), (self.W - 19, y + 54))
        # Next | Play
        y += 64
        for i, (label, action) in enumerate(((tr("mn_next"), "next"), (tr("mn_play"), "play"))):
            b = pygame.Rect(18 + i * (half + 8), y, half, 46)
            box(b, K["cyan"], label=label)
            target(b, action)
        # Wi-Fi | Close
        y += 58
        buttons = [(tr("mn_wifi"), "wifi")] if self.state.get("wifi") else []
        buttons.append((tr("mn_close"), "close"))
        bw = (self.W - 36 - 8 * (len(buttons) - 1)) // len(buttons)
        for i, (label, action) in enumerate(buttons):
            b = pygame.Rect(18 + i * (bw + 8), y, bw, 46)
            if action == "close":
                box(b, K["cyan"], fill=K["cyan"], label=label, face="bold", text_color=K["bg"])
            else:
                box(b, K["amber"], label=label)
            target(b, action)
        return s

    def hit(self, x, y):
        """Action at (x, y): an item, None for empty menu space, "close" outside."""
        for r, action in self.targets:
            if r.collidepoint(x, y):
                return action
        return None if self.rect.collidepoint(x, y) else "close"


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
