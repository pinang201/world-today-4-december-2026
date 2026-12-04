#!/usr/bin/env python3
"""The World in One Day - Friday 4 December 2026.

Draws one newspaper front page summing up the world news of Friday
4 December 2026 and writes it to /output/entry.png (or to
$MAKEFUN_OUTPUT_DIR/entry.png when that variable is set).

Standard library only. The type is rasterised by the small TrueType
engine in this file from the bundled DejaVu faces; every scene is a
flat vector drawing made with the canvas primitives below. No
network, no clock, no randomness: two runs write the same bytes.
"""

import os
import struct
import zlib

W, H = 1024, 1024
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- colours

PAPER = (246, 241, 230)
PANEL = (255, 253, 246)
INK = (22, 26, 33)
MUTED = (102, 98, 90)
FAINT = (140, 134, 122)
RULE = (203, 195, 175)
RED = (176, 40, 32)
DARKRED = (140, 30, 24)
NAVY = (16, 36, 64)
NAVY2 = (28, 58, 96)
SKY = (198, 219, 233)
SEA = (74, 116, 158)
SAND = (233, 213, 168)
GOLD = (196, 148, 44)
GREEN = (52, 110, 66)
WHITE = (250, 250, 247)
CREAM = (240, 231, 205)
ORANGE = (230, 132, 38)
TEAL = (38, 118, 122)
PURPLE = (96, 74, 150)
BROWN = (128, 92, 52)

REGION_COLORS = {
    "EUROPE": (38, 84, 150),
    "MIDDLE EAST": (196, 120, 30),
    "ASIA": (176, 40, 32),
    "AMERICAS": (52, 110, 66),
    "AFRICA": (140, 96, 32),
    "OCEANIA": (38, 118, 122),
    "WORLD": (70, 70, 78),
}

TAG_COLORS = {
    "CONFIRMED": (38, 96, 52),
    "OFFICIAL": (16, 36, 64),
    "REPORTED": (120, 92, 20),
    "CLAIM": (150, 52, 40),
    "ONGOING": (96, 60, 130),
}

# ---------------------------------------------------------------- font engine


def _u16(b, o):
    return (b[o] << 8) | b[o + 1]


def _i16(b, o):
    v = _u16(b, o)
    return v - 65536 if v >= 32768 else v


def _u32(b, o):
    return (b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]


class Font:
    """A minimal TrueType reader: cmap (fmt 4/12), glyf, hmtx."""

    def __init__(self, path):
        self.data = open(path, "rb").read()
        d = self.data
        tables = {}
        n = _u16(d, 4)
        for i in range(n):
            off = 12 + i * 16
            tag = d[off:off + 4].decode("latin-1")
            tables[tag] = (_u32(d, off + 8), _u32(d, off + 12))
        self.tables = tables
        ho, _ = tables["head"]
        self.upem = _u16(d, ho + 18)
        self.loc_format = _i16(d, ho + 50)
        mo, _ = tables["maxp"]
        self.num_glyphs = _u16(d, mo + 4)
        hao, _ = tables["hhea"]
        self.num_hmtx = _u16(d, hao + 34)
        self._parse_cmap()
        self._glyph_cache = {}
        self._alpha_cache = {}

    def _table(self, tag):
        off, ln = self.tables[tag]
        return self.data[off:off + ln]

    def _parse_cmap(self):
        c = self._table("cmap")
        fmt4 = None
        fmt12 = None
        n = _u16(c, 2)
        for i in range(n):
            plat = _u16(c, 4 + i * 8)
            enc = _u16(c, 6 + i * 8)
            off = _u32(c, 8 + i * 8)
            if off == 0 or off + 2 > len(c):
                continue
            fmt = _u16(c, off)
            if fmt == 4 and plat in (0, 3):
                fmt4 = c[off:]
            elif fmt == 12 and plat in (0, 3):
                fmt12 = c[off:]
        self.fmt4 = fmt4
        self.fmt12 = fmt12

    def glyph_id(self, cp):
        if self.fmt12 is not None:
            t = self.fmt12
            n = _u32(t, 12)
            lo, hi = 0, n - 1
            while lo <= hi:
                mid = (lo + hi) // 2
                o = 16 + mid * 12
                s, e, base = _u32(t, o), _u32(t, o + 4), _u32(t, o + 8)
                if cp < s:
                    hi = mid - 1
                elif cp > e:
                    lo = mid + 1
                else:
                    return base + (cp - s)
            return 0
        t = self.fmt4
        if t is None:
            return 0
        seg2 = _u16(t, 6)
        seg = seg2 // 2
        end_off = 14
        start_off = end_off + seg2 + 2
        delta_off = start_off + seg2
        range_off = delta_off + seg2
        for i in range(seg):
            end = _u16(t, end_off + i * 2)
            if cp <= end:
                start = _u16(t, start_off + i * 2)
                if cp < start:
                    return 0
                delta = _i16(t, delta_off + i * 2)
                ro = _u16(t, range_off + i * 2)
                if ro == 0:
                    return (cp + delta) & 0xFFFF
                addr = range_off + i * 2 + ro + 2 * (cp - start)
                gid = _u16(t, addr)
                if gid:
                    gid = (gid + delta) & 0xFFFF
                return gid
        return 0

    def advance(self, gid):
        ho, _ = self.tables["hmtx"]
        if gid >= self.num_hmtx:
            gid = self.num_hmtx - 1
        return _u16(self.data, ho + gid * 4)

    def glyph_offset(self, gid):
        lo, _ = self.tables["loca"]
        if self.loc_format == 0:
            return _u16(self.data, lo + gid * 2) * 2, _u16(self.data, lo + gid * 2 + 2) * 2
        return _u32(self.data, lo + gid * 4), _u32(self.data, lo + gid * 4 + 4)

    def outline(self, gid, depth=0):
        """Return a list of contours; each contour a list of (x, y, on)."""
        if gid in self._glyph_cache:
            return self._glyph_cache[gid]
        go, _ = self.tables["glyf"]
        a, b = self.glyph_offset(gid)
        if a == b or depth > 4:
            self._glyph_cache[gid] = []
            return []
        d = self.data
        base = go + a
        ncont = _i16(d, base)
        if ncont < 0:
            contours = self._composite(base, depth)
            self._glyph_cache[gid] = contours
            return contours
        ends = [_u16(d, base + 10 + i * 2) for i in range(ncont)]
        total = ends[-1] + 1 if ends else 0
        p = base + 10 + ncont * 2
        ilen = _u16(d, p)
        p += 2 + ilen
        flags = []
        while len(flags) < total:
            f = d[p]
            p += 1
            flags.append(f)
            if f & 0x08:
                rep = d[p]
                p += 1
                flags.extend([f] * rep)
        xs = []
        x = 0
        for f in flags:
            if f & 0x02:
                v = d[p]
                p += 1
                x += v if (f & 0x10) else -v
            elif not (f & 0x10):
                x += _i16(d, p)
                p += 2
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 0x04:
                v = d[p]
                p += 1
                y += v if (f & 0x20) else -v
            elif not (f & 0x20):
                y += _i16(d, p)
                p += 2
            ys.append(y)
        contours = []
        start = 0
        for end in ends:
            pts = [(xs[i], ys[i], bool(flags[i] & 0x01))
                   for i in range(start, end + 1)]
            contours.append(pts)
            start = end + 1
        self._glyph_cache[gid] = contours
        return contours

    def _composite(self, base, depth):
        d = self.data
        p = base + 10
        out = []
        while True:
            flags = _u16(d, p)
            comp_gid = _u16(d, p + 2)
            p += 4
            if flags & 0x0001:
                ax, ay = _i16(d, p), _i16(d, p + 2)
                p += 4
            else:
                ax, ay = d[p] - 256 if d[p] > 127 else d[p], \
                    d[p + 1] - 256 if d[p + 1] > 127 else d[p + 1]
                p += 2
            sx = sy = 1.0
            if flags & 0x0008:
                sx = sy = _i16(d, p) / 16384.0
                p += 2
            elif flags & 0x0040:
                sx = _i16(d, p) / 16384.0
                sy = _i16(d, p + 2) / 16384.0
                p += 4
            elif flags & 0x0080:
                p += 8
            for contour in self.outline(comp_gid, depth + 1):
                out.append([(round(x * sx) + ax, round(y * sy) + ay, on)
                            for (x, y, on) in contour])
            if not (flags & 0x0020):
                break
        return out


SS = 3  # supersampling factor for glyph rasterisation


def _flatten(contours, scale):
    """Turn glyph contours into polygons of device-space points."""
    polys = []
    for pts in contours:
        if not pts:
            continue
        # normalise: start with an on-curve point
        seq = list(pts)
        if not seq[0][2]:
            if seq[-1][2]:
                seq = [seq[-1]] + seq[:-1]
            else:
                mx = (seq[0][0] + seq[-1][0]) / 2.0
                my = (seq[0][1] + seq[-1][1]) / 2.0
                seq = [(mx, my, True)] + seq
        poly = []
        i = 0
        n = len(seq)
        start = seq[0]
        poly.append((start[0] * scale, start[1] * scale))
        cur = start
        while i < n:
            nxt = seq[(i + 1) % n]
            if nxt[2]:
                poly.append((nxt[0] * scale, nxt[1] * scale))
                cur = nxt
                i += 1
            else:
                after = seq[(i + 2) % n]
                if after[2]:
                    end = after
                    steps = 8
                    for s in range(1, steps + 1):
                        t = s / steps
                        mt = 1 - t
                        x = mt * mt * cur[0] + 2 * mt * t * nxt[0] + t * t * end[0]
                        y = mt * mt * cur[1] + 2 * mt * t * nxt[1] + t * t * end[1]
                        poly.append((x * scale, y * scale))
                    cur = end
                    i += 2
                else:
                    end = ((nxt[0] + after[0]) / 2.0, (nxt[1] + after[1]) / 2.0, True)
                    steps = 8
                    for s in range(1, steps + 1):
                        t = s / steps
                        mt = 1 - t
                        x = mt * mt * cur[0] + 2 * mt * t * nxt[0] + t * t * end[0]
                        y = mt * mt * cur[1] + 2 * mt * t * nxt[1] + t * t * end[1]
                        poly.append((x * scale, y * scale))
                    cur = end
                    i += 1
        polys.append(poly)
    return polys


def glyph_alpha(font, cp, size, shear=0.0):
    """(alpha bytearray, w, h, bearing_x, bearing_top) at pixel size."""
    key = (id(font), cp, size, round(shear, 3))
    if key in font._alpha_cache:
        return font._alpha_cache[key]
    gid = font.glyph_id(cp)
    scale = size * SS / font.upem
    contours = font.outline(gid)
    if not contours:
        res = (bytearray(0), 0, 0, 0, 0)
        font._alpha_cache[key] = res
        return res
    polys = _flatten(contours, scale)
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    minx, maxx = int(min(xs)) - 1, int(max(xs)) + 2
    miny, maxy = int(min(ys)) - 1, int(max(ys)) + 2
    gw, gh = maxx - minx, maxy - miny
    buf = bytearray(gw * gh)
    # scanline fill, non-zero winding, at supersampled resolution
    edges = []
    for poly in polys:
        for i in range(len(poly)):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % len(poly)]
            if y1 != y2:
                edges.append((x1, y1, x2, y2))
    for row in range(gh):
        yc = row + miny + 0.5
        hits = []
        for (x1, y1, x2, y2) in edges:
            if (y1 <= yc < y2) or (y2 <= yc < y1):
                xi = x1 + (yc - y1) * (x2 - x1) / (y2 - y1)
                hits.append((xi, 1 if y2 > y1 else -1))
        hits.sort()
        wind = 0
        for j in range(len(hits) - 1):
            wind += hits[j][1]
            if wind != 0:
                xa = int(hits[j][0]) + 1
                xb = int(hits[j + 1][0])
                for xx in range(max(xa, minx), min(xb, maxx - 1) + 1):
                    buf[row * gw + (xx - minx)] = 255
    # the buffer's first row is the glyph's bottom (font space is y-up);
    # flip it so row zero is the top before downsampling
    flipped = bytearray(gw * gh)
    for r in range(gh):
        flipped[r * gw:(r + 1) * gw] = buf[(gh - 1 - r) * gw:(gh - r) * gw]
    buf = flipped
    bxoff = 0
    if shear:
        # Faux italic, applied to the supersampled buffer BEFORE the
        # downsample, inside a widened buffer so no ink is clipped: each
        # row shifts by shear * (its distance below the top), measured in
        # supersampled pixels, and the box downsample below then smooths
        # the slant. (The old code shifted the already-downsampled rows
        # inside the un-widened glyph box, so the right-hand ink of every
        # row fell off the edge -- worst at the bottom, where the shift
        # is largest -- which ate the stems of narrow glyphs such as
        # "l" and "i" and left the standfirst speckled and broken.)
        shifts = [int(round(shear * r)) for r in range(gh)]
        lo = min(0, min(shifts))
        hi = max(0, max(shifts))
        gw2 = gw + (hi - lo)
        wide = bytearray(gw2 * gh)
        for r in range(gh):
            s = shifts[r] - lo
            wide[r * gw2 + s:r * gw2 + s + gw] = buf[r * gw:(r + 1) * gw]
        buf = wide
        gw = gw2
        bxoff = lo  # the widened buffer's left edge sits lo px left of minx
    # downsample SS x SS
    ow, oh = gw // SS, gh // SS
    out = bytearray(ow * oh)
    for oy in range(oh):
        for ox in range(ow):
            tot = 0
            for dy in range(SS):
                base = (oy * SS + dy) * gw + ox * SS
                for dx in range(SS):
                    tot += buf[base + dx]
            out[oy * ow + ox] = tot // (SS * SS)
    bx = (minx + bxoff) // SS
    by = maxy // SS  # distance from baseline up to glyph top, in px
    res = (out, ow, oh, bx, by)
    font._alpha_cache[key] = res
    return res


class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.buf = bytearray(bytes(bg) * (w * h))

    def px(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.buf[i:i + 3] = bytes(color)

    def blend(self, x, y, color, a):
        if 0 <= x < self.w and 0 <= y < self.h and a:
            i = (y * self.w + x) * 3
            if a >= 255:
                self.buf[i:i + 3] = bytes(color)
            else:
                ia = 255 - a
                self.buf[i] = (color[0] * a + self.buf[i] * ia) // 255
                self.buf[i + 1] = (color[1] * a + self.buf[i + 1] * ia) // 255
                self.buf[i + 2] = (color[2] * a + self.buf[i + 2] * ia) // 255

    def rect(self, x, y, w, h, color):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            i = (yy * self.w + x0) * 3
            self.buf[i:i + len(row)] = row

    def frame(self, x, y, w, h, color, t=1):
        self.rect(x, y, w, t, color)
        self.rect(x, y + h - t, w, t, color)
        self.rect(x, y, t, h, color)
        self.rect(x + w - t, y, t, h, color)

    def line(self, x1, y1, x2, y2, color, t=1):
        dx, dy = x2 - x1, y2 - y1
        steps = max(abs(dx), abs(dy), 1)
        r = max(0, (t - 1) // 2)
        for i in range(steps + 1):
            x = x1 + dx * i // steps
            y = y1 + dy * i // steps
            self.rect(x - r, y - r, t, t, color)

    def circle(self, cx, cy, r, color, fill=True):
        for yy in range(cy - r, cy + r + 1):
            dy = yy - cy
            span = int((r * r - dy * dy) ** 0.5) if abs(dy) <= r else -1
            if span < 0:
                continue
            if fill:
                self.rect(cx - span, yy, span * 2 + 1, 1, color)
            else:
                self.px(cx - span, yy, color)
                self.px(cx + span, yy, color)

    def ring(self, cx, cy, r, color, t=2):
        for k in range(t):
            self.circle(cx, cy, r - k, color, fill=False)

    def poly(self, pts, color):
        """Filled polygon via scanline even-odd on pixel centres."""
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        y0, y1 = max(0, min(ys)), min(self.h - 1, max(ys))
        n = len(pts)
        for yy in range(y0, y1 + 1):
            yc = yy + 0.5
            hits = []
            for i in range(n):
                x1, y1p = pts[i]
                x2, y2p = pts[(i + 1) % n]
                if (y1p <= yc < y2p) or (y2p <= yc < y1p):
                    hits.append(x1 + (yc - y1p) * (x2 - x1) / (y2p - y1p))
            hits.sort()
            for j in range(0, len(hits) - 1, 2):
                xa = int(hits[j] + 0.5)
                xb = int(hits[j + 1] + 0.5)
                self.rect(xa, yy, max(0, xb - xa), 1, color)

    def triangle(self, a, b, c, color):
        self.poly([a, b, c], color)

    # ------------------------------------------------------------ text

    def text(self, x, ybase, s, font, size, color, tracking=0, shear=0.0):
        pen = x
        for ch in s:
            cp = ord(ch)
            gid = font.glyph_id(cp)
            adv = font.advance(gid) * size / font.upem
            if ch != " ":
                alpha, gw, gh, bx, by = glyph_alpha(font, cp, size, shear)
                ox = int(pen + bx)
                oy = int(ybase - by)
                for yy in range(gh):
                    base = yy * gw
                    for xx in range(gw):
                        a = alpha[base + xx]
                        if a:
                            self.blend(ox + xx, oy + yy, color, a)
            pen += adv + tracking
        return pen - tracking if s else x

    def text_r(self, xright, ybase, s, font, size, color, tracking=0, shear=0.0):
        wdt = self.measure(s, font, size, tracking)
        return self.text(xright - wdt, ybase, s, font, size, color, tracking, shear)

    def text_c(self, xcenter, ybase, s, font, size, color, tracking=0, shear=0.0):
        wdt = self.measure(s, font, size, tracking)
        return self.text(xcenter - wdt // 2, ybase, s, font, size, color, tracking, shear)

    @staticmethod
    def measure(s, font, size, tracking=0):
        tot = 0.0
        for ch in s:
            gid = font.glyph_id(ord(ch))
            tot += font.advance(gid) * size / font.upem + tracking
        return int(tot - tracking) if s else 0

    def wrap(self, s, font, size, maxw, tracking=0):
        words = s.split()
        lines = []
        cur = ""
        for wd in words:
            trial = (cur + " " + wd).strip()
            if self.measure(trial, font, size, tracking) <= maxw or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
        return lines


# ---------------------------------------------------------------- PNG writer


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def write_png(cv, path):
    raw = bytearray()
    stride = cv.w * 3
    prev = bytearray(stride)
    for yy in range(cv.h):
        row = cv.buf[yy * stride:(yy + 1) * stride]
        best = None
        best_score = None
        for ftype in range(5):
            if ftype == 0:
                filt = bytes(row)
            else:
                filt = bytearray(stride)
                for i in range(stride):
                    a = row[i - 3] if i >= 3 else 0
                    b = prev[i]
                    c = prev[i - 3] if i >= 3 else 0
                    if ftype == 1:
                        pred = a
                    elif ftype == 2:
                        pred = b
                    elif ftype == 3:
                        pred = (a + b) // 2
                    else:
                        pred = _paeth(a, b, c)
                    filt[i] = (row[i] - pred) & 0xFF
                filt = bytes(filt)
            score = sum(v if v < 128 else 256 - v for v in filt[::7])
            if best_score is None or score < best_score:
                best_score = score
                best = bytes([ftype]) + filt
        raw += best
        prev = bytearray(row)

    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        return out + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", cv.w, cv.h, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


# ---------------------------------------------------------------- scenes
# Every scene paints inside the rect (x, y, w, h) it is handed.


def scene_nino(cv, x, y, w, h):
    cv.rect(x, y, w, h, (168, 205, 226))
    cv.rect(x, y + h * 2 // 3, w, h // 3, SEA)
    cv.circle(x + w - 26, y + 20, 12, GOLD)
    for dx, dy in ((-18, 0), (18, 0), (0, -18), (0, 18), (-13, -13), (13, 13)):
        cv.line(x + w - 26 + dx // 2, y + 20 + dy // 2,
                x + w - 26 + dx, y + 20 + dy, GOLD, 2)
    gx, gy, gr = x + w // 3, y + h // 2 + 4, min(w, h) // 3
    cv.circle(gx, gy, gr, (90, 150, 190))
    cv.circle(gx, gy, gr, (120, 175, 120), fill=False)
    for k in range(-2, 3):
        yy = gy + k * gr // 3
        span = int((gr * gr - (yy - gy) ** 2) ** 0.5)
        cv.line(gx - span, yy, gx + span, yy, (120, 175, 120), 1)
    cv.line(gx, gy - gr, gx, gy + gr, (120, 175, 120), 1)
    cv.circle(gx + gr // 3, gy + gr // 6, gr // 3, RED)
    cv.circle(gx + gr // 3, gy + gr // 6, gr // 5, ORANGE)
    tx = x + w - 44
    cv.rect(tx, y + 14, 8, h - 34, WHITE)
    cv.frame(tx, y + 14, 8, h - 34, INK, 1)
    cv.rect(tx + 1, y + 20, 6, h - 40, RED)
    cv.circle(tx + 4, y + h - 12, 9, RED)
    cv.circle(tx + 4, y + h - 12, 9, INK, fill=False)


def scene_kyiv(cv, x, y, w, h):
    cv.rect(x, y, w, h, (172, 186, 205))
    cv.rect(x, y + h - 14, w, 14, (90, 96, 108))
    for bx, bw, bh in ((2, 26, 30), (30, 20, 42), (120, 24, 36), (148, 18, 26)):
        cv.rect(x + bx, y + h - 14 - bh, bw, bh, NAVY2)
    mx, my, mw, mh = x + 52, y + h - 14 - 34, 64, 34
    cv.rect(mx, my, mw, mh, (226, 220, 205))
    cv.frame(mx, my, mw, mh, INK, 1)
    cv.rect(mx, my, mw, 10, RED)
    for i in range(4):
        cv.rect(mx + 6 + i * 15, my + 15, 9, 12, SKY)
    dx_, dy_ = x + w - 34, y + 14
    cv.rect(dx_ - 7, dy_ - 3, 14, 6, INK)
    for rx, ry in ((-12, -8), (12, -8), (-12, 8), (12, 8)):
        cv.line(dx_ + rx - 5, dy_ + ry, dx_ + rx + 5, dy_ + ry, INK, 2)
        cv.line(dx_, dy_, dx_ + rx, dy_ + ry, INK, 1)
    sx, sy = x + 34, y + 16
    star = [(sx + int(11 * v), sy + int(11 * u)) for (v, u) in
            ((0, -1), (0.25, -0.3), (1, -0.3), (0.4, 0.15), (0.65, 0.8),
             (0, 0.4), (-0.65, 0.8), (-0.4, 0.15), (-1, -0.3), (-0.25, -0.3))]
    cv.poly(star, ORANGE)
    cv.poly([(sx + int(6 * v), sy + int(6 * u)) for (v, u) in
             ((0, -1), (0.25, -0.3), (1, -0.3), (0.4, 0.15), (0.65, 0.8),
              (0, 0.4), (-0.65, 0.8), (-0.4, 0.15), (-1, -0.3), (-0.25, -0.3))],
            GOLD)


def scene_beijing(cv, x, y, w, h):
    cv.rect(x, y, w, h, SKY)
    cv.rect(x, y + h - 12, w, 12, (150, 132, 96))
    for px_, flag in ((x + w // 4, "cn"), (x + 3 * w // 4, "kp")):
        cv.rect(px_, y + 8, 3, h - 20, INK)
        fw, fh = 44, 26
        wave = [(px_ + 3, y + 8), (px_ + 3 + fw, y + 11),
                (px_ + 3 + fw, y + 11 + fh), (px_ + 3, y + 8 + fh)]
        cv.poly(wave, RED)
        if flag == "cn":
            for sx, sy in ((8, 6), (17, 3), (19, 8), (19, 13), (16, 17)):
                cv.circle(px_ + 3 + sx, y + 8 + sy, 2, GOLD)
        else:
            cv.rect(px_ + 3, y + 16, fw, 5, NAVY)
            cv.rect(px_ + 3, y + 26, fw, 4, WHITE)
            cv.circle(px_ + 16, y + 20, 6, WHITE)
            cv.circle(px_ + 16, y + 20, 4, RED)
    cv.circle(x + w // 2, y + h - 26, 10, GOLD)
    cv.line(x + w // 2 - 16, y + h - 16, x + w // 2 - 4, y + h - 22, INK, 2)
    cv.line(x + w // 2 + 16, y + h - 16, x + w // 2 + 4, y + h - 22, INK, 2)


def scene_chip(cv, x, y, w, h):
    cv.rect(x, y, w, h, (206, 216, 228))
    cx = x + w // 3
    cv.poly([(cx - 34, y + 34), (cx, y + 8), (cx + 34, y + 34)], NAVY)
    cv.rect(cx - 38, y + 34, 76, 5, NAVY)
    for i in range(5):
        cv.rect(cx - 32 + i * 14, y + 39, 7, h - 51, (240, 240, 238))
    cv.rect(cx - 40, y + h - 12, 80, 5, NAVY)
    qx, qy, qs = x + w - 62, y + h // 2 - 20, 40
    cv.rect(qx, qy, qs, qs, TEAL)
    cv.frame(qx, qy, qs, qs, INK, 1)
    cv.rect(qx + 10, qy + 10, qs - 20, qs - 20, (30, 90, 96))
    for i in range(4):
        cv.rect(qx + 6 + i * 8, qy - 6, 3, 6, INK)
        cv.rect(qx + 6 + i * 8, qy + qs, 3, 6, INK)
        cv.rect(qx - 6, qy + 6 + i * 8, 6, 3, INK)
        cv.rect(qx + qs, qy + 6 + i * 8, 6, 3, INK)


def scene_accord(cv, x, y, w, h):
    cv.rect(x, y, w, h, (214, 224, 236))
    bx, by = x + 12, y + h - 34
    cv.rect(bx, by, 74, 24, (242, 242, 240))
    cv.poly([(bx, by), (bx + 37, by - 14), (bx + 74, by)], NAVY2)
    for i in range(4):
        cv.rect(bx + 8 + i * 17, by + 4, 6, 16, SKY)
    cols = (RED, TEAL, GOLD, GREEN, PURPLE, ORANGE)
    for i, col in enumerate(cols):
        cx = x + 108 + (i % 3) * 30
        cy = y + 16 + (i // 3) * 30
        cv.circle(cx, cy, 11, col)
        cv.line(cx - 5, cy, cx - 1, cy + 5, WHITE, 2)
        cv.line(cx - 1, cy + 5, cx + 6, cy - 5, WHITE, 2)


def scene_nepal(cv, x, y, w, h):
    cv.rect(x, y, w, h, SKY)
    cv.poly([(x, y + h), (x + w // 3, y + 8), (x + 2 * w // 3, y + h)], (110, 124, 140))
    cv.poly([(x + w // 3, y + 8), (x + w // 3 - 11, y + 26), (x + w // 3 + 11, y + 26)],
            WHITE)
    cv.poly([(x + w // 3, y + h), (x + 2 * w // 3, y + 16), (x + w, y + h)],
            (88, 102, 120))
    cv.poly([(x + 2 * w // 3, y + 16), (x + 2 * w // 3 - 9, y + 31),
             (x + 2 * w // 3 + 9, y + 31)], WHITE)
    for k in range(3):
        pts = [(x + 6 + i * 14, y + h - 8 - k * 7 + (4 if i % 2 else 0))
               for i in range(w // 14)]
        for i in range(len(pts) - 1):
            cv.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], SEA, 2)
    hx, hy = x + w - 34, y + h - 24
    cv.rect(hx, hy, 22, 14, BROWN)
    cv.poly([(hx - 3, hy), (hx + 11, hy - 9), (hx + 25, hy)], DARKRED)


def scene_bitcoin(cv, x, y, w, h):
    cv.rect(x, y, w, h, (24, 28, 38))
    for gy in range(1, 4):
        cv.line(x + 6, y + gy * h // 4, x + w - 6, y + gy * h // 4, (52, 60, 76), 1)
    pts = [(x + 8, y + 12), (x + w // 4, y + 20), (x + w // 2, y + 16),
           (x + 5 * w // 8, y + h // 2), (x + 3 * w // 4, y + h // 2 + 6),
           (x + w - 22, y + h - 16)]
    for i in range(len(pts) - 1):
        cv.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], RED, 3)
    cv.poly([(x + w - 22, y + h - 16), (x + w - 34, y + h - 14),
             (x + w - 24, y + h - 26)], RED)
    cv.circle(x + 24, y + h - 20, 13, ORANGE)
    cv.circle(x + 24, y + h - 20, 13, GOLD, fill=False)
    cv.text_c(x + 24, y + h - 14, "B", SANS_B, 15, WHITE)


def scene_israel(cv, x, y, w, h):
    cv.rect(x, y, w, h, SKY)
    cv.rect(x, y + h - 12, w, 12, (170, 158, 128))
    bx, by, bw, bh = x + 14, y + h - 12 - 26, 62, 26
    cv.rect(bx, by, bw, bh, (236, 232, 222))
    cv.frame(bx, by, bw, bh, INK, 1)
    cv.poly([(bx, by), (bx + bw // 2, by - 10), (bx + bw, by)], NAVY2)
    px_ = x + w - 44
    cv.rect(px_, y + 8, 3, h - 20, INK)
    cv.rect(px_ + 3, y + 8, 40, 24, WHITE)
    cv.frame(px_ + 3, y + 8, 40, 24, INK, 1)
    cv.rect(px_ + 3, y + 11, 40, 4, NAVY2)
    cv.rect(px_ + 3, y + 25, 40, 4, NAVY2)
    cx, cy = px_ + 23, y + 20
    cv.poly([(cx, cy - 6), (cx + 5, cy + 3), (cx - 5, cy + 3)], NAVY2)
    cv.poly([(cx, cy + 6), (cx + 5, cy - 3), (cx - 5, cy - 3)], NAVY2)


def scene_hormuz(cv, x, y, w, h):
    cv.rect(x, y, w, h, (188, 214, 230))
    cv.poly([(x, y + h // 3), (x + 26, y + 6), (x + 52, y + h // 3)], SAND)
    cv.poly([(x + w, y + h // 3), (x + w - 30, y + 10), (x + w - 58, y + h // 3)], SAND)
    cv.rect(x, y + h // 3, w, h - h // 3, SEA)
    for k in range(2):
        for i in range(6):
            wx = x + 10 + i * (w // 6) + k * 9
            wy = y + h // 3 + 12 + k * 14
            cv.line(wx, wy, wx + 8, wy - 3, WHITE, 2)
            cv.line(wx + 8, wy - 3, wx + 16, wy, WHITE, 2)
    sx, sy = x + w // 2 - 34, y + h // 2 + 2
    cv.poly([(sx, sy + 16), (sx + 68, sy + 16), (sx + 60, sy + 26), (sx + 8, sy + 26)],
            DARKRED)
    for i in range(4):
        cv.rect(sx + 8 + i * 14, sy + 2, 12, 13,
                (RED, TEAL, GOLD, GREEN)[i])
    cv.rect(sx + 50, sy - 8, 10, 10, INK)
    cv.circle(x + w - 20, y + 12, 7, RED)
    cv.ring(x + w - 20, y + 12, 11, RED, 1)


def scene_nobel(cv, x, y, w, h):
    cv.rect(x, y, w, h, (226, 216, 190))
    cv.poly([(x + w // 2 - 16, y), (x + w // 2 - 4, y), (x + w // 2, y + 22)],
            RED)
    cv.poly([(x + w // 2 + 16, y), (x + w // 2 + 4, y), (x + w // 2, y + 22)],
            NAVY2)
    cv.circle(x + w // 2, y + h // 2 + 8, 20, GOLD)
    cv.ring(x + w // 2, y + h // 2 + 8, 15, (160, 116, 30), 2)
    cv.circle(x + w // 2, y + h // 2 + 4, 6, (160, 116, 30), fill=False)
    cv.line(x + w // 2 - 4, y + h // 2 + 14, x + w // 2 + 4, y + h // 2 + 14,
            (160, 116, 30), 2)
    for sx in (x + 18, x + w - 18):
        for i in range(5):
            cv.circle(sx, y + 16 + i * 11, 3, GREEN)


def scene_cyber(cv, x, y, w, h):
    cv.rect(x, y, w, h, (30, 40, 58))
    mx, my, mw, mh = x + 14, y + 10, w - 64, h - 26
    cv.rect(mx, my, mw, mh, (16, 22, 34))
    cv.frame(mx, my, mw, mh, TEAL, 2)
    for i in range(3):
        cv.rect(mx + 8, my + 8 + i * 11, mw - 30 - i * 22, 5, (64, 150, 140))
    sx, sy = x + w - 34, y + h // 2
    cv.poly([(sx, sy - 16), (sx + 14, sy - 10), (sx + 14, sy + 4),
             (sx, sy + 16), (sx - 14, sy + 4), (sx - 14, sy - 10)], TEAL)
    cv.circle(sx, sy - 2, 5, (16, 22, 34))
    cv.rect(sx - 2, sy + 1, 4, 7, (16, 22, 34))


def scene_aid(cv, x, y, w, h):
    cv.rect(x, y, w, h, (196, 208, 224))
    tx = x + 16
    cv.rect(tx, y + 14, 16, h - 14, (120, 110, 96))
    cv.poly([(tx - 3, y + 14), (tx + 8, y + 2), (tx + 19, y + 14)], (90, 82, 70))
    cv.circle(tx + 8, y + 24, 6, WHITE)
    cv.line(tx + 8, y + 24, tx + 8, y + 20, INK, 1)
    cv.line(tx + 8, y + 24, tx + 11, y + 25, INK, 1)
    bx, by, bw, bh = x + w // 2 - 6, y + h - 34, 52, 26
    cv.rect(bx, by, bw, bh, (240, 238, 232))
    cv.frame(bx, by, bw, bh, INK, 1)
    cv.rect(bx + bw // 2 - 3, by + 5, 6, 16, RED)
    cv.rect(bx + bw // 2 - 8, by + 10, 16, 6, RED)
    cv.line(bx, by, bx + bw, by, INK, 1)


def scene_sanders(cv, x, y, w, h):
    cv.rect(x, y, w, h, (240, 234, 220))
    cv.poly([(x + w - 30, y + 6), (x + w - 44, y + 26), (x + w - 34, y + 26),
             (x + w - 42, y + 44)], GOLD)
    px_, py = x + 16, y + h - 12
    cv.poly([(px_, py), (px_ + 12, py - 20), (px_ + 44, py - 20), (px_ + 56, py)],
            NAVY)
    cv.rect(px_ + 22, py - 30, 12, 10, NAVY)
    cv.circle(px_ + 28, py - 36, 7, (226, 190, 150))


SCENES = {
    "nino": scene_nino, "kyiv": scene_kyiv, "beijing": scene_beijing,
    "chip": scene_chip, "accord": scene_accord, "nepal": scene_nepal,
    "bitcoin": scene_bitcoin, "israel": scene_israel, "hormuz": scene_hormuz,
    "nobel": scene_nobel, "cyber": scene_cyber, "aid": scene_aid,
    "sanders": scene_sanders,
}


# ---------------------------------------------------------------- content

HEROES = [
    dict(n=1, kicker="GENEVA · CLIMATE", region="WORLD", tag="OFFICIAL",
         scene="nino", banner="+3.7°C PACIFIC",
         headline="Strongest El Niño on record",
         deck="The WMO says it is the strongest since records began in "
              "1950; November first passed 2°C.",
         source="UN News · BBC"),
    dict(n=2, kicker="KYIV · WAR", region="EUROPE", tag="CONFIRMED",
         scene="kyiv", banner="4 KILLED",
         headline="Mall struck on third day of Kyiv raids",
         deck="Four killed at the Oasis mall. Drones hit the German "
              "embassy a day earlier.",
         source="Reuters · AAP"),
    dict(n=3, kicker="BEIJING · DIPLOMACY", region="ASIA", tag="CONFIRMED",
         scene="beijing", banner="SINCE 1982",
         headline="Kim in Beijing, first state visit since 1982",
         deck="Kim and Xi pledge closer ties, days before Xi meets Trump "
              "at the G20 summit in Miami.",
         source="Reuters"),
]

ROW_B = [
    dict(n=4, kicker="WASHINGTON · CHIPS", region="AMERICAS", tag="REPORTED",
         scene="chip", banner=None,
         headline="Nvidia chief grilled over China chip sales",
         deck="Lawmakers say its top lawyer contradicted CEO Huang.",
         source="Reuters"),
    dict(n=5, kicker="WASH. · AI ACCORD", region="AMERICAS", tag="OFFICIAL",
         scene="accord", banner=None,
         headline="White House sets AI accord milestones",
         deck="SpaceX, Google, Meta, Nvidia, OpenAI and Anthropic agree.",
         source="Reuters · White House"),
    dict(n=6, kicker="KATHMANDU · DISASTER", region="ASIA", tag="REPORTED",
         scene="nepal", banner="5,366",
         headline="Nepal declares 3,915 missing dead",
         deck="August's glacier floods: the official toll climbs to 5,366.",
         source="Al Jazeera · IBC"),
    dict(n=7, kicker="MARKETS · CRYPTO", region="WORLD", tag="CONFIRMED",
         scene="bitcoin", banner="$52,358",
         headline="Bitcoin sinks to a two-year low",
         deck="Down 9% on encryption fears; Asian shares climb 1.1%.",
         source="Reuters"),
    dict(n=8, kicker="JERUSALEM · POLITICS", region="MIDDLE EAST", tag="REPORTED",
         scene="israel", banner=None,
         headline="Eisenkot closer to ousting Netanyahu",
         deck="Six MPs quit Bennett's party for Eisenkot's coalition.",
         source="Reuters · TOI"),
]

ROW_C = [
    dict(n=9, kicker="HORMUZ · ENERGY", region="MIDDLE EAST", tag="REPORTED",
         scene="hormuz", banner=None,
         headline="LNG carrier hit in Hormuz",
         deck="Ship with two Indian crew struck; US drops Iran deal.",
         source="IBC · The Hindu"),
    dict(n=10, kicker="OSLO · NOBEL", region="EUROPE", tag="REPORTED",
         scene="nobel", banner=None,
         headline="Labour votes out Nobel committee chief",
         deck="Norway's ruling party drops its own Peace Prize nominee.",
         source="The Hindu"),
    dict(n=11, kicker="CANBERRA · CYBER", region="OCEANIA", tag="CONFIRMED",
         scene="cyber", banner=None,
         headline="Monash IVF breach exposes patient data",
         deck="Health, contact and bank data hit in latest breach.",
         source="Reuters"),
    dict(n=12, kicker="LONDON · GAZA AID", region="EUROPE", tag="REPORTED",
         scene="aid", banner=None,
         headline="80 MPs demand Gaza aid action",
         deck="Cross-party motion presses for aid into the enclave.",
         source="Al Jazeera"),
    dict(n=13, kicker="WASH. · AI POLITICS", region="AMERICAS", tag="REPORTED",
         scene="sanders", banner=None,
         headline="Sanders declares an “AI emergency”",
         deck="“AI poses an unprecedented threat,” Sanders warns.",
         source="Times of India"),
]

ALSO = [
    (14, "BRUSSELS", "Rubio warns wider war; Poland eyes shootdowns", "Hindu", "EUROPE"),
    (15, "SEOUL", "China has not accepted N. Korea as nuclear state", "Hindu", "ASIA"),
    (16, "GAZA", "Rain floods tents; rescuers miss 80% of calls", "AJ", "MIDDLE EAST"),
    (17, "DELHI", "Parliament passes women's quota, map-redraw bills", "Reuters", "ASIA"),
    (18, "MUMBAI", "RBI rate decision due; rupee near 92.74 per dollar", "Wires", "ASIA"),
    (19, "DHAKA", "Hasina delays Bangladesh return until 31 Dec", "IBC", "ASIA"),
    (20, "ISLAMABAD", "US moves to cut UBL UAE branches from dollars", "IBC", "ASIA"),
    (21, "HAITI", "Force secures base near capital in win over gangs", "Wires", "AMERICAS"),
    (22, "ZURICH", "AI-powered cyberattacks hit 10 Swiss organisations", "Wires", "EUROPE"),
    (23, "CHESS", "Gukesh–Sindarov Game 7 ends drawn", "Wires", "WORLD"),
    (24, "FOOTBALL", "Newcastle 2–1 Man Utd; Barcelona 2–1 Atlético", "Wires", "EUROPE"),
    (25, "ARIZONA", "Trump to break ground at TSMC plant; forum", "Reuters", "AMERICAS"),
    (26, "MARKETS", "Dollar highest since March 2025; Brent at $93.13", "Reuters", "WORLD"),
    (27, "AUSTRALIA", "Extreme heat raises bushfire fears", "Wires", "OCEANIA"),
    (28, "GAMBIA", "Would-be migrants pin hopes on the next president", "Reuters", "AFRICA"),
    (29, "NIGERIA", "Militants flaunt weapons on TikTok, researchers warn", "GNET", "AFRICA"),
    (30, "MOSCOW", "Russia summons UK, French envoys over “fake” leak", "AFP", "EUROPE"),
]

TIMELINE = ("01:50 Canberra — IVF breach disclosed  ·  02:52 London — MPs file "
            "Gaza aid motion  ·  03:05 Washington — AI accord milestones set  ·  "
            "13:30 New York — November jobs report due  ·  Arizona — Trump at "
            "TSMC groundbreaking")

NUMBERS = [
    ("2.05°C", "NOVEMBER WARMING — FIRST PAST 2°"),
    ("5,366", "NEPAL FLOOD TOLL — DECLARED DEAD"),
    ("$52,358", "BITCOIN — A TWO-YEAR LOW"),
    ("80", "MPS DEMANDING URGENT GAZA AID"),
]

DATE_CHECK = ("Left out on purpose: China's orbital weapon test — fired in "
              "October, surfaced Wednesday · The German-embassy strike — "
              "Wednesday's raid, told inside story 2 · Trump–Xi G20 — opens "
              "14 Dec · Fed rate call — 8–9 Dec · Fort Hood execution — set "
              "for 5 Dec · WMO's statement came Wednesday; it led world "
              "bulletins today.")

HOW_SURE = ("HOW SURE: CONFIRMED = 2+ outlets · OFFICIAL = on record · "
            "REPORTED = one outlet · CLAIM = one side's account · "
            "ONGOING = still unfolding")

CONTINENTS = [
    [(4, 10), (14, 6), (24, 7), (28, 11), (26, 16), (30, 18), (27, 22),
     (20, 20), (16, 24), (12, 20), (8, 16), (5, 14)],
    [(24, 26), (30, 25), (33, 30), (31, 38), (27, 44), (24, 38), (22, 31)],
    [(46, 8), (54, 6), (58, 10), (55, 14), (50, 15), (46, 13)],
    [(46, 17), (56, 16), (60, 20), (58, 28), (54, 36), (49, 34), (45, 26),
     (44, 20)],
    [(58, 6), (78, 5), (92, 9), (95, 15), (88, 18), (90, 24), (84, 22),
     (80, 27), (74, 24), (72, 18), (64, 16), (60, 12)],
    [(80, 30), (86, 31), (84, 34), (79, 33)],
    [(84, 36), (93, 35), (95, 40), (89, 43), (83, 41)],
]

PINS = {
    1: (0.465, 0.27), 2: (0.545, 0.20), 3: (0.825, 0.27), 4: (0.15, 0.24),
    5: (0.19, 0.31), 6: (0.715, 0.34), 7: (0.12, 0.33), 8: (0.565, 0.35),
    9: (0.615, 0.38), 10: (0.49, 0.10), 11: (0.895, 0.79), 12: (0.44, 0.16),
    13: (0.165, 0.40),
}


# ---------------------------------------------------------------- page

SERIF_B = Font(os.path.join(HERE, "fonts", "DejaVuSerif-Bold.ttf"))
SERIF = Font(os.path.join(HERE, "fonts", "DejaVuSerif.ttf"))
SANS_B = Font(os.path.join(HERE, "fonts", "DejaVuSans-Bold.ttf"))
SANS = Font(os.path.join(HERE, "fonts", "DejaVuSans.ttf"))

MX = 28
CW = 968


def fit(text, font, maxw, start, floor, tracking=0):
    size = start
    while size > floor and Canvas.measure(text, font, size, tracking) > maxw:
        size -= 0.5
    return size


def badge(cv, cx, cy, n):
    cv.circle(cx, cy, 10, NAVY)
    cv.text_c(cx, cy + 4, str(n), SANS_B, 11, WHITE)


def tag_pill(cv, xright, y, tag):
    wdt = Canvas.measure(tag, SANS_B, 8) + 9
    cv.rect(xright - wdt, y, wdt, 13, TAG_COLORS[tag])
    cv.text_c(xright - wdt // 2, y + 10, tag, SANS_B, 8, WHITE)


def draw_panel(cv, x, y, w, h, st, scene_h, head_size, deck_size):
    cv.rect(x, y, w, h, PANEL)
    cv.frame(x, y, w, h, RULE, 1)
    badge(cv, x + 13, y + 13, st["n"])
    pillw = Canvas.measure(st["tag"], SANS_B, 8) + 9
    ksize = fit(st["kicker"], SANS_B, w - 33 - pillw, 9.5, 6.5)
    cv.text(x + 27, y + 17, st["kicker"], SANS_B, ksize, INK)
    tag_pill(cv, x + w - 6, y + 6, st["tag"])
    sx, sy = x + 6, y + 24
    sw = w - 12
    SCENES[st["scene"]](cv, sx, sy, sw, scene_h)
    cv.frame(sx, sy, sw, scene_h, RULE, 1)
    if st.get("banner"):
        bw = Canvas.measure(st["banner"], SANS_B, 10.5) + 12
        cv.rect(sx, sy + scene_h - 18, bw, 18, RED)
        cv.text(sx + 6, sy + scene_h - 5, st["banner"], SANS_B, 10.5, WHITE)
    hy = sy + scene_h + head_size + 4
    lines = cv.wrap(st["headline"], SERIF_B, head_size, w - 14)
    for ln in lines[:2]:
        cv.text(x + 7, hy, ln, SERIF_B, head_size, INK)
        hy += head_size * 1.18
    dy = hy - head_size * 1.18 + deck_size * 1.6
    max_lines = int((y + h - 16 - dy) / (deck_size * 1.32)) + 1
    for ln in cv.wrap(st["deck"], SERIF, deck_size, w - 14)[:max_lines]:
        cv.text(x + 7, dy, ln, SERIF, deck_size, (52, 54, 58))
        dy += deck_size * 1.32
    cv.text(x + 7, y + h - 6, st["source"], SANS, 8.5, FAINT)


def draw_map(cv, x, y, w, h):
    cv.rect(x, y, w, h, (234, 231, 220))
    cv.frame(x, y, w, h, RULE, 1)

    def inside(fx, fy):
        # even-odd point test in 100x50 map space
        px, py = fx * 100, fy * 50
        for poly in CONTINENTS:
            inside_flag = False
            n = len(poly)
            for i in range(n):
                x1, y1 = poly[i]
                x2, y2 = poly[(i + 1) % n]
                if (y1 <= py < y2) or (y2 <= py < y1):
                    xi = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                    if xi > px:
                        inside_flag = not inside_flag
            if inside_flag:
                return True
        return False

    step = 4
    yy = y + 2
    while yy < y + h - 2:
        xx = x + 2
        while xx < x + w - 2:
            if inside((xx - x) / w, (yy - y) / h):
                cv.rect(xx, yy, 2, 2, (128, 138, 158))
            xx += step
        yy += step
    for n, (fx, fy) in PINS.items():
        cx = int(x + fx * w)
        cy = int(y + fy * h)
        cv.circle(cx, cy, 8, RED)
        cv.text_c(cx, cy + 3, str(n), SANS_B, 8.5, WHITE)


def main():
    cv = Canvas(W, H, PAPER)

    # top bar
    cv.rect(0, 0, W, 28, NAVY)
    cv.text(MX, 19, "THE WORLD IN ONE DAY", SANS_B, 12.5, WHITE)
    cv.text_r(MX + CW, 19, "30 STORIES · 7 REGIONS · ALL FROM THIS ONE DAY",
              SANS_B, 12.5, GOLD)

    # date masthead
    dsize = fit("Friday 4 December 2026", SERIF_B, CW, 96, 40)
    cv.text_c(512, 116, "Friday 4 December 2026", SERIF_B, dsize, NAVY)

    # red italic standfirst
    stand = ("Record El Niño “off the charts” · Kyiv mall hit on third day "
             "of raids · Kim in Beijing, first visit since 1982")
    ssize = fit(stand, SERIF, CW * 0.94, 24, 14)
    cv.text_c(512, 148, stand, SERIF, ssize, RED, shear=0.22)

    # region chips
    chips = [("EUROPE", 7), ("ASIA", 7), ("AMERICAS", 5), ("WORLD", 4),
             ("MIDDLE EAST", 3), ("AFRICA", 2), ("OCEANIA", 2)]
    cx = MX
    for name, cnt in chips:
        label = "%s %d" % (name, cnt)
        cwd = Canvas.measure(label, SANS_B, 11) + 16
        cv.rect(cx, 160, cwd, 23, REGION_COLORS[name])
        cv.text_c(cx + cwd // 2, 176, label, SANS_B, 11, WHITE)
        cx += cwd + 7

    # timeline strip
    cv.rect(MX, 192, 88, 22, RED)
    cv.text_c(MX + 44, 207, "FRIDAY UTC", SANS_B, 11, WHITE)
    tl = ("01:50 Canberra breach disclosed · 02:52 Gaza aid motion filed · "
          "03:05 AI accord milestones · 13:30 US jobs due · TSMC groundbreaking")
    tsize = fit(tl, SANS, MX + CW - 126, 12, 9.5)
    cv.text(126, 207, tl, SANS, tsize, INK)
    cv.line(MX, 224, MX + CW, 224, INK, 2)

    # heroes + numbers rail
    hy0, hh = 232, 226
    for i, st in enumerate(HEROES):
        draw_panel(cv, MX + i * 258, hy0, 250, hh, st, 84, 19.5, 11.5)
    rx = MX + 3 * 258 + 8
    cv.rect(rx, hy0, MX + CW - rx, hh, NAVY)
    cv.text_c(rx + (MX + CW - rx) // 2, hy0 + 24, "THE DAY IN NUMBERS",
              SANS_B, 12.5, WHITE)
    cv.line(rx + 12, hy0 + 32, MX + CW - 12, hy0 + 32, GOLD, 2)
    ny = hy0 + 40
    for num, cap in NUMBERS:
        cv.text(rx + 12, ny + 24, num, SERIF_B, 24, WHITE)
        cv.text(rx + 12, ny + 38, cap, SANS, 8, CREAM)
        ny += 46

    # rows B and C
    for row, ry in ((ROW_B, 466), (ROW_C, 646)):
        for i, st in enumerate(row):
            draw_panel(cv, MX + i * 195, ry, 187, 172, st, 52, 15, 10.5)

    # bottom: map + also list
    cv.text(MX, 840, "WHERE IT HAPPENED",
            SANS_B, 10.5, INK)
    draw_map(cv, MX, 846, 250, 96)
    ax = MX + 262
    cv.text(ax, 840, "ALSO ON FRIDAY — 17 MORE STORIES", SANS_B, 12.5, INK)
    cv.line(ax, 846, MX + CW, 846, RULE, 1)
    cols = (ALSO[:9], ALSO[9:])
    for ci, items in enumerate(cols):
        colx = ax + ci * 348
        iy = 858
        for (n, place, text, src, region) in items:
            cv.rect(colx, iy - 9, 15, 12, REGION_COLORS[region])
            cv.text_c(colx + 7, iy + 1, str(n), SANS_B, 8.5, WHITE)
            tx = colx + 19
            tx = cv.text(tx, iy, place, SANS_B, 9, INK)
            tx = cv.text(tx, iy, " — " + text, SANS, 9, (52, 54, 58))
            cv.text(tx, iy, " (" + src + ")", SANS, 9, FAINT)
            iy += 12

    # audit footer
    fy = 964
    cv.frame(MX, fy, CW, 34, RED, 2)
    cv.text(MX + 8, fy + 15, "DATE CHECK", SANS_B, 9.5, RED)
    lines = cv.wrap(DATE_CHECK, SANS, 9, CW - 84)
    ly = fy + 15
    for ln in lines[:2]:
        cv.text(MX + 76, ly, ln, SANS, 9, INK)
        ly += 12.5
    cv.text(MX, 1016, HOW_SURE, SANS, 8.5, MUTED)
    cv.text_r(MX + CW, 1016, "Scenes are drawn illustrations, not photographs.",
              SANS, 8.5, MUTED)

    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(outdir, exist_ok=True)
    size = write_png(cv, os.path.join(outdir, "entry.png"))
    print("wrote entry.png:", size, "bytes")


if __name__ == "__main__":
    main()
